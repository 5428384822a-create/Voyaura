"""Real local HTTP/DB tests. Map stub is explicitly injected and not live-provider evidence."""

import uuid

import pytest
from sqlalchemy import func, select
from test_agent import confirmation, create, plan_payload
from test_agent import ctx as agent_fixture

from app.agent.models import SavedArtifact, TripVersion
from app.models import CityVisit, Trip


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    yield from agent_fixture.__wrapped__(tmp_path, monkeypatch)


def save(ctx, run):
    response = ctx.client.post(
        f"/api/v1/agent/runs/{run['id']}/confirm", json=confirmation(ctx, run)
    )
    assert response.status_code == 200, response.text
    return response.json()


def layout(run):
    return [
        {
            "candidate_id": stop["candidate_id"],
            "day": day["day"],
            "stay_minutes": stop["stay_minutes"],
        }
        for day in run["result"]["days"]
        for stop in day["stops"]
    ]


def fork(ctx, run, request_id=None):
    response = ctx.client.post(
        f"/api/v1/agent/runs/{run['id']}/revision",
        json={
            "client_request_id": request_id or str(uuid.uuid4()),
            "expected_revision": run["revision"],
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_formal_trip_projection_save_replay_and_read(ctx):
    run = create(ctx)
    proof = confirmation(ctx, run)
    url = f"/api/v1/agent/runs/{run['id']}/confirm"
    first, second = [ctx.client.post(url, json=proof).json() for _ in range(2)]
    assert first["saved_trip_id"] == second["saved_trip_id"]
    assert first["saved_trip_revision"] == 1
    listing = ctx.client.get("/api/v1/trips").json()
    assert listing["total"] == 1
    detail = ctx.client.get(f"/api/v1/trips/{first['saved_trip_id']}").json()
    assert detail["source_run_id"] == run["id"]
    assert detail["verification_status"] == "conditional"
    assert sum(len(day["stops"]) for day in detail["days"]) == 4
    assert len(detail["evidence"]) == 4
    assert all(
        stop["ticket_price_yuan"] == "10.00" for day in detail["days"] for stop in day["stops"]
    )
    with ctx.sessions() as db:
        assert db.scalar(select(func.count()).select_from(Trip)) == 1
        assert db.scalar(select(func.count()).select_from(TripVersion)) == 1
        assert db.scalar(select(func.count()).select_from(CityVisit)) == 0
    assert ctx.provider.calls == 0


def test_layout_moves_stay_and_invalidates_confirmation_without_external_calls(ctx):
    run = create(ctx)
    proof = confirmation(ctx, run)
    activities = layout(run)
    activities[0].update(day=2, stay_minutes=75)
    response = ctx.client.patch(
        f"/api/v1/agent/runs/{run['id']}/draft",
        json={"expected_revision": 1, "activities": activities},
    )
    assert response.status_code == 200, response.text
    updated = response.json()
    placements = {row["candidate_id"]: row for row in layout(updated)}
    assert placements[activities[0]["candidate_id"]] == activities[0]
    assert all(placements[row["candidate_id"]] == row for row in activities[1:])
    assert ctx.client.post(f"/api/v1/agent/runs/{run['id']}/confirm", json=proof).status_code == 409
    assert updated["result"]["verification_status"] == "conditional"
    assert ctx.provider.calls == 0


@pytest.mark.parametrize("invalid", ["duplicate", "unknown", "day", "duration"])
def test_invalid_layout_preserves_draft(ctx, invalid):
    run = create(ctx)
    activities = layout(run)
    if invalid == "duplicate":
        activities[1] = dict(activities[0])
    elif invalid == "unknown":
        activities[0]["candidate_id"] = "not-a-candidate"
    elif invalid == "day":
        activities[0]["day"] = 3
    else:
        activities[0]["stay_minutes"] = 0
    assert (
        ctx.client.patch(
            f"/api/v1/agent/runs/{run['id']}/draft",
            json={"expected_revision": 1, "activities": activities},
        ).status_code
        == 422
    )
    assert ctx.client.get(f"/api/v1/agent/runs/{run['id']}").json()["revision"] == 1


def test_revision_keeps_saved_snapshot_and_updates_same_trip(ctx):
    original = save(ctx, create(ctx))
    request_id = str(uuid.uuid4())
    draft = fork(ctx, original, request_id)
    assert fork(ctx, original, request_id)["id"] == draft["id"]
    assert draft["base_trip_id"] == original["saved_trip_id"]
    assert draft["request"]["allow_external"] is False
    assert ctx.client.get(f"/api/v1/trips/{original['saved_trip_id']}").json()["revision"] == 1
    activities = layout(draft)
    activities[0]["stay_minutes"] = 75
    changed = ctx.client.patch(
        f"/api/v1/agent/runs/{draft['id']}/draft",
        json={"expected_revision": 1, "activities": activities},
    ).json()
    revised = save(ctx, changed)
    assert revised["saved_trip_id"] == original["saved_trip_id"]
    assert revised["saved_trip_revision"] == 2
    old = ctx.client.get(f"/api/v1/agent/runs/{original['id']}").json()
    assert old["result"] == original["result"]
    versions = ctx.client.get(f"/api/v1/trips/{original['saved_trip_id']}/versions").json()
    assert [v["revision"] for v in versions["items"]] == [2, 1]
    assert ctx.client.get("/api/v1/trips").json()["total"] == 1
    assert ctx.provider.calls == 0


def test_concurrent_drafts_cannot_replace_newer_saved_trip(ctx):
    original = save(ctx, create(ctx))
    a, b = fork(ctx, original), fork(ctx, original)
    proof_b = confirmation(ctx, b)
    save(ctx, a)
    failed = ctx.client.post(f"/api/v1/agent/runs/{b['id']}/confirm", json=proof_b)
    assert failed.status_code == 409
    assert failed.json()["error"]["code"] == "TRIP_REVISION_CONFLICT"
    assert (
        ctx.client.get(f"/api/v1/agent/runs/{b['id']}").json()["status"] == "awaiting_confirmation"
    )
    with ctx.sessions() as db:
        assert db.scalar(select(func.count()).select_from(SavedArtifact)) == 2
        assert db.scalar(select(func.count()).select_from(TripVersion)) == 2
    assert (
        ctx.client.post(
            f"/api/v1/agent/runs/{original['id']}/revision",
            json={"client_request_id": str(uuid.uuid4()), "expected_revision": 1},
        ).status_code
        == 409
    )


def test_layout_overflow_blocks_save(ctx):
    run = create(ctx)
    activities = layout(run)
    for row in activities:
        row.update(day=1, stay_minutes=480)
    edited = ctx.client.patch(
        f"/api/v1/agent/runs/{run['id']}/draft",
        json={"expected_revision": 1, "activities": activities},
    ).json()
    assert edited["result"]["verification_status"] == "conflict"
    assert (
        ctx.client.post(
            f"/api/v1/agent/runs/{run['id']}/confirmation", json={"expected_revision": 2}
        ).status_code
        == 409
    )
    assert len(edited["result"]["days"][0]["stops"]) == 4


def test_route_refresh_requires_fresh_consent_and_records_real_status(ctx):
    run = create(ctx)
    url = f"/api/v1/agent/runs/{run['id']}/routes/refresh"
    assert (
        ctx.client.post(url, json={"expected_revision": 1, "allow_external": False}).status_code
        == 403
    )
    assert ctx.provider.calls == 0
    ctx.provider.key = "explicit-stub-not-a-real-key"
    response = ctx.client.post(url, json={"expected_revision": 1, "allow_external": True})
    assert response.status_code == 200, response.text
    changed = response.json()
    assert ctx.provider.calls > 0
    assert all(
        leg["duration_minutes"] == 10 for day in changed["result"]["days"] for leg in day["legs"]
    )
    assert changed["result"]["verification_status"] == "conditional"


def test_requirements_are_only_proposals_with_typed_bounds(ctx):
    current = plan_payload()
    preview = ctx.client.post(
        "/api/v1/agent/requirements/preview",
        json={"message": "广州三天轻松逛公园，预算500元", "current": current},
    )
    assert preview.status_code == 200, preview.text
    result = preview.json()
    assert result["proposed"]["days"] == 3 and result["proposed"]["budget_yuan"] == 500
    assert result["requires_user_application"] is True
    assert result["intent_source"] == "local_rules"
    assert ctx.client.get("/api/v1/agent/runs").json()["items"] == []
    assert (
        ctx.client.post(
            "/api/v1/agent/requirements/preview", json={"message": "广州十天", "current": current}
        ).status_code
        == 422
    )
    assert (
        ctx.client.post(
            "/api/v1/agent/requirements/preview",
            json={"message": "广州三天", "current": current, "allow_model": True},
        ).status_code
        == 422
    )


def test_refresh_reuses_known_routes_and_does_not_repeat_provider_calls(ctx):
    run = create(ctx)
    ctx.provider.key = "explicit-test-stub"
    url = f"/api/v1/agent/runs/{run['id']}/routes/refresh"
    first = ctx.client.post(url, json={"expected_revision": 1, "allow_external": True}).json()
    calls = ctx.provider.calls
    second = ctx.client.post(
        url, json={"expected_revision": first["revision"], "allow_external": True}
    )
    assert second.status_code == 200
    assert calls > 0 and ctx.provider.calls == calls


def test_failed_route_evidence_stays_unknown_and_old_proof_is_rejected(ctx):
    run = create(ctx)
    old = confirmation(ctx, run)
    ctx.provider.key = "explicit-test-stub"
    ctx.provider.invalid_duration = True
    updated = ctx.client.post(
        f"/api/v1/agent/runs/{run['id']}/routes/refresh",
        json={"expected_revision": 1, "allow_external": True},
    ).json()
    assert any(event["status"] == "rejected" for event in updated["events"])
    assert all(
        leg["duration_minutes"] is None for day in updated["result"]["days"] for leg in day["legs"]
    )
    assert ctx.client.post(f"/api/v1/agent/runs/{run['id']}/confirm", json=old).status_code == 409


def test_owner_boundaries_on_trip_and_revisions(ctx, monkeypatch):
    from app.config import settings

    original = save(ctx, create(ctx))
    monkeypatch.setattr(settings, "auth_username", "OtherTraveler")
    assert (
        ctx.client.get(
            f"/api/v1/trips/{original['saved_trip_id']}?username=OtherTraveler"
        ).status_code
        == 404
    )
    assert (
        ctx.client.post(
            f"/api/v1/agent/runs/{original['id']}/revision",
            json={"client_request_id": str(uuid.uuid4()), "expected_revision": 1},
        ).status_code
        == 404
    )
    assert ctx.client.get("/api/v1/trips?username=OtherTraveler").json()["total"] == 0
