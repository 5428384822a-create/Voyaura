import hashlib
import json
import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload, sessionmaker

from app.auth import require_actor_username
from app.database import get_db
from app.errors import AppError
from app.integrations.media_storage import MediaStorage, get_media_storage
from app.media_lifecycle import add_cleanup, finish_cleanup, retain_upload_expiry_cleanup
from app.models import (
    City,
    CityMemory,
    CityVisit,
    ImageGenerationJob,
    MemoryMutation,
    ObjectCleanup,
    User,
    utcnow,
)
from app.schemas import (
    CityMemoryConfirmOut,
    CityMemoryDeleteConfirmOut,
    CityMemoryDeleteDraft,
    CityMemoryDeletePreviewOut,
    CityMemoryDetailOut,
    CityMemoryDraft,
    CityMemoryItemOut,
    CityMemoryPreviewOut,
    CityMemoryStatsOut,
    CityMemoryUpdateConfirmOut,
    CityMemoryUpdatePreviewOut,
    VisitedCityOut,
)

router = APIRouter(prefix="/cities", tags=["city-memories"])


def require_visited_city(
    db: Session,
    *,
    username: str,
    adcode: str,
) -> tuple[User, City, CityVisit]:
    username = require_actor_username(db, username)
    user = db.scalar(select(User).where(User.username == username))
    if user is None:
        raise AppError("USER_NOT_FOUND", "找不到城市记忆所属的用户。", status_code=404)

    city = db.scalar(select(City).where(City.adcode == adcode))
    if city is None:
        raise AppError(
            "CITY_NOT_FOUND",
            "找不到对应的城市。",
            status_code=404,
            details={"adcode": adcode},
        )

    visit = db.scalar(
        select(CityVisit).where(CityVisit.user_id == user.id, CityVisit.city_id == city.id)
    )
    if visit is None:
        raise AppError(
            "CITY_NOT_VISITED",
            "这座城市尚未被当前用户点亮。",
            status_code=404,
            details={"adcode": adcode, "username": username},
        )
    return user, city, visit


def _asset_out(asset, storage):
    from app.routers.media_uploads import media_out
    return media_out(asset, storage)


def memory_out(memory: CityMemory, storage: MediaStorage | None = None) -> CityMemoryItemOut:
    return CityMemoryItemOut(
        id=memory.id,
        title=memory.title,
        body=memory.body,
        occurred_at=utc_timestamp(memory.occurred_at),
        trip_id=memory.trip_id,
        occurred_on=memory.occurred_on,
        time_precision=memory.time_precision,
        revision=memory.revision,
        visibility=memory.visibility,
        media=[_asset_out(asset, storage) for asset in memory.media_assets
               if asset.upload_status == "ready" and asset.scan_status == "clean" and not asset.deletion_pending],
    )


def utc_timestamp(value: datetime) -> datetime:
    # SQLite has no timezone-aware timestamp storage. Normalize before writes;
    # its naive values can then be read consistently as UTC, as with PostgreSQL.
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def normalized_title(title: str) -> str:
    value = title.strip()
    if not value:
        raise AppError(
            "MEMORY_TITLE_EMPTY",
            "记忆标题不能只包含空格。",
            status_code=422,
        )
    return value


def normalized_body(body: str | None) -> str | None:
    value = body.strip() if body else ""
    return value or None


def require_memory(
    db: Session,
    *,
    user: User,
    city: City,
    memory_id: uuid.UUID,
    allow_deleting: bool = False,
) -> CityMemory:
    memory = db.scalar(
        select(CityMemory)
        .options(selectinload(CityMemory.media_assets))
        .where(
            CityMemory.id == memory_id,
            CityMemory.user_id == user.id,
            CityMemory.city_id == city.id,
        )
    )
    if memory is None:
        raise AppError(
            "MEMORY_NOT_FOUND",
            "找不到当前城市中要操作的记忆。",
            status_code=404,
            details={"memory_id": str(memory_id), "adcode": city.adcode},
        )
    if not allow_deleting and db.scalar(select(ObjectCleanup.id).where(ObjectCleanup.kind == "memory", ObjectCleanup.target_id == memory_id, ObjectCleanup.status != "succeeded")):
        raise AppError("MEMORY_DELETE_PENDING", "记忆正在删除，请先重试核对删除结果。", status_code=409, retryable=True)
    return memory


