"""Real API/database, explicitly simulated provider faults; no cloud result claims."""
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from test_agent import ctx as base_fixture
from test_media_workflow import create_job, ready
from test_media_workflow import media as media_fixture

from app import image_recovery
from app.config import settings
from app.models import ImageGenerationJob, WorkerHeartbeat
from app.routers import system_status
from app.worker_status import WorkerPulse


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    yield from base_fixture.__wrapped__(tmp_path, monkeypatch)


@pytest.fixture
def media(ctx):
    yield from (item for item in [media_fixture.__wrapped__(ctx)])


@pytest.fixture
def unknown(ctx, media, monkeypatch):
    _, _, asset, _ = ready(ctx, media)
    job_id, _ = create_job(ctx, asset)
    with ctx.sessions.begin() as db:
        job = db.get(ImageGenerationJob, job_id)
        job.status = "unknown"
        job.provider = "comfyui"
        job.provider_job_id = str(job_id)
        job.provider_metadata = {"stage": "uploading", "provider_files": [], "provider_instance": "original"}
        job.submission_started_at = datetime.now(UTC)
    monkeypatch.setattr(settings, "comfyui_base_url", "http://127.0.0.1:8189")
    monkeypatch.setattr(image_recovery, "local_instance", lambda: "original")
    return job_id


def provider(monkeypatch, job_id, *, active=False, entry=None, queue=None, unavailable=False):
    calls = []
    def respond(request):
        calls.append((request.method, request.url.path))
        if request.method == "POST" and request.url.path == "/history":
            return httpx.Response(200, json={})
        assert request.method == "GET", "Recovery must never resubmit a prompt"
        if unavailable:
            raise httpx.ConnectError("Explicit test outage", request=request)
        if request.url.path == "/queue":
            return httpx.Response(200, json=queue if queue is not None else {"queue_running": [[1, str(job_id)]] if active else [], "queue_pending": []})
        return httpx.Response(200, json={} if entry is None else {str(job_id): entry})
    original = httpx.Client
    monkeypatch.setattr(image_recovery.httpx, "Client", lambda **kwargs: original(transport=httpx.MockTransport(respond), **kwargs))
    return calls


def preview(ctx, job):
    return ctx.client.post(f"/api/v1/image-jobs/{job}/close-preview", json={})


def confirm(ctx, job, token, ack=True):
    return ctx.client.post(f"/api/v1/image-jobs/{job}/close-confirm", json={"confirmation_token": token, "acknowledge": ack})


@pytest.mark.parametrize("fault,code", [
    ("active", "IMAGE_CLOSE_STILL_ACTIVE"), ("offline", "IMAGE_CLOSE_PROVIDER_UNAVAILABLE"),
    ("bad_queue", "IMAGE_CLOSE_PROVIDER_UNAVAILABLE"), ("bad_history", "IMAGE_CLOSE_PROVIDER_UNAVAILABLE"),
    ("output", "IMAGE_CLOSE_RESULT_AVAILABLE"), ("unproven", "IMAGE_CLOSE_UNPROVEN"),
])
def test_unknown_does_not_become_terminal_without_evidence(ctx, media, unknown, monkeypatch, fault, code):
    kwargs = {"active": fault == "active", "unavailable": fault == "offline"}
    if fault == "bad_queue":
        kwargs["queue"] = {"queue_running": [["unrecognized"]], "queue_pending": []}
    if fault == "bad_history":
        kwargs["entry"] = "unrecognized"
    if fault == "output":
        kwargs["entry"] = {"outputs": {"8": {"images": [{"filename": "recover.png"}]}}, "status": {"completed": True}}
    if fault == "unproven":
        with ctx.sessions.begin() as db:
            db.get(ImageGenerationJob, unknown).provider_metadata = {"workflow_sha256": "submitted", "provider_instance": "original"}
    provider(monkeypatch, unknown, **kwargs)
    response = preview(ctx, unknown)
    assert response.json()["error"]["code"] == code
    with ctx.sessions() as db:
        assert db.get(ImageGenerationJob, unknown).status == "unknown"


