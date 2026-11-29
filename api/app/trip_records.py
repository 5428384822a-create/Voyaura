"""Actual records in a trip. No implicit travel attestation or external calls."""

import hashlib
import hmac
import json
import time as clock
import uuid
from datetime import UTC, datetime, time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.config import settings
from app.errors import AppError
from app.memory_models import MemoryPlace
from app.models import (
    City,
    CityMemory,
    CityVisit,
    ItineraryStop,
    MemoryMutation,
    Trip,
    TripDay,
    User,
)
from app.record_schemas import RecordDraft, RecordOut, RecordPreview, RecordResult


def digest(value: object) -> str:
    return hashlib.sha256(
        json.dumps(
            value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str
        ).encode()
    ).hexdigest()


def utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise AppError(
            "RECORD_TIMEZONE_UNAVAILABLE", "旅行时区不可用，请先检查时区配置。", status_code=422
        ) from None


def require_trip(db: Session, actor: User, trip_id: uuid.UUID) -> Trip:
    trip = db.scalar(select(Trip).where(Trip.id == trip_id, Trip.user_id == actor.id))
    if trip is None:
        raise AppError("TRIP_NOT_FOUND", "找不到当前用户的旅行。", status_code=404)
    return trip


def require_record(db: Session, actor: User, record_id: uuid.UUID) -> CityMemory:
    record = db.scalar(
        select(CityMemory)
        .options(selectinload(CityMemory.media_assets))
        .where(CityMemory.id == record_id, CityMemory.user_id == actor.id)
    )
    if record is None:
        raise AppError("RECORD_NOT_FOUND", "记录已删除或不属于当前用户。", status_code=404)
    return record


def record_out(db: Session, record: CityMemory) -> RecordOut:
    place = db.get(MemoryPlace, record.place_id) if record.place_id else None
    city = db.get(City, record.city_id)
    local = utc(record.occurred_at).astimezone(zone(record.record_timezone))
    return RecordOut(
        id=record.id,
        trip_id=record.trip_id,
        trip_revision=record.trip_revision,
        city_adcode=city.adcode,
        title=record.title,
        body=record.body,
        occurred_on=record.occurred_on or local.date(),
        occurred_at=None if record.time_precision == "date" else utc(record.occurred_at),
        time_precision=record.time_precision,
        timezone=record.record_timezone,
        local_time=None if record.time_precision == "date" else local.strftime("%H:%M"),
        provenance=record.record_source,
        revision=record.revision,
        place_id=record.place_id,
        place=place.snapshot if place else None,
        media_count=len(record.media_assets),
        updated_at=record.updated_at,
    )


def place_snapshot(db: Session, trip: Trip, stop_id: uuid.UUID | None) -> dict | None:
    if stop_id is None:
        return None
    stop = db.scalar(
        select(ItineraryStop)
        .join(TripDay)
        .where(ItineraryStop.id == stop_id, TripDay.trip_id == trip.id)
    )
    if stop is None:
        raise AppError(
            "RECORD_STOP_CHANGED", "这个计划地点已变化，请刷新旅行后再选择。", status_code=409
        )
    return {
        "name": stop.name,
        "poi_id": stop.poi_id,
        "address": stop.address,
        "longitude": stop.longitude,
        "latitude": stop.latitude,
        "coordinate_system": stop.coordinate_system,
        "provider": "amap" if stop.poi_id else "user_provided",
        "verification": "provider_identity" if stop.poi_id else "unverified",
        "source_trip_id": str(trip.id),
        "source_trip_revision": trip.revision,
        "source_stop_id": str(stop.id),
    }