def mutation_hash(
    operation: str,
    memory_id: uuid.UUID,
    payload: CityMemoryDraft | None = None,
) -> str:
    content: dict[str, object] = {
        "operation": operation,
        "memory_id": str(memory_id),
    }
    if payload is not None:
        content.update(
            {
                "title": normalized_title(payload.title),
                "body": normalized_body(payload.body),
                "occurred_at": utc_timestamp(payload.occurred_at).isoformat(),
                "visibility": payload.visibility,
            }
        )
    serialized = json.dumps(content, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode()).hexdigest()


def matching_mutation(
    db: Session,
    *,
    user: User,
    city: City,
    memory_id: uuid.UUID,
    client_request_id: uuid.UUID,
    operation: str,
    payload_hash: str,
) -> MemoryMutation | None:
    mutation = db.scalar(
        select(MemoryMutation).where(
            MemoryMutation.user_id == user.id,
            MemoryMutation.client_request_id == client_request_id,
        )
    )
    if mutation is None:
        return None
    if (
        mutation.city_id != city.id
        or mutation.target_memory_id != memory_id
        or mutation.operation != operation
        or mutation.payload_hash != payload_hash
    ):
        raise AppError(
            "MEMORY_MUTATION_IDEMPOTENCY_CONFLICT",
            "该请求编号已经用于另一项记忆变更。",
            status_code=409,
            details={"client_request_id": str(client_request_id)},
        )
    return mutation


@router.get("/{adcode}/memories", response_model=CityMemoryDetailOut)
def get_city_memories(
    adcode: Annotated[str, Path(min_length=6, max_length=12)],
    db: Annotated[Session, Depends(get_db)],
    storage: Annotated[MediaStorage, Depends(get_media_storage)],
    username: Annotated[str | None, Query(min_length=1, max_length=64)] = None,
) -> CityMemoryDetailOut:
    user, city, visit = require_visited_city(db, username=username, adcode=adcode)

    memories = db.scalars(
        select(CityMemory)
        .options(selectinload(CityMemory.media_assets))
        .where(CityMemory.user_id == user.id, CityMemory.city_id == city.id)
        .order_by(CityMemory.occurred_at.desc())
    ).all()

    items = [memory_out(memory, storage) for memory in memories]
    photo_count = sum(asset.kind == "photo" for memory in items for asset in memory.media)
    vlog_assets = [asset for memory in items for asset in memory.media if asset.kind == "vlog"]
    vlog_minutes = round(sum(asset.duration_seconds or 0 for asset in vlog_assets) / 60)

    return CityMemoryDetailOut(
        city=VisitedCityOut(
            adcode=city.adcode,
            name_zh=city.name_zh,
            name_en=city.name_en,
            province_zh=city.province_zh,
            longitude=city.longitude,
            latitude=city.latitude,
            first_visited_at=visit.first_visited_at,
            last_visited_at=visit.last_visited_at,
            memory_count=len(items),
            check_in_source=visit.check_in_source,
        ),
        visit_note=visit.note,
        stats=CityMemoryStatsOut(
            memories=len(items),
            photos=photo_count,
            vlogs=len(vlog_assets),
            vlog_minutes=vlog_minutes,
        ),
        memories=items,
    )


@router.post("/{adcode}/memories/preview", response_model=CityMemoryPreviewOut)
def preview_city_memory(
    adcode: Annotated[str, Path(min_length=6, max_length=12)],
    payload: CityMemoryDraft,
    db: Annotated[Session, Depends(get_db)],
) -> CityMemoryPreviewOut:
    _, city, _ = require_visited_city(db, username=payload.username, adcode=adcode)
    return CityMemoryPreviewOut(
        city_adcode=city.adcode,
        city_name=city.name_zh,
        title=normalized_title(payload.title),
        body=normalized_body(payload.body),
        occurred_at=payload.occurred_at,
        visibility=payload.visibility,
    )


