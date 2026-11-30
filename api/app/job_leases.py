"""Database rows are the durable queue; Redis is only a best-effort wake signal."""

import logging
import threading
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import or_, select, update

from app.errors import AppError

log = logging.getLogger("voyaura.jobs")
LEASE_SECONDS = 180
MAX_ATTEMPTS = 3


def utc(value):
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def claim(session_factory, model, target_id, eligibility, *, max_attempts=MAX_ATTEMPTS):
    now = datetime.now(UTC)
    token = uuid.uuid4()
    with session_factory() as db:
        from app.maintenance import claim_allowed
        if not claim_allowed(db):
            db.rollback()
            return None
        changed = db.execute(
            update(model)
            .where(
                model.id == target_id,
                eligibility,
                model.work_attempts < max_attempts,
                or_(model.work_expires_at.is_(None), model.work_expires_at <= now),
            )
            .values(
                work_token=token,
                work_expires_at=now + timedelta(seconds=LEASE_SECONDS),
                work_attempts=model.work_attempts + 1,
            )
            .execution_options(synchronize_session=False)
        )
        db.commit()
        return token if changed.rowcount == 1 else None


def pending_ids(db, model, eligibility, limit=20):
    now = datetime.now(UTC)
    return list(
        db.scalars(
            select(model.id)
            .where(
                eligibility,
                model.work_attempts < MAX_ATTEMPTS,
                or_(model.work_expires_at.is_(None), model.work_expires_at <= now),
            )
            .order_by(model.created_at, model.id)
            .limit(limit)
        )
    )


class LeaseGuard:
    def __init__(self, sessions, model, target_id, token):
        self.sessions, self.model, self.target_id, self.token = sessions, model, target_id, token
        self.stopped = threading.Event()
        self.lost = False

    def renew(self):
        with self.sessions() as db:
            changed = db.execute(
                update(self.model)
                .where(
                    self.model.id == self.target_id,
                    self.model.work_token == self.token,
                )
                .values(work_expires_at=datetime.now(UTC) + timedelta(seconds=LEASE_SECONDS))
                .execution_options(synchronize_session=False)
            )
            db.commit()
            if changed.rowcount != 1:
                self.lost = True

    def check(self, db=None):
        if self.lost:
            raise AppError(
                "JOB_LEASE_LOST", "任务已由其他进程接管，当前进程停止写入。", status_code=409
            )
        if db is not None:
            # Keep the caller's unsaved derived metadata intact.
            with db.no_autoflush:
                expires = db.scalar(
                    select(self.model.work_expires_at).where(
                        self.model.id == self.target_id, self.model.work_token == self.token
                    )
                )
            if expires is None or utc(expires) <= datetime.now(UTC):
                self.lost = True
                raise AppError("JOB_LEASE_LOST", "任务领取已过期。", status_code=409)

    def _heartbeat(self):
        while not self.stopped.wait(10):
            try:
                self.renew()
            except Exception:
                log.exception("job_heartbeat_failed target_id=%s", self.target_id)

    def __enter__(self):
        self.thread = threading.Thread(target=self._heartbeat, daemon=True)
        self.thread.start()
        return self

    def __exit__(self, *args):
        self.stopped.set()
        self.thread.join(timeout=2)


def notify(queue, target_id):
    try:
        queue.enqueue(str(target_id))
    except AppError:
        log.warning("redis_wake_unavailable target_id=%s; durable DB worker will poll", target_id)
