"""Service-level worker heartbeat; task leases remain independent."""
import logging
import threading
import uuid
from datetime import UTC, datetime

from app.database import SessionLocal
from app.models import WorkerHeartbeat


class WorkerPulse:
    def __init__(self, kind):
        self.kind, self.id, self.current = kind, uuid.uuid4(), None
        self.stopped = threading.Event()
        self.status = "running"

    def beat(self, status=None):
        with SessionLocal() as db:
            row = db.get(WorkerHeartbeat, self.id)
            if row is None:
                row = WorkerHeartbeat(id=self.id, kind=self.kind)
                db.add(row)
            row.updated_at = datetime.now(UTC)
            row.status, row.current_job_id = status or self.status, self.current
            db.commit()

    def loop(self):
        while not self.stopped.wait(10):
            try:
                self.beat()
            except Exception:  # Heartbeat failure must not claim readiness.
                logging.getLogger("voyaura.worker-status").exception("worker_heartbeat_failed")

    def __enter__(self):
        self.beat()
        self.thread = threading.Thread(target=self.loop, daemon=True); self.thread.start()
        return self

    def __exit__(self, *args):
        self.stopped.set(); self.thread.join(timeout=2)
        self.beat("stopped")