def validate_draft(db: Session, actor: User, trip: Trip, draft: RecordDraft) -> tuple:
    if trip.revision != draft.expected_trip_revision:
        raise AppError(
            "TRIP_REVISION_CONFLICT", "计划已有新版本，请刷新后重新预览记录。", status_code=409
        )
    city = db.scalar(select(City).where(City.adcode == trip.destination_city_adcode))
    if city is None:
        raise AppError(
            "RECORD_CITY_UNAVAILABLE", "旅行城市尚未录入城市目录，无法记录。", status_code=422
        )
    record = require_record(db, actor, draft.record_id) if draft.record_id else None
    if record:
        if record.revision != draft.expected_revision:
            raise AppError(
                "RECORD_REVISION_CONFLICT", "记录已有新版本，请重新读取。", status_code=409
            )
        if draft.operation == "link":
            if record.trip_id is not None or record.city_id != city.id:
                raise AppError(
                    "RECORD_LINK_CONFLICT",
                    "只能将同城、尚未关联旅行的记录加入本次旅行。",
                    status_code=409,
                )
        elif record.trip_id != trip.id:
            raise AppError("RECORD_NOT_FOUND", "找不到本次旅行中的记录。", status_code=404)
    snapshot = place_snapshot(db, trip, draft.stop_id)
    if snapshot is None and record and record.place_id:
        snapshot = db.get(MemoryPlace, record.place_id).snapshot
    stamp = record.occurred_at if record else None
    if draft.operation in {"create", "update"}:
        local = datetime.combine(
            draft.occurred_on,
            time.fromisoformat(draft.local_time or "00:00"),
            tzinfo=zone(trip.timezone),
        )
        if draft.time_precision == "minute":
            valid_times = {
                candidate.astimezone(UTC)
                for candidate in (local.replace(fold=0), local.replace(fold=1))
                if candidate.astimezone(UTC).astimezone(zone(trip.timezone)).replace(tzinfo=None)
                == local.replace(tzinfo=None)
            }
            if len(valid_times) != 1:
                raise AppError(
                    "RECORD_AMBIGUOUS_LOCAL_TIME",
                    "该当地时间因夏令时不存在或重复，请改为仅记日期。",
                    status_code=422,
                )
        if draft.occurred_on > datetime.now(zone(trip.timezone)).date() or local > datetime.now(
            zone(trip.timezone)
        ):
            raise AppError(
                "RECORD_FUTURE_DATE", "实际经历不能填写未来日期或时间。", status_code=422
            )
        stamp = local.astimezone(UTC)
    visit = db.scalar(
        select(CityVisit).where(CityVisit.user_id == actor.id, CityVisit.city_id == city.id)
    )
    return city, record, snapshot, stamp, visit


def proof_hash(actor: User, trip: Trip, draft: RecordDraft) -> str:
    return digest({"actor": actor.id, "trip": trip.id, "draft": draft.model_dump(mode="json")})


def signature(content: str) -> str:
    return hmac.new(settings.auth_token.encode(), content.encode(), hashlib.sha256).hexdigest()


def preview(db: Session, actor: User, trip: Trip, draft: RecordDraft) -> RecordPreview:
    city, record, snapshot, _, visit = validate_draft(db, actor, trip, draft)
    expires = int(clock.time()) + 600
    content = f"{expires}.{proof_hash(actor, trip, draft)}"
    current = record_out(db, record) if record else None
    return RecordPreview(
        operation=draft.operation,
        trip_id=trip.id,
        trip_title=trip.title,
        city_name=city.name_zh,
        title=draft.title or current.title,
        body=draft.body if draft.operation in {"create", "update"} else current.body,
        occurred_on=draft.occurred_on or current.occurred_on,
        local_time=draft.local_time
        if draft.operation in {"create", "update"}
        else current.local_time,
        time_precision=draft.time_precision
        if draft.operation in {"create", "update"}
        else current.time_precision,
        timezone=trip.timezone if draft.operation in {"create", "update"} else current.timezone,
        place=snapshot,
        city_will_be_added=draft.operation == "create" and visit is None,
        media_count=len(record.media_assets) if record else 0,
        saved_story_policy="已保存故事是独立副本；修改或删除来源不会自动移除副本中的文字。",
        confirmation_token=f"{content}.{signature(content)}",
        expires_at=datetime.fromtimestamp(expires, UTC),
    )


