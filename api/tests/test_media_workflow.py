"""R3 failure/concurrency tests. All providers/storage below are explicit test doubles."""

import hashlib
import io
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from PIL import Image
from sqlalchemy import func, select
from test_agent import ctx as base_fixture
from test_api import CleanMediaScanner, FakeMediaStorage
from test_trip_memories import record, trip

from app.config import settings
from app.durable_worker import exhaust_leases
from app.errors import AppError
from app.image_jobs import process_image_job
from app.integrations.comfy_tasks import ReliableComfyProvider
from app.integrations.image_provider import (
    GeneratedImage,
    ImageProviderInfo,
    get_image_provider_info,
)
from app.integrations.image_queue import get_image_queue
from app.integrations.media_queue import get_media_queue
from app.integrations.media_storage import get_media_storage
from app.job_leases import LeaseGuard, claim
from app.main import app
from app.media_lifecycle import finish_cleanup, process_media_asset
from app.models import CityMemory, ImageGenerationJob, MediaAsset, MediaMutation, ObjectCleanup


class WakeUnavailable:
    def enqueue(self, value):
        raise AppError("MEDIA_QUEUE_UNAVAILABLE", "Explicit test Redis outage", status_code=503)


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    yield from base_fixture.__wrapped__(tmp_path, monkeypatch)


@pytest.fixture
def media(ctx):
    storage = FakeMediaStorage()
    app.dependency_overrides[get_media_storage] = lambda: storage
    app.dependency_overrides[get_media_queue] = lambda: WakeUnavailable()
    app.dependency_overrides[get_image_queue] = lambda: WakeUnavailable()
    app.dependency_overrides[get_image_provider_info] = lambda: ImageProviderInfo(
        "comfyui", True, ()
    )
    return storage


def png():
    stream = io.BytesIO()
    Image.new("RGB", (48, 32), "#b96743").save(stream, format="PNG")
    return stream.getvalue()


def uploaded(ctx, media):
    t = trip(ctx)
    r = record(ctx, t)
    data = png()
    path = f"/api/v1/cities/440100/memories/{r['id']}/media"
    intent = ctx.client.post(
        path + "/upload-intents",
        json={
            "client_request_id": str(uuid.uuid4()),
            "kind": "photo",
            "filename": "[TEST]coast.png",
            "mime_type": "image/png",
            "byte_size": len(data),
        },
    )
    assert intent.status_code == 200, intent.text
    media.objects[media.last_key] = (data, "image/png")
    asset_id = intent.json()["asset_id"]
    completed = ctx.client.post(f"{path}/{asset_id}/complete", json={})
    assert completed.status_code == 200, completed.text
    return t, r, uuid.UUID(asset_id), path


def ready(ctx, media):
    t, r, asset_id, path = uploaded(ctx, media)
    assert (
        process_media_asset(
            asset_id, storage=media, scanner=CleanMediaScanner(), session_factory=ctx.sessions
        )
        == "ready"
    )
    return t, r, asset_id, path


def create_job(ctx, asset_id):
    response = ctx.client.post(
        "/api/v1/image-jobs",
        json={
            "client_request_id": str(uuid.uuid4()),
            "source_asset_id": str(asset_id),
            "style_id": "watercolor_postcard",
            "caption_mode": "travel_stamp",
            "allow_source_processing": True,
        },
    )
    assert response.status_code == 200, response.text
    return uuid.UUID(response.json()["job"]["id"]), response.json()["job"]


def test_committed_media_and_image_jobs_survive_redis_outage(ctx, media):
    t, r, asset_id, _ = ready(ctx, media)
    job_id, job = create_job(ctx, asset_id)
    with ctx.sessions() as db:
        assert db.get(MediaAsset, asset_id).upload_status == "ready"
        assert db.get(ImageGenerationJob, job_id).status == "queued"
    assert job["source_snapshot"]["trip_id"] == t["id"]
    assert job["source_snapshot"]["memory_id"] == r["id"]
    assert job["source_snapshot"]["content_sha256"]
    assert job["caption"]["date"] == "2025-01-02"


