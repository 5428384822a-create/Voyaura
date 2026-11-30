"""Maintenance fences API commits and job claims across processes, including SQLite."""

import threading
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, event, func, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.errors import AppError
from app.models import (
    ApiWriteLease,
    ImageGenerationJob,
    MaintenanceControl,
    MediaAsset,
    ObjectCleanup,
)

TTL_SECONDS = 60


def utc(value):
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def ensure_control(db):
    dialect = db.get_bind().dialect.name
    if dialect == "sqlite":
        from sqlalchemy.dialects.sqlite import insert
    elif dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    else:
        raise AppError(
            "MAINTENANCE_DATABASE_UNSUPPORTED", "此数据库尚未支持维护门禁。", status_code=503
        )
    db.execute(
        insert(MaintenanceControl)
        .values(id=1, mode="running", revision=0, changed_at=datetime.now(UTC))
        .on_conflict_do_nothing(index_elements=["id"])
    )


def mode(db):
    return db.scalar(select(MaintenanceControl.mode).where(MaintenanceControl.id == 1)) or "running"


def claim_allowed(db):
    validate_binding(db)
    ensure_control(db)
    # Same row serializes pause with both API admission and DB worker claim.
    changed = db.execute(
        update(MaintenanceControl)
        .where(MaintenanceControl.id == 1, MaintenanceControl.mode != "paused")
        .values(revision=MaintenanceControl.revision + 1)
    )
    return changed.rowcount == 1


@event.listens_for(Session, "before_commit")
def fence_expired_api_writer(db):
    token = db.info.get("api_write_lease")
    if token is None:
        return
    session_id = db.info.get("account_session_id")
    if session_id:
        from app.config import settings
        from app.models import AccountSession

        current = db.execute(
            select(
                AccountSession.revoked_at, AccountSession.expires_at, AccountSession.last_seen_at
            )
            .where(AccountSession.id == session_id)
            .with_for_update()
        ).first()
        now = datetime.now(UTC)
        if (
            not current
            or current.revoked_at
            or utc(current.expires_at) <= now
            or utc(current.last_seen_at)
            <= now - timedelta(hours=min(max(settings.session_idle_hours, 1), 720))
        ):
            raise AppError(
                "AUTH_SESSION_EXPIRED", "登录已失效，本次修改未保存，请重新登录。", status_code=401
            )
    expires = db.scalar(select(ApiWriteLease.expires_at).where(ApiWriteLease.id == token))
    if expires is None or utc(expires) <= datetime.now(UTC):
        raise AppError(
            "API_WRITE_LEASE_LOST",
            "本次写入已中断，输入尚未保存，请刷新状态后重试。",
            status_code=409,
            retryable=True,
        )


class Admission:
    def __init__(self, sessions):
        self.sessions = sessions
        self.id = uuid.uuid4()
        self.stopped = threading.Event()

    def acquire(self):
        with self.sessions() as db:
            ensure_control(db)
            changed = db.execute(
                update(MaintenanceControl)
                .where(MaintenanceControl.id == 1, MaintenanceControl.mode == "running")
                .values(revision=MaintenanceControl.revision + 1)
            )
            if changed.rowcount != 1:
                db.rollback()
                raise AppError(
                    "SYSTEM_MAINTENANCE",
                    "正在维护，输入尚未保存，请稍后重试。",
                    status_code=503,
                    retryable=True,
                )
            db.add(
                ApiWriteLease(
                    id=self.id, expires_at=datetime.now(UTC) + timedelta(seconds=TTL_SECONDS)
                )
            )
            db.commit()
        self.thread = threading.Thread(target=self.loop, daemon=True)
        self.thread.start()

    def loop(self):
        while not self.stopped.wait(10):
            try:
                with self.sessions() as db:
                    changed = db.execute(
                        update(ApiWriteLease)
                        .where(
                            ApiWriteLease.id == self.id,
                            ApiWriteLease.expires_at > datetime.now(UTC),
                        )
                        .values(expires_at=datetime.now(UTC) + timedelta(seconds=TTL_SECONDS))
                    )
                    db.commit()
                    if changed.rowcount != 1:
                        return
            except SQLAlchemyError:
                # No expiry extension on failure; future commits will fail closed.
                return

    def close(self):
        self.stopped.set()
        self.thread.join(timeout=2)
        with self.sessions() as db:
            db.execute(delete(ApiWriteLease).where(ApiWriteLease.id == self.id))
            db.commit()