def stable_place(
    db: Session, actor: User, trip: Trip, city: City, snapshot: dict | None
) -> uuid.UUID | None:
    if snapshot is None:
        return None
    if snapshot["poi_id"]:
        identity = {"provider": "amap", "city": city.adcode, "poi_id": snapshot["poi_id"]}
    else:
        identity = {
            "trip": str(trip.id),
            "city": city.adcode,
            **{key: snapshot[key] for key in ("name", "longitude", "latitude", "address")},
        }
        if snapshot["longitude"] is None or snapshot["latitude"] is None:
            identity["source_stop_id"] = snapshot["source_stop_id"]
    key = digest(identity)
    place = db.scalar(
        select(MemoryPlace).where(MemoryPlace.user_id == actor.id, MemoryPlace.identity_key == key)
    )
    if place:
        return place.id
    try:
        with db.begin_nested():
            place = MemoryPlace(
                user_id=actor.id, city_id=city.id, identity_key=key, snapshot=snapshot
            )
            db.add(place)
            db.flush()
    except IntegrityError:
        place = db.scalar(
            select(MemoryPlace).where(
                MemoryPlace.user_id == actor.id, MemoryPlace.identity_key == key
            )
        )
        if place is None:
            raise
    return place.id


def aggregate_visit(db: Session, actor: User, city: City, stamp: datetime) -> None:
    visit = db.scalar(
        select(CityVisit)
        .where(CityVisit.user_id == actor.id, CityVisit.city_id == city.id)
        .with_for_update()
    )
    if visit is None:
        try:
            with db.begin_nested():
                visit = CityVisit(
                    user_id=actor.id,
                    city_id=city.id,
                    first_visited_at=stamp,
                    last_visited_at=stamp,
                    check_in_source="manual",
                )
                db.add(visit)
                db.flush()
            return
        except IntegrityError:
            visit = db.scalar(
                select(CityVisit)
                .where(CityVisit.user_id == actor.id, CityVisit.city_id == city.id)
                .with_for_update()
            )
            if visit is None:
                raise
    visit.first_visited_at = min(utc(visit.first_visited_at), utc(stamp))
    visit.last_visited_at = max(utc(visit.last_visited_at), utc(stamp))