@router.post("/{adcode}/memories/confirm", response_model=CityMemoryConfirmOut)
def confirm_city_memory(
    adcode: Annotated[str, Path(min_length=6, max_length=12)],
    payload: CityMemoryDraft,
    db: Annotated[Session, Depends(get_db)],
) -> CityMemoryConfirmOut:
    user, city, _ = require_visited_city(db, username=payload.username, adcode=adcode)
    existing = db.scalar(
        select(CityMemory)
        .options(selectinload(CityMemory.media_assets))
        .where(
            CityMemory.user_id == user.id,
            CityMemory.client_request_id == payload.client_request_id,
        )
    )
    if existing is not None:
        if (
            existing.city_id != city.id
            or existing.title != normalized_title(payload.title)
            or existing.body != normalized_body(payload.body)
            or utc_timestamp(existing.occurred_at) != utc_timestamp(payload.occurred_at)
            or existing.visibility != payload.visibility
        ):
            raise AppError(
                "MEMORY_IDEMPOTENCY_CONFLICT",
                "该请求编号已经用于不同内容的记忆。",
                status_code=409,
                details={"client_request_id": str(payload.client_request_id)},
            )
        return CityMemoryConfirmOut(status="existing", memory=memory_out(existing))

    memory = CityMemory(
        user_id=user.id,
        city_id=city.id,
        client_request_id=payload.client_request_id,
        title=normalized_title(payload.title),
        body=normalized_body(payload.body),
        occurred_at=utc_timestamp(payload.occurred_at),
        visibility=payload.visibility,
    )
    db.add(memory)
    db.commit()
    db.refresh(memory)
    return CityMemoryConfirmOut(status="created", memory=memory_out(memory))


@router.post(
    "/{adcode}/memories/{memory_id}/update-preview",
    response_model=CityMemoryUpdatePreviewOut,
)
def preview_memory_update(
    adcode: Annotated[str, Path(min_length=6, max_length=12)],
    memory_id: uuid.UUID,
    payload: CityMemoryDraft,
    db: Annotated[Session, Depends(get_db)],
) -> CityMemoryUpdatePreviewOut:
    user, city, _ = require_visited_city(db, username=payload.username, adcode=adcode)
    require_memory(db, user=user, city=city, memory_id=memory_id)
    return CityMemoryUpdatePreviewOut(
        memory_id=memory_id,
        city_adcode=city.adcode,
        city_name=city.name_zh,
        title=normalized_title(payload.title),
        body=normalized_body(payload.body),
        occurred_at=payload.occurred_at,
        visibility=payload.visibility,
    )


@router.post(
    "/{adcode}/memories/{memory_id}/update-confirm",
    response_model=CityMemoryUpdateConfirmOut,
)
def confirm_memory_update(
    adcode: Annotated[str, Path(min_length=6, max_length=12)],
    memory_id: uuid.UUID,
    payload: CityMemoryDraft,
    db: Annotated[Session, Depends(get_db)],
) -> CityMemoryUpdateConfirmOut:
    user, city, _ = require_visited_city(db, username=payload.username, adcode=adcode)
    payload_hash = mutation_hash("update", memory_id, payload)
    mutation = matching_mutation(
        db,
        user=user,
        city=city,
        memory_id=memory_id,
        client_request_id=payload.client_request_id,
        operation="update",
        payload_hash=payload_hash,
    )
    if mutation is not None:
        return CityMemoryUpdateConfirmOut(
            status="existing",
            memory=CityMemoryItemOut.model_validate(mutation.response_snapshot["memory"]),
        )

    memory = require_memory(db, user=user, city=city, memory_id=memory_id)
    if memory.trip_id is not None:
        raise AppError("USE_TRIP_RECORD", "请在这次旅行的记忆页面编辑，以保留日期精度与版本。", status_code=409)
    memory.title = normalized_title(payload.title)
    memory.revision += 1
    memory.body = normalized_body(payload.body)
    memory.occurred_at = utc_timestamp(payload.occurred_at)
    memory.visibility = payload.visibility
    memory.updated_at = utcnow()
    response = CityMemoryUpdateConfirmOut(status="updated", memory=memory_out(memory))
    db.add(
        MemoryMutation(
            user_id=user.id,
            city_id=city.id,
            target_memory_id=memory.id,
            client_request_id=payload.client_request_id,
            operation="update",
            payload_hash=payload_hash,
            response_snapshot=response.model_dump(mode="json"),
        )
    )
    db.commit()
    return response