@contextmanager
def admitted_write(db, method):
    if method in {"GET", "HEAD", "OPTIONS"}:
        yield
        return
    admission = Admission(sessionmaker(bind=db.get_bind(), expire_on_commit=False))
    admission.acquire()
    db.info["api_write_lease"] = admission.id
    try:
        yield
    finally:
        db.info.pop("api_write_lease", None)
        # The endpoint owns its explicit commits. Never commit its remaining work here.
        db.rollback()
        admission.close()


def backlog(db):
    now = datetime.now(UTC)

    def count(model, condition):
        return db.scalar(select(func.count()).select_from(model).where(condition))

    return {
        "api_writes": count(ApiWriteLease, ApiWriteLease.expires_at > now),
        "media_pending": count(MediaAsset, MediaAsset.upload_status.in_(["pending", "processing"])),
        "image_unresolved": count(
            ImageGenerationJob, ImageGenerationJob.status.in_(["queued", "running", "unknown"])
        ),
        "cleanup_unresolved": count(
            ObjectCleanup,
            (ObjectCleanup.kind != "temporary") & (ObjectCleanup.status != "succeeded"),
        ),
        "media_leases": count(MediaAsset, MediaAsset.work_token.is_not(None)),
        "image_leases": count(ImageGenerationJob, ImageGenerationJob.work_token.is_not(None)),
        "cleanup_leases": count(ObjectCleanup, ObjectCleanup.work_token.is_not(None)),
    }


def begin_drain(db):
    ensure_control(db)
    db.execute(
        update(MaintenanceControl)
        .where(MaintenanceControl.id == 1, MaintenanceControl.mode == "running")
        .values(
            mode="draining", revision=MaintenanceControl.revision + 1, changed_at=datetime.now(UTC)
        )
    )
    db.commit()


def finish_pause(db):
    ensure_control(db)
    db.execute(
        update(MaintenanceControl)
        .where(MaintenanceControl.id == 1)
        .values(revision=MaintenanceControl.revision + 1)
    )
    if mode(db) == "running":
        db.rollback()
        raise AppError("MAINTENANCE_NOT_DRAINING", "请先进入等待维护状态。", status_code=409)
    counts = backlog(db)
    if any(counts.values()):
        db.rollback()
        return counts
    db.execute(
        update(MaintenanceControl)
        .where(MaintenanceControl.id == 1)
        .values(mode="paused", changed_at=datetime.now(UTC))
    )
    db.commit()
    return counts


def resume(db):
    ensure_control(db)
    db.execute(
        update(MaintenanceControl)
        .where(MaintenanceControl.id == 1)
        .values(
            mode="running", revision=MaintenanceControl.revision + 1, changed_at=datetime.now(UTC)
        )
    )
    db.commit()


def validate_binding(db):
    from pathlib import Path

    from app.config import settings
    from app.models import RestoreBinding

    row = db.get(RestoreBinding, 1)
    if row is None:
        return
    if row.status != "verified":
        raise AppError(
            "RESTORE_INCOMPLETE",
            "恢复尚未完整验证，实例保持暂停，请维护人员核对。",
            status_code=503,
        )
    if row.bucket != settings.minio_bucket or row.endpoint != settings.minio_endpoint:
        raise AppError(
            "RESTORE_STORAGE_BINDING_MISMATCH",
            "恢复实例的存储配置与已核对目标不一致，请维护人员处理。",
            status_code=503,
        )
    if (
        row.provider_root
        and Path(row.provider_root).resolve() != Path(settings.comfyui_managed_root).resolve()
    ):
        raise AppError(
            "RESTORE_PROVIDER_BINDING_MISMATCH",
            "恢复实例的Provider文件目录不匹配，请维护人员处理。",
            status_code=503,
        )