@pytest.mark.parametrize("reason", ["prompt_not_submitted", "provider_reported_error", "original_local_process_replaced"])
def test_explicit_close_is_bound_to_evidence_and_allows_delete(ctx, media, unknown, monkeypatch, reason):
    entry = {"status": {"status_str": "error"}, "outputs": {}} if reason == "provider_reported_error" else None
    if reason == "original_local_process_replaced":
        with ctx.sessions.begin() as db:
            db.get(ImageGenerationJob, unknown).provider_metadata = {"workflow_sha256": "submitted", "provider_instance": "previous"}
    calls = provider(monkeypatch, unknown, entry=entry)
    response = preview(ctx, unknown)
    assert response.status_code == 200, response.text
    evidence = response.json()
    assert evidence["reason"] == reason
    assert confirm(ctx, unknown, evidence["confirmation_token"], False).status_code == 409
    assert confirm(ctx, unknown, evidence["confirmation_token"] + "x").status_code == 409
    closed = confirm(ctx, unknown, evidence["confirmation_token"])
    assert closed.status_code == 200, closed.text
    assert closed.json()["status"] == "closed"
    assert confirm(ctx, unknown, evidence["confirmation_token"]).status_code == 409
    assert all(method == "GET" for method, _ in calls)
    with ctx.sessions() as db:
        audit = db.get(ImageGenerationJob, unknown).provider_metadata["closure"]
        assert audit["closed_by"] == str(ctx.owner_id)
        assert audit["reason"] == reason
    deleted = ctx.client.post(f"/api/v1/image-jobs/{unknown}/delete-confirm", json={"client_request_id": str(uuid.uuid4())})
    assert deleted.status_code == 200, deleted.text


def test_close_token_expires_and_cannot_cross_jobs_or_owner(ctx, media, unknown, monkeypatch):
    provider(monkeypatch, unknown)
    token = preview(ctx, unknown).json()["confirmation_token"]
    with ctx.sessions.begin() as db:
        db.get(ImageGenerationJob, unknown).updated_at = datetime.now(UTC)
    assert confirm(ctx, unknown, token).status_code == 409
    token = preview(ctx, unknown).json()["confirmation_token"]
    import time
    now = time.time()
    monkeypatch.setattr(image_recovery.time, "time", lambda: now + 121)
    assert confirm(ctx, unknown, token).status_code == 409
    with ctx.sessions.begin() as db:
        db.get(ImageGenerationJob, unknown).user_id = ctx.other_id
    assert preview(ctx, unknown).status_code == 404


def test_close_requires_absent_local_work_lease(ctx, media, unknown, monkeypatch):
    provider(monkeypatch, unknown)
    with ctx.sessions.begin() as db:
        db.get(ImageGenerationJob, unknown).work_token = uuid.uuid4()
    assert preview(ctx, unknown).json()["error"]["code"] == "IMAGE_CLOSE_STATE_CONFLICT"


def test_private_readiness_heartbeats_and_degraded_dependency(ctx, media, monkeypatch):
    class RedisReady:
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def ping(self):
            return True
    monkeypatch.setattr(system_status.Redis, "from_url", lambda *a, **k: RedisReady())
    monkeypatch.setattr(system_status, "get_media_storage", lambda: type("Store", (), {"client": type("S3", (), {"bucket_exists": lambda *args: True})()})())
    monkeypatch.setattr(settings, "image_provider", "disabled")
    with ctx.sessions.begin() as db:
        for kind in ("media", "image"):
            db.add(WorkerHeartbeat(id=uuid.uuid4(), kind=kind, status="running", updated_at=datetime.now(UTC)))
    response = ctx.client.get("/api/v1/system/readiness")
    assert response.status_code == 200
    assert response.json()["status"] == "ready"
    assert ctx.client.get("/api/v1/system/readiness", headers={"Authorization": "Bearer wrong"}).status_code == 401
    class RedisBroken:
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def ping(self):
            raise OSError("password=this-must-not-leak")
    monkeypatch.setattr(system_status.Redis, "from_url", lambda *a, **k: RedisBroken())
    degraded = ctx.client.get("/api/v1/system/readiness")
    assert degraded.json()["status"] == "degraded"
    assert "this-must-not-leak" not in degraded.text
    with ctx.sessions.begin() as db:
        for row in db.query(WorkerHeartbeat):
            row.updated_at = datetime.now(UTC) - timedelta(minutes=1)
    assert ctx.client.get("/api/v1/system/readiness").json()["checks"]["media_worker"] == "stale_or_missing"


def test_worker_heartbeat_stops_and_records_current_task(ctx, monkeypatch):
    from app import worker_status
    monkeypatch.setattr(worker_status, "SessionLocal", ctx.sessions)
    pulse = WorkerPulse("image")
    with pulse:
        pulse.current = uuid.uuid4()
        pulse.beat()
        with ctx.sessions() as db:
            assert db.get(WorkerHeartbeat, pulse.id).current_job_id == pulse.current
    with ctx.sessions() as db:
        assert db.get(WorkerHeartbeat, pulse.id).status == "stopped"


def test_reconcile_cannot_reset_an_existing_work_lease(ctx, media, unknown):
    lease=uuid.uuid4()
    with ctx.sessions.begin() as db:
        db.get(ImageGenerationJob,unknown).work_token=lease
    response=ctx.client.post(f"/api/v1/image-jobs/{unknown}/reconcile",json={})
    assert response.status_code==409
    assert response.json()["error"]["code"]=="IMAGE_RECOVERY_BUSY"
    with ctx.sessions() as db:
        assert db.get(ImageGenerationJob,unknown).work_token==lease