def test_model_requires_explicit_one_photo_permission(ctx, media):
    _, _, asset_id, _ = ready(ctx, media)
    response = ctx.client.post(
        "/api/v1/image-jobs",
        json={
            "client_request_id": str(uuid.uuid4()),
            "source_asset_id": str(asset_id),
            "style_id": "retro_film",
        },
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "IMAGE_CONSENT_REQUIRED"
    with ctx.sessions() as db:
        assert db.scalar(select(func.count(ImageGenerationJob.id))) == 0


def test_unscanned_legacy_file_is_visible_as_metadata_not_signed_content(ctx, media):
    t, r, asset_id, _ = ready(ctx, media)
    with ctx.sessions.begin() as db:
        asset = db.get(MediaAsset, asset_id)
        asset.scan_status = "not_scanned"
        asset.retention_policy = "legacy_processed"
        asset.source_sha256 = None
    data = ctx.client.get(f"/api/v1/trips/{t['id']}/records/{r['id']}/media").json()
    assert data["media"] == []
    assert data["tasks"][0]["asset_id"] == str(asset_id)
    assert "历史文件" in data["tasks"][0]["failure_message"]


def test_record_media_never_mixes_two_trips_or_another_owner(ctx, media):
    a, r, asset_id, _ = ready(ctx, media)
    b = trip(ctx)
    owned = ctx.client.get(f"/api/v1/trips/{a['id']}/records/{r['id']}/media")
    assert owned.status_code == 200
    assert [item["id"] for item in owned.json()["media"]] == [str(asset_id)]
    assert ctx.client.get(f"/api/v1/trips/{b['id']}/records/{r['id']}/media").status_code == 404
    with ctx.sessions.begin() as db:
        db.get(CityMemory, uuid.UUID(r["id"])).user_id = ctx.other_id
    assert ctx.client.get(f"/api/v1/trips/{a['id']}/records/{r['id']}/media").status_code == 404


def test_media_claim_prevents_concurrent_scans(ctx, media):
    _, _, asset_id, _ = uploaded(ctx, media)
    entered, release = threading.Event(), threading.Event()

    class BlockingScanner(CleanMediaScanner):
        calls = 0

        def scan(self, path):
            self.calls += 1
            entered.set()
            assert release.wait(10)
            return super().scan(path)

    scanner = BlockingScanner()
    with ThreadPoolExecutor(max_workers=2) as pool:
        future = pool.submit(
            process_media_asset,
            asset_id,
            storage=media,
            scanner=scanner,
            session_factory=ctx.sessions,
        )
        assert entered.wait(10)
        assert (
            process_media_asset(
                asset_id, storage=media, scanner=scanner, session_factory=ctx.sessions
            )
            == "processing"
        )
        release.set()
        assert future.result() == "ready"
    assert scanner.calls == 1


def test_lease_validation_does_not_erase_unflushed_metadata(ctx, media):
    _, _, asset_id, _ = uploaded(ctx, media)
    token = claim(ctx.sessions, MediaAsset, asset_id, MediaAsset.upload_status == "processing")
    with ctx.sessions() as db:
        asset = db.get(MediaAsset, asset_id)
        asset.width = 57
        LeaseGuard(ctx.sessions, MediaAsset, asset_id, token).check(db)
        assert asset.width == 57
        db.commit()


def test_source_tampering_is_detected_before_scan(ctx, media):
    _, _, asset_id, _ = uploaded(ctx, media)
    with ctx.sessions() as db:
        key = db.get(MediaAsset, asset_id).storage_key
    media.objects[key] = (png() + b"changed", "image/png")
    assert (
        process_media_asset(
            asset_id, storage=media, scanner=CleanMediaScanner(), session_factory=ctx.sessions
        )
        == "failed"
    )
    with ctx.sessions() as db:
        assert db.get(MediaAsset, asset_id).failure_code == "MEDIA_SOURCE_CHANGED"


def test_cleanup_failure_is_visible_and_resumes_same_intent(ctx, media, monkeypatch):
    _, r, asset_id, path = ready(ctx, media)
    remove = media.remove
    failed = False

    def fails_once(key):
        nonlocal failed
        if not failed:
            failed = True
            raise AppError("MEDIA_STORAGE_UNAVAILABLE", "Explicit delete failure", status_code=503)
        remove(key)

    monkeypatch.setattr(media, "remove", fails_once)
    payload = {"client_request_id": str(uuid.uuid4())}
    response = ctx.client.post(f"{path}/{asset_id}/delete-confirm", json=payload)
    assert response.status_code == 503
    with ctx.sessions() as db:
        assert db.get(MediaAsset, asset_id).deletion_pending
        cleanup = db.scalar(select(ObjectCleanup).where(ObjectCleanup.kind == "asset"))
        assert cleanup.status == "failed"
        assert db.scalar(select(func.count(MediaMutation.id))) == 0
    view = ctx.client.get(f"/api/v1/trips/{r['trip_id']}/records/{r['id']}/media").json()
    assert view["media"] == []
    assert view["tasks"][0]["deletion_pending"] is True
    assert (
        ctx.client.post(f"{path}/{asset_id}/delete-confirm", json=payload).json()["status"]
        == "deleted"
    )
    assert (
        ctx.client.post(f"{path}/{asset_id}/delete-confirm", json=payload).json()["status"]
        == "existing"
    )
    with ctx.sessions() as db:
        assert db.get(MediaAsset, asset_id) is None
        assert db.scalar(select(func.count(MediaMutation.id))) == 1


def test_worker_interruption_recovers_existing_provider_result_without_submission(ctx, media):
    _, _, asset_id, _ = ready(ctx, media)
    job_id, _ = create_job(ctx, asset_id)

    class InterruptedProvider:
        submissions = 0
        recovered = 0

        def generate_task(self, source_path, **kwargs):
            if not kwargs["recover_only"]:
                self.submissions += 1
                kwargs["on_submission"](str(job_id), {"model_names": ["explicit-test-model"]})
                raise SystemExit("Explicit worker interruption")
            self.recovered += 1
            return GeneratedImage(png(), "image/png", str(job_id), kwargs["metadata"])

    provider = InterruptedProvider()
    with pytest.raises(SystemExit):
        process_image_job(job_id, storage=media, provider=provider, session_factory=ctx.sessions)
    with ctx.sessions.begin() as db:
        job = db.get(ImageGenerationJob, job_id)
        assert job.status == "running" and job.submission_started_at
        job.work_expires_at = datetime.now(UTC) - timedelta(seconds=1)
    assert (
        process_image_job(job_id, storage=media, provider=provider, session_factory=ctx.sessions)
        == "succeeded"
    )
    assert provider.submissions == 1 and provider.recovered == 1
    with ctx.sessions() as db:
        job = db.get(ImageGenerationJob, job_id)
        assert job.work_attempts == 2
        assert (
            job.output_sha256
            == hashlib.sha256(media.objects[job.output_storage_key][0]).hexdigest()
        )


def test_ambiguous_execution_never_automatically_regenerates(ctx, media):
    _, _, asset_id, _ = ready(ctx, media)
    job_id, _ = create_job(ctx, asset_id)

    class AmbiguousProvider:
        calls = 0

        def generate(self, *args, **kwargs):
            self.calls += 1
            raise TimeoutError("Explicit ambiguous network result")

    provider = AmbiguousProvider()
    assert (
        process_image_job(job_id, storage=media, provider=provider, session_factory=ctx.sessions)
        == "unknown"
    )
    assert (
        process_image_job(job_id, storage=media, provider=provider, session_factory=ctx.sessions)
        == "unknown"
    )
    assert provider.calls == 1
    result = ctx.client.get(f"/api/v1/image-jobs/{job_id}").json()
    assert result["failure_code"] == "IMAGE_RESULT_UNKNOWN"
    assert not result["retryable"] and result["output_url"] is None


def test_exhausted_lease_is_not_left_spinning(ctx, media):
    _, _, asset_id, _ = uploaded(ctx, media)
    with ctx.sessions.begin() as db:
        db.get(MediaAsset, asset_id).work_attempts = 3
    with ctx.sessions() as db:
        exhaust_leases(db)
        assert db.get(MediaAsset, asset_id).upload_status == "failed"


def test_comfy_recovery_protocol_never_posts_prompt_again(ctx, media, tmp_path, monkeypatch):
    task_id = str(uuid.uuid4())
    source = tmp_path / "source.png"
    source.write_bytes(png())
    calls = []
    original_client = httpx.Client

    def handler(request):
        calls.append((request.method, request.url.path))
        if request.url.path == "/upload/image":
            return httpx.Response(200, json={"name": f"voyaura_{task_id}.png", "subfolder": ""})
        if request.url.path == "/prompt":
            return httpx.Response(200, json={"prompt_id": task_id})
        if request.url.path == f"/history/{task_id}":
            return httpx.Response(
                200,
                json={
                    task_id: {
                        "outputs": {
                            "9": {
                                "images": [
                                    {
                                        "filename": task_id + "_00001_.png",
                                        "subfolder": "voyaura",
                                        "type": "output",
                                    }
                                ]
                            }
                        },
                        "status": {"completed": True},
                    }
                },
            )
        if request.url.path == "/view":
            return httpx.Response(200, content=png(), headers={"content-type": "image/png"})
        raise AssertionError(request.url.path)

    from pathlib import Path

    monkeypatch.setattr(
        settings,
        "comfyui_workflow_path",
        str(Path(__file__).resolve().parents[2] / "infra/workflows/r3-sd15-img2img.json"),
    )
    for key, value in {
        "input": "2",
        "positive_prompt": "4",
        "negative_prompt": "5",
        "sampler": "7",
        "output": "9",
    }.items():
        monkeypatch.setattr(settings, f"comfyui_{key}_node_id", value)
    monkeypatch.setattr(
        httpx,
        "Client",
        lambda **kwargs: original_client(**kwargs, transport=httpx.MockTransport(handler)),
    )
    provider = ReliableComfyProvider()
    snapshots = []
    result = provider.generate_task(
        str(source),
        job_id=task_id,
        prompt="explicit test prompt",
        negative_prompt=None,
        preservation_level="high",
        on_submission=lambda *args: snapshots.append(args),
    )
    assert result.metadata["workflow"]["7"]["inputs"]["denoise"] == 0.35
    assert result.metadata["workflow_sha256"]
    assert snapshots[0][0] == task_id
    provider.generate_task(
        str(source),
        job_id=task_id,
        prompt="ignored on recovery",
        negative_prompt=None,
        preservation_level="high",
        on_submission=lambda *args: pytest.fail("Recovery submitted"),
        recover_only=True,
        metadata=result.metadata,
    )
    assert calls.count(("POST", "/prompt")) == 1
    assert calls.count(("POST", "/upload/image")) == 1


def test_unrecognised_defender_exit_two_is_not_an_infection(monkeypatch):
    from types import SimpleNamespace

    from app.integrations.media_scanner import WindowsDefenderScanner

    monkeypatch.setattr(
        "app.integrations.media_scanner.subprocess.run",
        lambda *args, **kwargs: SimpleNamespace(
            returncode=2, stdout="Scanner unavailable", stderr=""
        ),
    )
    with pytest.raises(AppError, match="无法识别"):
        WindowsDefenderScanner("explicit-test.exe").scan("explicit-test.png")


def test_provider_cleanup_cannot_delete_unowned_files(tmp_path, monkeypatch):
    from app.media_lifecycle import remove_owned_provider_file

    monkeypatch.setattr(settings, "comfyui_managed_root", str(tmp_path))
    unrelated = tmp_path / "output/other.png"
    unrelated.parent.mkdir()
    unrelated.write_bytes(png())
    with pytest.raises(AppError):
        remove_owned_provider_file("output/other.png")
    assert unrelated.exists()


def test_original_upload_url_replay_has_a_durable_expiry_recheck(ctx, media):
    _, _, asset_id, _ = ready(ctx, media)
    with ctx.sessions() as db:
        asset = db.get(MediaAsset, asset_id)
        cleanup = db.scalar(select(ObjectCleanup).where(ObjectCleanup.kind == "temporary"))
        assert asset.original_cleanup_status == "awaiting_expiry"
        assert cleanup.status == "queued" and cleanup.work_expires_at
        cleanup_id = cleanup.id
        raw_key = asset.upload_storage_key
    # Simulate the owner's still-valid upload URL being reused; final cleanup
    # after expiry must remove it again without overwriting the private image.
    media.objects[raw_key] = (png(), "image/png")
    with ctx.sessions.begin() as db:
        cleanup = db.get(ObjectCleanup, cleanup_id)
        cleanup.payload = {
            **cleanup.payload,
            "upload_expires_at": (datetime.now(UTC) - timedelta(seconds=1)).isoformat(),
        }
        cleanup.work_expires_at = None
    assert finish_cleanup(cleanup_id, storage=media, session_factory=ctx.sessions) == "succeeded"
    assert raw_key not in media.objects