@router.post(
    "/{adcode}/memories/{memory_id}/delete-preview",
    response_model=CityMemoryDeletePreviewOut,
)
def preview_memory_delete(
    adcode: Annotated[str, Path(min_length=6, max_length=12)],
    memory_id: uuid.UUID,
    payload: CityMemoryDeleteDraft,
    db: Annotated[Session, Depends(get_db)],
) -> CityMemoryDeletePreviewOut:
    user, city, _ = require_visited_city(db, username=payload.username, adcode=adcode)
    memory = require_memory(db, user=user, city=city, memory_id=memory_id)
    return CityMemoryDeletePreviewOut(
        memory_id=memory.id,
        city_adcode=city.adcode,
        city_name=city.name_zh,
        title=memory.title,
        occurred_at=memory.occurred_at,
        media_count=len(memory.media_assets),
    )


@router.post(
    "/{adcode}/memories/{memory_id}/delete-confirm",
    response_model=CityMemoryDeleteConfirmOut,
)
def confirm_memory_delete(
    adcode: Annotated[str, Path(min_length=6, max_length=12)],
    memory_id: uuid.UUID,
    payload: CityMemoryDeleteDraft,
    db: Annotated[Session, Depends(get_db)],
    storage: Annotated[MediaStorage, Depends(get_media_storage)],
) -> CityMemoryDeleteConfirmOut:
    user, city, _ = require_visited_city(db, username=payload.username, adcode=adcode)
    payload_hash = mutation_hash("delete", memory_id)
    mutation = matching_mutation(
        db,
        user=user,
        city=city,
        memory_id=memory_id,
        client_request_id=payload.client_request_id,
        operation="delete",
        payload_hash=payload_hash,
    )
    if mutation is not None:
        return CityMemoryDeleteConfirmOut(
            status="existing",
            memory_id=memory_id,
            city_adcode=city.adcode,
        )

    memory = require_memory(db, user=user, city=city, memory_id=memory_id, allow_deleting=True)
    if memory.trip_id is not None:
        raise AppError("USE_TRIP_RECORD", "请在这次旅行的记忆页面预览并确认删除。", status_code=409)
    response = CityMemoryDeleteConfirmOut(
        # Linked records must use the revision-bound R2 confirmation endpoint.
        status="deleted",
        memory_id=memory.id,
        city_adcode=city.adcode,
    )
    generated_jobs = db.scalars(select(ImageGenerationJob).where(ImageGenerationJob.memory_id == memory.id).with_for_update()).all()
    if any(job.status in {"running", "unknown"} or job.work_token for job in generated_jobs) or any(asset.upload_status == "processing" for asset in memory.media_assets):
        raise AppError("MEMORY_MEDIA_ACTIVE", "媒体或创作仍在执行，请完成或核对结果后再删除记忆。", status_code=409)
    keys, provider_files = [], []
    for asset in memory.media_assets:
        asset.deletion_pending = True
        keys.extend([asset.upload_storage_key, asset.storage_key, asset.thumbnail_key])
        retain_upload_expiry_cleanup(db, asset, user.id)
    for job in generated_jobs:
        job.deletion_pending = True
        keys.append(job.output_storage_key)
        provider_files.extend((job.provider_metadata or {}).get("provider_files", []))
    cleanup = add_cleanup(db, user_id=user.id, kind="memory", target_id=memory.id, keys=keys,
                          provider_files=provider_files, city_id=str(city.id), adcode=city.adcode, payload_hash=payload_hash,
                          provider_jobs=[job.provider_job_id for job in generated_jobs if job.provider == "comfyui" and job.provider_job_id and (job.provider_metadata or {}).get("workflow_sha256")])
    if not cleanup.client_request_id:
        cleanup.client_request_id = payload.client_request_id
    cleanup_id = cleanup.id
    db.commit()
    if finish_cleanup(cleanup_id, storage=storage, session_factory=sessionmaker(bind=db.get_bind()), retry=True) != "succeeded":
        raise AppError("MEMORY_DELETE_PENDING", "记忆中的文件尚未全部删除，可再次重试。", status_code=503, retryable=True)
    return response
