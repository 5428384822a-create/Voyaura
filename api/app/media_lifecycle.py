"""Durable private-media processing and recoverable object deletion."""

import hashlib
import logging
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
from sqlalchemy import select

from app.config import settings
from app.database import SessionLocal
from app.errors import AppError
from app.integrations.media_processing import (
    create_photo_thumbnail,
    create_video_cover,
    sanitize_image,
)
from app.integrations.media_scanner import get_media_scanner
from app.integrations.media_storage import get_media_storage
from app.job_leases import LeaseGuard, claim, utc
from app.models import (
    CityMemory,
    ImageGenerationJob,
    ImageJobMutation,
    MediaAsset,
    MediaMutation,
    MemoryMutation,
    ObjectCleanup,
)

log = logging.getLogger("voyaura.media-lifecycle")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as file:
        while chunk := file.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def add_cleanup(db, *, user_id, kind, target_id, keys, **details):
    if details.get("provider_jobs"):
        detached = {job.provider_job_id for job in db.scalars(select(ImageGenerationJob).where(ImageGenerationJob.user_id == user_id))
                    if (job.provider_metadata or {}).get("restore_provenance", {}).get("source_history_detached")}
        details["provider_jobs"] = [value for value in details["provider_jobs"] if value not in detached]
    row = db.scalar(
        select(ObjectCleanup).where(
            ObjectCleanup.kind == kind, ObjectCleanup.target_id == target_id
        )
    )
    if row is None:
        row = ObjectCleanup(
            user_id=user_id,
            kind=kind,
            target_id=target_id,
            payload={"keys": list(dict.fromkeys(key for key in keys if key)), **details},
            status="queued",
        )
        db.add(row)
        db.flush()
    return row


def retain_upload_expiry_cleanup(db, asset, user_id):
    """A signed upload URL remains reusable until its expiry."""
    if asset.upload_storage_key and asset.upload_expires_at:
        return add_cleanup(
            db,
            user_id=user_id,
            kind="temporary",
            target_id=asset.id,
            keys=[asset.upload_storage_key],
            upload_expires_at=utc(asset.upload_expires_at).isoformat(),
        )