def confirm(db: Session, actor: User, trip: Trip, draft: RecordDraft, token: str) -> RecordResult:
    fingerprint = proof_hash(actor, trip, draft)
    existing = db.scalar(
        select(MemoryMutation).where(
            MemoryMutation.user_id == actor.id,
            MemoryMutation.client_request_id == draft.client_request_id,
        )
    )
    if existing:
        if existing.payload_hash != fingerprint or existing.operation != "r2_" + draft.operation:
            raise AppError(
                "RECORD_IDEMPOTENCY_CONFLICT", "请求编号已用于不同的记录操作。", status_code=409
            )
        if draft.operation == "delete":
            return RecordResult(status="existing", record_id=existing.target_memory_id)
        record = require_record(db, actor, existing.target_memory_id)
        return RecordResult(status="existing", record_id=record.id, record=record_out(db, record))
    try:
        expiry, content_hash, supplied = token.split(".")
        valid = (
            int(expiry) >= clock.time()
            and content_hash == fingerprint
            and hmac.compare_digest(signature(f"{expiry}.{content_hash}"), supplied)
        )
    except (ValueError, TypeError):
        valid = False
    if not valid:
        raise AppError(
            "RECORD_CONFIRMATION_EXPIRED", "确认已过期或内容变化，请重新预览。", status_code=409
        )
    city, record, snapshot, stamp, visit = validate_draft(db, actor, trip, draft)
    if draft.operation == "delete" and record.media_assets:
        raise AppError(
            "RECORD_HAS_MEDIA",
            "这条记录仍有媒体，请先在城市记忆中确认删除媒体，再删除记录。",
            status_code=409,
        )
    if draft.operation == "create" and visit is None and not draft.mark_city_visited:
        raise AppError(
            "RECORD_CITY_CONFIRMATION_REQUIRED",
            "首次记录该城市前，请明确确认将它加入去过的城市。",
            status_code=422,
        )
    # Lock the trip revision without changing its user-facing version. This serializes
    # against R1 projection replacement on PostgreSQL and obtains SQLite's write lock.
    locked = db.execute(
        update(Trip)
        .where(
            Trip.id == trip.id,
            Trip.user_id == actor.id,
            Trip.revision == draft.expected_trip_revision,
        )
        .values(revision=Trip.revision)
        .execution_options(synchronize_session=False)
    )
    if locked.rowcount != 1:
        db.rollback()
        raise AppError("TRIP_REVISION_CONFLICT", "计划已有新版本，请重新预览。", status_code=409)
    if draft.operation == "create":
        aggregate_visit(db, actor, city, stamp)
        record = CityMemory(
            user_id=actor.id,
            city_id=city.id,
            client_request_id=draft.client_request_id,
            trip_id=trip.id,
            trip_revision=trip.revision,
            visibility="private",
            place_id=stable_place(db, actor, trip, city, snapshot),
            title=draft.title,
            body=draft.body or None,
            occurred_at=stamp,
            occurred_on=draft.occurred_on,
            time_precision=draft.time_precision,
            record_timezone=trip.timezone,
            record_source="user_recorded",
            revision=1,
        )
        db.add(record)
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            replay = db.scalar(
                select(MemoryMutation).where(
                    MemoryMutation.user_id == actor.id,
                    MemoryMutation.client_request_id == draft.client_request_id,
                )
            )
            if replay and replay.payload_hash == fingerprint:
                return confirm(db, actor, trip, draft, token)
            raise AppError(
                "RECORD_IDEMPOTENCY_CONFLICT", "记录请求发生并发冲突，请重新读取。", status_code=409
            ) from None
    else:
        values = {"revision": draft.expected_revision + 1, "updated_at": datetime.now(UTC)}
        if draft.operation == "update":
            values.update(
                title=draft.title,
                body=draft.body or None,
                occurred_at=stamp,
                occurred_on=draft.occurred_on,
                time_precision=draft.time_precision,
                record_timezone=trip.timezone,
                place_id=stable_place(db, actor, trip, city, snapshot),
            )
        elif draft.operation == "link":
            values.update(trip_id=trip.id, trip_revision=trip.revision)
        changed = db.execute(
            update(CityMemory)
            .where(
                CityMemory.id == record.id,
                CityMemory.user_id == actor.id,
                CityMemory.revision == draft.expected_revision,
            )
            .values(**values)
            .execution_options(synchronize_session=False)
        )
        if changed.rowcount != 1:
            db.rollback()
            raise AppError(
                "RECORD_REVISION_CONFLICT", "记录被同时修改，请重新读取。", status_code=409
            )
        db.refresh(record)
    record_id = record.id
    status = {"create": "created", "update": "updated", "link": "linked", "delete": "deleted"}[
        draft.operation
    ]
    result = RecordResult(
        status=status,
        record_id=record_id,
        record=None if draft.operation == "delete" else record_out(db, record),
    )
    db.add(
        MemoryMutation(
            user_id=actor.id,
            city_id=city.id,
            target_memory_id=record_id,
            client_request_id=draft.client_request_id,
            operation="r2_" + draft.operation,
            payload_hash=fingerprint,
            response_snapshot={"record_id": str(record_id)},
        )
    )
    if draft.operation == "delete":
        db.delete(record)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        # A competing identical request may have committed first. Recheck every scope.
        existing = db.scalar(
            select(MemoryMutation).where(
                MemoryMutation.user_id == actor.id,
                MemoryMutation.client_request_id == draft.client_request_id,
            )
        )
        if existing and existing.payload_hash == fingerprint:
            return confirm(db, actor, trip, draft, token)
        raise AppError(
            "RECORD_IDEMPOTENCY_CONFLICT", "并发记录请求冲突，请重新读取。", status_code=409
        ) from None
    return result


def list_records(
    db: Session, actor: User, trip: Trip, limit: int, offset: int, unlinked: bool = False
) -> dict:
    filters = [CityMemory.user_id == actor.id]
    if unlinked:
        city = db.scalar(select(City).where(City.adcode == trip.destination_city_adcode))
        filters += [CityMemory.trip_id.is_(None), CityMemory.city_id == (city.id if city else None)]
    else:
        filters += [CityMemory.trip_id == trip.id]
    rows = db.scalars(
        select(CityMemory)
        .options(selectinload(CityMemory.media_assets))
        .where(*filters)
        .order_by(CityMemory.occurred_at.desc(), CityMemory.id)
        .limit(limit)
        .offset(offset)
    ).all()
    return {
        "items": [record_out(db, row) for row in rows],
        "total": db.scalar(select(func.count(CityMemory.id)).where(*filters)) or 0,
        "limit": limit,
        "offset": offset,
    }
