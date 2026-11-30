"""Poll committed database jobs; a Redis outage cannot lose accepted work."""

import argparse
import logging
import time
from datetime import UTC, datetime

from sqlalchemy import or_, update
from sqlalchemy.exc import SQLAlchemyError

from app.database import SessionLocal
from app.errors import AppError
from app.job_leases import MAX_ATTEMPTS, pending_ids
from app.media_lifecycle import finish_cleanup, process_media_asset
from app.models import ImageGenerationJob, MediaAsset, ObjectCleanup
from app.worker_status import WorkerPulse

log = logging.getLogger("voyaura.durable-worker")


def exhaust_leases(db):
    """A repeatedly killed task must have a visible terminal state."""
    now = datetime.now(UTC)
    for model, eligibility, values in (
        (
            MediaAsset,
            MediaAsset.upload_status == "processing",
            {
                "upload_status": "failed",
                "scan_status": "error",
                "failure_code": "MEDIA_WORKER_INTERRUPTED",
                "processing_error": "处理多次中断，请主动重试。",
            },
        ),
        (
            ImageGenerationJob,
            ImageGenerationJob.status.in_(["queued", "running"]),
            {
                "status": "unknown",
                "failure_code": "IMAGE_RESULT_UNKNOWN",
                "failure_message": "执行结果需要核对，请查询结果；不会自动重新生成。",
            },
        ),
        (
            ObjectCleanup,
            ObjectCleanup.status.in_(["queued", "running"]),
            {"status": "failed", "last_error": "清理多次中断，请重试。"},
        ),
    ):
        db.execute(
            update(model)
            .where(
                eligibility,
                model.work_attempts >= MAX_ATTEMPTS,
                or_(model.work_expires_at.is_(None), model.work_expires_at <= now),
            )
            .values(**values, work_token=None, work_expires_at=None)
        )
    db.commit()


def _run(kind, pulse):
    parser = argparse.ArgumentParser(description=f"Durable {kind} worker")
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    if kind == "image":
        from app.image_jobs import process_image_job
        from app.integrations.image_queue import get_image_queue

        model, work, queue = ImageGenerationJob, process_image_job, get_image_queue()
        eligible = model.status.in_(["queued", "running"]) & model.deletion_pending.is_(False)
    else:
        from app.integrations.media_queue import get_media_queue

        model, work, queue = MediaAsset, process_media_asset, get_media_queue()
        eligible = (model.upload_status == "processing") & model.deletion_pending.is_(False)
    last_expiry_cleanup = 0
    while True:
        try:
            from app.maintenance import mode, validate_binding
            with SessionLocal() as control_db:
                validate_binding(control_db)
                paused = mode(control_db) == "paused"
            if paused:
                pulse.current = None
                pulse.status = "paused"
                if args.once:return 0
                time.sleep(1)
                continue
            pulse.status = "running"
            if kind == "media" and time.monotonic() - last_expiry_cleanup > 60:
                from app.media_cleanup import cleanup_expired_media_uploads

                cleanup_expired_media_uploads()
                last_expiry_cleanup = time.monotonic()
            with SessionLocal() as db:
                exhaust_leases(db)
                ids = pending_ids(db, model, eligible)
                cleanups = (
                    pending_ids(db, ObjectCleanup, ObjectCleanup.status.in_(["queued", "running"]))
                    if kind == "media"
                    else []
                )
            for target_id in cleanups:
                log.info("cleanup id=%s status=%s", target_id, finish_cleanup(target_id))
            for target_id in ids:
                pulse.current = target_id
                log.info("job id=%s status=%s", target_id, work(target_id))
            pulse.current = None
            if args.once:
                return 0
            try:
                queue.dequeue(timeout_seconds=1)
            except AppError:
                # Redis is a latency optimisation only; never exit on its outage.
                time.sleep(1)
        except (AppError, SQLAlchemyError):
            log.exception("durable_worker_cycle_failed")
            if args.once:
                return 1
            time.sleep(2)


def run(kind):
    with WorkerPulse(kind) as pulse:
        return _run(kind, pulse)