def finish_cleanup(cleanup_id, *, storage=None, session_factory=SessionLocal, retry=False):
    storage = storage or get_media_storage()
    cleanup_id = uuid.UUID(str(cleanup_id))
    if retry:
        with session_factory() as db:
            row = db.get(ObjectCleanup, cleanup_id)
            if row and row.status == "failed":
                row.status = "queued"
                row.work_attempts = 0
                row.work_expires_at = None
                db.commit()
    token = claim(
        session_factory, ObjectCleanup, cleanup_id, ObjectCleanup.status.in_(["queued", "running"])
    )
    if token is None:
        with session_factory() as db:
            row = db.get(ObjectCleanup, cleanup_id)
            return row.status if row else "missing"
    with (
        LeaseGuard(session_factory, ObjectCleanup, cleanup_id, token) as guard,
        session_factory() as db,
    ):
        row = db.get(ObjectCleanup, cleanup_id)
        row.status = "running"
        db.commit()
        try:
            # Delete calls are idempotent. A crash after an object was removed resumes
            # the same keys, never reports a DB delete before all removals succeed.
            for key in row.payload["keys"]:
                guard.check(db)
                storage.remove(key)
            for value in row.payload.get("provider_files", []):
                remove_owned_provider_file(value)
            for provider_id in row.payload.get("provider_jobs", []):
                # Only this row's UUIDs, never a global history wipe.
                provider_id = str(uuid.UUID(provider_id))
                try:
                    with httpx.Client(base_url=settings.comfyui_base_url, timeout=10) as client:
                        response = client.post("/history", json={"delete": [provider_id]})
                        response.raise_for_status()
                except httpx.HTTPError as error:
                    raise AppError(
                        "PROVIDER_CLEANUP_UNAVAILABLE",
                        "生成服务中的本次执行历史尚未清理，可重试。",
                        status_code=503,
                        retryable=True,
                    ) from error
            guard.check(db)
            if row.kind == "temporary":
                asset = db.get(MediaAsset, row.target_id)
                expiry = row.payload.get("upload_expires_at")
                if expiry and datetime.fromisoformat(expiry) > datetime.now(UTC):
                    if asset:
                        asset.original_cleanup_status = "awaiting_expiry"
                    row.status = "queued"
                    row.work_token = None
                    row.work_expires_at = datetime.fromisoformat(expiry) + timedelta(seconds=5)
                    db.commit()
                    return "queued"
                if asset:
                    asset.original_cleanup_status = "deleted"
            elif row.kind == "asset":
                asset = db.get(MediaAsset, row.target_id)
                for job in db.scalars(
                    select(ImageGenerationJob).where(
                        ImageGenerationJob.source_asset_id == row.target_id
                    )
                ):
                    db.delete(job)
                if asset:
                    db.delete(asset)
                payload = row.payload
                if row.client_request_id and not db.scalar(
                    select(MediaMutation.id).where(
                        MediaMutation.user_id == row.user_id,
                        MediaMutation.client_request_id == row.client_request_id,
                    )
                ):
                    db.add(
                        MediaMutation(
                            user_id=row.user_id,
                            city_id=uuid.UUID(payload["city_id"]),
                            target_memory_id=uuid.UUID(payload["memory_id"]),
                            target_asset_id=row.target_id,
                            client_request_id=row.client_request_id,
                            operation="delete",
                            payload_hash=payload["payload_hash"],
                            response_snapshot={
                                "status": "deleted",
                                "asset_id": str(row.target_id),
                                "memory_id": payload["memory_id"],
                                "city_adcode": payload["adcode"],
                            },
                        )
                    )
            elif row.kind == "image":
                job = db.get(ImageGenerationJob, row.target_id)
                if job:
                    db.delete(job)
                if row.client_request_id and not db.scalar(
                    select(ImageJobMutation.id).where(
                        ImageJobMutation.user_id == row.user_id,
                        ImageJobMutation.client_request_id == row.client_request_id,
                    )
                ):
                    db.add(
                        ImageJobMutation(
                            user_id=row.user_id,
                            target_job_id=row.target_id,
                            client_request_id=row.client_request_id,
                            operation="delete",
                            response_snapshot={"status": "deleted", "job_id": str(row.target_id)},
                        )
                    )
            elif row.kind == "memory":
                memory = db.get(CityMemory, row.target_id)
                for job in db.scalars(
                    select(ImageGenerationJob).where(ImageGenerationJob.memory_id == row.target_id)
                ):
                    db.delete(job)
                if memory:
                    db.delete(memory)
                if row.client_request_id and not db.scalar(
                    select(MemoryMutation.id).where(
                        MemoryMutation.user_id == row.user_id,
                        MemoryMutation.client_request_id == row.client_request_id,
                    )
                ):
                    db.add(
                        MemoryMutation(
                            user_id=row.user_id,
                            city_id=uuid.UUID(row.payload["city_id"]),
                            target_memory_id=row.target_id,
                            client_request_id=row.client_request_id,
                            operation="delete",
                            payload_hash=row.payload["payload_hash"],
                            response_snapshot={
                                "status": "deleted",
                                "memory_id": str(row.target_id),
                                "city_adcode": row.payload["adcode"],
                            },
                        )
                    )
            row.status = "succeeded"
            row.last_error = None
            row.work_token = None
            row.work_expires_at = None
            row.updated_at = datetime.now(UTC)
            db.commit()
            return "succeeded"
        except Exception as error:  # noqa: BLE001 - persist failure at worker boundary
            db.rollback()
            row = db.get(ObjectCleanup, cleanup_id)
            if row and row.work_token == token:
                row.status = "failed"
                row.last_error = (
                    error.message if isinstance(error, AppError) else "对象清理尚未完成。"
                )
                row.work_expires_at = None
                row.work_token = None
                db.commit()
            log.warning("object_cleanup_failed id=%s type=%s", cleanup_id, type(error).__name__)
            return "failed"


