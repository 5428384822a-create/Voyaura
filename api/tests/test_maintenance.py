"""Actual API/database admission and pause; no external provider is used."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from test_agent import create, plan_payload
from test_agent import ctx as base_fixture
from test_media_workflow import create_job, ready
from test_media_workflow import media as media_fixture

from app.errors import AppError
from app.maintenance import (
    Admission,
    admitted_write,
    backlog,
    begin_drain,
    finish_pause,
    mode,
    resume,
)
from app.models import ApiWriteLease, CityMemory


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    yield from base_fixture.__wrapped__(tmp_path, monkeypatch)


def test_paused_system_rejects_writes_and_keeps_reads_and_input_retry(ctx):
    run = create(ctx)
    with ctx.sessions() as db:
        begin_drain(db)
        assert not any(finish_pause(db).values())
        assert mode(db) == "paused"
    response = ctx.client.patch(
        f"/api/v1/agent/runs/{run['id']}/draft",
        json={"expected_revision": run["revision"], "title": "must-not-save"},
    )
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "SYSTEM_MAINTENANCE"
    assert ctx.client.get(f"/api/v1/agent/runs/{run['id']}").json()["title"] == run["title"]
    assert ctx.client.get("/health").status_code == 200
    with ctx.sessions() as db:
        resume(db)
    retried = ctx.client.patch(
        f"/api/v1/agent/runs/{run['id']}/draft",
        json={"expected_revision": run["revision"], "title": "after-resume"},
    )
    assert retried.status_code == 200


def test_drain_waits_for_admitted_requests_and_forbids_new_ones(ctx):
    admission = Admission(ctx.sessions)
    admission.acquire()
    try:
        with ctx.sessions() as db:
            begin_drain(db)
            assert finish_pause(db)["api_writes"] == 1
            assert mode(db) == "draining"
        blocked = ctx.client.post("/api/v1/agent/runs", json=plan_payload())
        assert blocked.status_code == 503
    finally:
        admission.close()
    with ctx.sessions() as db:
        assert not any(finish_pause(db).values())
        assert mode(db) == "paused"


def test_expired_admission_cannot_commit_after_pause(ctx):
    with ctx.sessions() as db:
        with admitted_write(db, "POST"):
            token = db.info["api_write_lease"]
            with ctx.sessions.begin() as other:
                other.get(ApiWriteLease, token).expires_at = datetime.now(UTC) - timedelta(
                    seconds=1
                )
            with ctx.sessions() as other:
                begin_drain(other)
                assert not any(finish_pause(other).values())
            db.add(
                CityMemory(
                    user_id=ctx.owner_id,
                    city_id=ctx.city_id,
                    title="must rollback",
                    body="test only",
                    occurred_at=datetime.now(UTC),
                )
            )
            with pytest.raises(AppError, match="输入尚未保存"):
                db.commit()
            db.rollback()
        assert db.query(CityMemory).count() == 0


def test_paused_workers_cannot_claim_but_draining_allows_committed_jobs(ctx):
    from app.job_leases import claim
    from app.models import ObjectCleanup

    target = uuid.uuid4()
    with ctx.sessions.begin() as db:
        db.add(
            ObjectCleanup(
                id=target,
                user_id=ctx.owner_id,
                kind="temporary",
                target_id=uuid.uuid4(),
                payload={"keys": []},
                status="queued",
            )
        )
    with ctx.sessions() as db:
        begin_drain(db)
        assert not any(finish_pause(db).values())
    assert claim(ctx.sessions, ObjectCleanup, target, ObjectCleanup.status == "queued") is None
    with ctx.sessions() as db:
        resume(db)
    assert claim(ctx.sessions, ObjectCleanup, target, ObjectCleanup.status == "queued") is not None


def test_uncertain_image_prevents_quiescent_backup(ctx):
    storage = media_fixture.__wrapped__(ctx)
    _, _, asset, _ = ready(ctx, storage)
    job, _ = create_job(ctx, asset)
    from app.models import ImageGenerationJob

    with ctx.sessions.begin() as db:
        db.get(ImageGenerationJob, job).status = "unknown"
    with ctx.sessions() as db:
        begin_drain(db)
        assert finish_pause(db)["image_unresolved"] == 1
        assert mode(db) == "draining"
        resume(db)
        assert backlog(db)["api_writes"] == 0