def remove_owned_provider_file(relative):
    if not settings.comfyui_managed_root:
        raise AppError(
            "PROVIDER_CLEANUP_UNAVAILABLE", "生成服务的临时文件需要人工核对。", status_code=503
        )
    root = Path(settings.comfyui_managed_root).resolve()
    path = (root / relative).resolve()
    if not path.is_relative_to(root) or not relative.startswith(
        ("input/voyaura_", "output/voyaura/")
    ):
        raise AppError(
            "PROVIDER_CLEANUP_SCOPE_INVALID", "生成服务文件超出本任务清理范围。", status_code=409
        )
    if path.is_file():
        path.unlink()


def process_media_asset(asset_id, *, storage=None, scanner=None, session_factory=SessionLocal):
    asset_id = uuid.UUID(str(asset_id))
    storage = storage or get_media_storage()
    token = claim(
        session_factory,
        MediaAsset,
        asset_id,
        (MediaAsset.upload_status == "processing") & (MediaAsset.deletion_pending.is_(False)),
    )
    if token is None:
        with session_factory() as db:
            row = db.get(MediaAsset, asset_id)
            return row.upload_status if row else "missing"
    cleanup_id = None
    with LeaseGuard(session_factory, MediaAsset, asset_id, token) as guard, session_factory() as db:
        asset = db.get(MediaAsset, asset_id)
        asset.scan_status = "scanning"
        asset.processing_error = None
        db.commit()
        try:
            scanner = scanner or get_media_scanner()
            with TemporaryDirectory(prefix="voyaura-r3-media-") as temporary:
                temp = Path(temporary)
                raw_path = temp / ("upload" + (Path(asset.storage_key).suffix or ".bin"))
                thumbnail = temp / "thumbnail.webp"
                raw_key = asset.upload_storage_key or asset.storage_key
                maximum = (
                    settings.media_photo_max_bytes
                    if asset.kind == "photo"
                    else settings.media_vlog_max_bytes
                )
                storage.download_to_file(raw_key, str(raw_path), max_bytes=maximum)
                if (
                    asset.source_byte_size is not None
                    and raw_path.stat().st_size != asset.source_byte_size
                ):
                    raise AppError(
                        "MEDIA_SOURCE_CHANGED",
                        "上传字节大小与确认不一致，请重新上传。",
                        status_code=409,
                    )
                incoming_hash = sha256(raw_path)
                if asset.source_sha256 and incoming_hash != asset.source_sha256:
                    raise AppError(
                        "MEDIA_SOURCE_CHANGED",
                        "上传字节在确认后发生变化，请重新上传。",
                        status_code=409,
                    )
                scan = scanner.scan(str(raw_path))
                if scan.infected:
                    raise AppError(
                        "MEDIA_MALWARE_DETECTED", "媒体文件未通过安全扫描。", status_code=422
                    )
                guard.check(db)
                prefix = raw_key.rsplit("/", 1)[0]
                if asset.kind == "photo":
                    sanitized = sanitize_image(raw_path.read_bytes(), asset.mime_type)
                    content = temp / ("private" + raw_path.suffix)
                    content.write_bytes(sanitized.data)
                    derived = create_photo_thumbnail(str(content), str(thumbnail))
                    asset.width, asset.height = sanitized.width, sanitized.height
                    asset.thumbnail_width, asset.thumbnail_height = derived.width, derived.height
                    asset.exif_status = "removed"
                else:
                    from app.integrations.media_processing import transcode_private_video

                    content = temp / "private.mp4"
                    transcode_private_video(
                        str(raw_path),
                        str(content),
                        ffmpeg_path=settings.ffmpeg_path,
                        ffprobe_path=settings.ffprobe_path,
                        max_seconds=settings.media_vlog_max_seconds,
                    )
                    derived = create_video_cover(
                        str(content),
                        str(thumbnail),
                        ffmpeg_path=settings.ffmpeg_path,
                        ffprobe_path=settings.ffprobe_path,
                    )
                    asset.width, asset.height = derived.width, derived.height
                    asset.duration_seconds = derived.duration_seconds
                    asset.thumbnail_width, asset.thumbnail_height = (
                        derived.thumbnail_width,
                        derived.thumbnail_height,
                    )
                    asset.mime_type = "video/mp4"
                if content.stat().st_size > maximum:
                    raise AppError(
                        "MEDIA_DERIVED_TOO_LARGE", "处理后文件超过媒体大小限制。", status_code=413
                    )
                content_key = f"{prefix}/private{content.suffix}"
                thumbnail_key = f"{prefix}/thumbnail.webp"
                guard.check(db)
                # Persist the intended object keys before writing any derivative.
                # A later failure/delete can then remove even a partial upload.
                asset.storage_key = content_key
                asset.thumbnail_key = thumbnail_key
                db.commit()
                storage.upload_file(content_key, str(content), content_type=asset.mime_type)
                storage.upload_file(thumbnail_key, str(thumbnail), content_type="image/webp")
                guard.check(db)
                asset.content_sha256 = sha256(content)
                asset.byte_size = content.stat().st_size
                asset.storage_key = content_key
                asset.thumbnail_key = thumbnail_key
                asset.thumbnail_mime_type = "image/webp"
                if asset.retention_policy == "sanitized_only":
                    asset.source_sha256 = incoming_hash
                    asset.source_byte_size = raw_path.stat().st_size
                    asset.original_cleanup_status = "pending"
                    memory = db.get(CityMemory, asset.memory_id)
                    cleanup = add_cleanup(
                        db,
                        user_id=memory.user_id,
                        kind="temporary",
                        target_id=asset.id,
                        keys=[raw_key],
                        upload_expires_at=utc(asset.upload_expires_at).isoformat()
                        if asset.upload_expires_at
                        else None,
                    )
                    cleanup_id = cleanup.id
                asset.upload_status = "ready"
                asset.scan_status = "clean"
                asset.failure_code = None
                asset.processing_error = None
                asset.processed_at = datetime.now(UTC)
                asset.work_token = None
                asset.work_expires_at = None
                db.commit()
        except Exception as error:  # noqa: BLE001 - persist failure at worker boundary
            db.rollback()
            asset = db.get(MediaAsset, asset_id)
            if asset and asset.work_token == token:
                asset.upload_status = "failed"
                code = error.code if isinstance(error, AppError) else "MEDIA_PROCESSING_ERROR"
                asset.scan_status = "infected" if code == "MEDIA_MALWARE_DETECTED" else "error"
                asset.failure_code = code
                asset.processing_error = (
                    error.message[:500] if isinstance(error, AppError) else "媒体处理尚未完成。"
                )
                asset.work_token = None
                asset.work_expires_at = None
                if code == "MEDIA_MALWARE_DETECTED":
                    cleanup = add_cleanup(
                        db,
                        user_id=asset.memory.user_id,
                        kind="temporary",
                        target_id=asset.id,
                        keys=[asset.upload_storage_key or asset.storage_key],
                        upload_expires_at=utc(asset.upload_expires_at).isoformat()
                        if asset.upload_expires_at
                        else None,
                    )
                    cleanup_id = cleanup.id
                db.commit()
            log.warning("media_processing_failed asset=%s type=%s", asset_id, type(error).__name__)
            if cleanup_id:
                finish_cleanup(cleanup_id, storage=storage, session_factory=session_factory)
            return (
                "infected"
                if isinstance(error, AppError) and error.code == "MEDIA_MALWARE_DETECTED"
                else "failed"
            )
    if cleanup_id:
        finish_cleanup(cleanup_id, storage=storage, session_factory=session_factory)
    return "ready"
