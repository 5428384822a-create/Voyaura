"""R2 actual FastAPI/DB tests. Inputs are software fixtures, never actual travel evidence."""

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select
from test_agent import confirmation, create
from test_agent import ctx as base_fixture
from test_trip_workflow import fork, layout, save

from app.agent.models import SavedArtifact
from app.memory_models import MemoryPlace, StoryVersion, TripStory
from app.models import CityMemory, CityVisit, Trip


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    yield from base_fixture.__wrapped__(tmp_path, monkeypatch)


def trip(ctx, **changes):
    data = {
        "client_request_id": str(uuid.uuid4()),
        "title": "[R2验收输入] 广州之行",
        "destination_city_name": "广州市",
        "destination_city_adcode": "440100",
        "start_date": "2025-01-01",
        "day_count": 7,
        **changes,
    }
    response = ctx.client.post("/api/v1/trips", json=data)
    assert response.status_code == 201, response.text
    return response.json()["trip"]


def draft(trip, **changes):
    return {
        "client_request_id": str(uuid.uuid4()),
        "expected_trip_revision": trip["revision"],
        "title": "[验收输入] 江边的傍晚",
        "body": "软件验收材料，不代表实际旅行。",
        "occurred_on": "2025-01-02",
        "time_precision": "date",
        "mark_city_visited": True,
        **changes,
    }


def preview(ctx, trip, payload):
    response = ctx.client.post(f"/api/v1/trips/{trip['id']}/records/preview", json=payload)
    assert response.status_code == 200, response.text
    return response.json()


def confirm(ctx, trip, payload, proof=None):
    proof = proof or preview(ctx, trip, payload)
    return ctx.client.post(
        f"/api/v1/trips/{trip['id']}/records/confirm",
        json={"draft": payload, "confirmation_token": proof["confirmation_token"]},
    )


def record(ctx, trip, **changes):
    response = confirm(ctx, trip, draft(trip, **changes))
    assert response.status_code == 200, response.text
    return response.json()["record"]


def action(trip, record, operation, **changes):
    return {
        "client_request_id": str(uuid.uuid4()),
        "operation": operation,
        "expected_trip_revision": trip["revision"],
        "record_id": record["id"],
        "expected_revision": record["revision"],
        **changes,
    }


def story(ctx, trip, sources, **changes):
    data = {
        "client_request_id": str(uuid.uuid4()),
        "memory_ids": [item["id"] for item in sources],
        "source_revisions": {item["id"]: item["revision"] for item in sources},
        "allow_memory_access": True,
        **changes,
    }
    return ctx.client.post(f"/api/v1/trips/{trip['id']}/story-drafts", json=data)


def test_record_preview_does_not_write_and_first_city_requires_explicit_confirmation(ctx):
    t = trip(ctx)
    payload = draft(t, mark_city_visited=False)
    proof = preview(ctx, t, payload)
    assert proof["city_will_be_added"] is True
    assert proof["time_precision"] == "date"
    with ctx.sessions() as db:
        assert db.scalar(select(func.count()).select_from(CityMemory)) == 0
        assert db.scalar(select(func.count()).select_from(CityVisit)) == 0
    assert confirm(ctx, t, payload, proof).status_code == 422
    # Consent cannot be toggled after preview while reusing its old token.
    payload["mark_city_visited"] = True
    assert confirm(ctx, t, payload, proof).status_code == 409
    value = confirm(ctx, t, payload).json()["record"]
    assert value["occurred_at"] is None
    assert value["local_time"] is None
    assert value["occurred_on"] == "2025-01-02"
    assert value["provenance"] == "user_recorded"
    assert ctx.provider.calls == 0


def test_two_trips_same_city_stay_separate_and_aggregate_one_city(ctx):
    a, b = trip(ctx), trip(ctx, start_date="2025-07-01")
    ar = record(ctx, a)
    br = record(ctx, b, occurred_on="2025-07-02", title="[验收输入] 第二次广州")
    for t, expected in [(a, ar), (b, br)]:
        listing = ctx.client.get(f"/api/v1/trips/{t['id']}/records").json()
        assert [item["id"] for item in listing["items"]] == [expected["id"]]
    assert ctx.client.get(f"/api/v1/trips/{a['id']}/records/{br['id']}").status_code == 404
    with ctx.sessions() as db:
        assert db.scalar(select(func.count()).select_from(CityVisit)) == 1
        assert db.scalar(select(func.count()).select_from(CityMemory)) == 2


@pytest.mark.parametrize(
    "change",
    [
        {"occurred_on": "2099-01-01"},
        {"time_precision": "minute", "local_time": None},
        {"time_precision": "date", "local_time": "12:00"},
        {"title": "   "},
    ],
)
def test_record_rejects_future_or_ambiguous_precision(ctx, change):
    t = trip(ctx)
    assert (
        ctx.client.post(
            f"/api/v1/trips/{t['id']}/records/preview", json=draft(t, **change)
        ).status_code
        == 422
    )


def test_minute_precision_and_idempotent_retry_with_changed_payload_rejected(ctx):
    t = trip(ctx)
    payload = draft(t, time_precision="minute", local_time="18:23")
    proof = preview(ctx, t, payload)
    first, replay = confirm(ctx, t, payload, proof), confirm(ctx, t, payload, proof)
    assert first.status_code == replay.status_code == 200
    item = first.json()["record"]
    assert item["local_time"] == "18:23" and item["occurred_at"].startswith("2025-01-02T10:23")
    assert replay.json()["record_id"] == item["id"]
    payload["body"] = "changed"
    assert confirm(ctx, t, payload, proof).status_code == 409
    with ctx.sessions() as db:
        assert db.scalar(select(func.count()).select_from(CityMemory)) == 1


def test_plan_projection_replacement_cannot_destroy_record_place(ctx):
    original = save(ctx, create(ctx))
    t = ctx.client.get(f"/api/v1/trips/{original['saved_trip_id']}").json()
    stop = t["days"][0]["stops"][0]
    r = record(ctx, t, stop_id=stop["id"])
    child = fork(ctx, original)
    places = layout(child)
    places = [
        value
        for value in places
        if value["candidate_id"] != child["result"]["days"][0]["stops"][0]["candidate_id"]
    ]
    changed = ctx.client.patch(
        f"/api/v1/agent/runs/{child['id']}/draft",
        json={"expected_revision": 1, "activities": places},
    ).json()
    save(ctx, changed)
    restored = ctx.client.get(f"/api/v1/trips/{t['id']}/records/{r['id']}").json()
    assert restored["place_id"] == r["place_id"]
    assert restored["place"]["name"] == stop["name"]
    assert restored["trip_revision"] == 1
    with ctx.sessions() as db:
        assert db.scalar(select(func.count()).select_from(MemoryPlace)) == 1


def test_record_concurrent_edit_and_old_trip_preview_conflict(ctx):
    t = trip(ctx)
    r = record(ctx, t)
    payload = action(t, r, "update", title="更新标题", body="新正文", occurred_on="2025-01-03")
    proof = preview(ctx, t, payload)
    assert confirm(ctx, t, payload, proof).status_code == 200
    other = {**payload, "client_request_id": str(uuid.uuid4())}
    assert (
        ctx.client.post(
            f"/api/v1/trips/{t['id']}/records/confirm",
            json={"draft": other, "confirmation_token": proof["confirmation_token"]},
        ).status_code
        == 409
    )
    stale = ctx.client.post(f"/api/v1/trips/{t['id']}/records/preview", json=other)
    assert stale.status_code == 409
    with ctx.sessions.begin() as db:
        db.get(Trip, uuid.UUID(t["id"])).revision = 2
    assert (
        ctx.client.post(f"/api/v1/trips/{t['id']}/records/preview", json=draft(t)).status_code
        == 409
    )


def test_legacy_memory_link_is_explicit_and_does_not_guess_by_date(ctx):
    t = trip(ctx)
    record(ctx, t)  # explicit city confirmation
    with ctx.sessions.begin() as db:
        old = CityMemory(
            user_id=ctx.owner_id,
            city_id=ctx.city_id,
            title="[旧记录]",
            body="旧城市记忆",
            occurred_at=datetime(2025, 1, 3, tzinfo=UTC),
        )
        db.add(old)
        db.flush()
        old_id = str(old.id)
    listing = ctx.client.get(f"/api/v1/trips/{t['id']}/records?unlinked=true").json()
    assert [r["id"] for r in listing["items"]] == [old_id]
    r = listing["items"][0]
    payload = action(t, r, "link")
    proof = preview(ctx, t, payload)
    with ctx.sessions() as db:
        assert db.get(CityMemory, uuid.UUID(old_id)).trip_id is None
    response = confirm(ctx, t, payload, proof)
    assert response.status_code == 200
    assert response.json()["record"]["time_precision"] == "legacy_datetime"
    assert ctx.client.get(f"/api/v1/trips/{t['id']}/records?unlinked=true").json()["total"] == 0


def test_story_reads_exact_selected_records_across_more_than_four_days(ctx):
    t = trip(ctx)
    a = record(ctx, t, title="选A", body="A_ONLY", occurred_on="2025-01-01")
    b = record(ctx, t, title="选B", body="B_ONLY", occurred_on="2025-01-09")
    c = record(ctx, t, title="不选C", body="C_MUST_NOT_BE_READ")
    response = story(ctx, t, [a, b])
    assert response.status_code == 201, response.text
    run = response.json()
    assert run["status"] == "awaiting_confirmation"
    assert {source["id"] for source in run["result"]["source_memories"]} == {a["id"], b["id"]}
    assert "2025-01-09" in run["result"]["story_body"]
    assert c["id"] not in str(run["events"]) and "C_MUST_NOT_BE_READ" not in str(run)
    assert len(run["result"]["story_sections"]) == 2
    assert ctx.provider.calls == 0


def test_story_rejects_no_consent_cross_trip_cross_owner_and_stale_selection(ctx):
    t, other = trip(ctx), trip(ctx)
    a, b = record(ctx, t), record(ctx, other)
    assert story(ctx, t, [a], allow_memory_access=False).status_code == 403
    assert story(ctx, t, []).status_code == 422
    assert story(ctx, t, [b]).status_code == 404
    with ctx.sessions.begin() as db:
        hidden = CityMemory(
            user_id=ctx.other_id,
            city_id=ctx.city_id,
            trip_id=None,
            title="private",
            body="HIDDEN",
            occurred_at=datetime.now(UTC),
        )
        db.add(hidden)
        db.flush()
        hidden_id = str(hidden.id)
    assert story(ctx, t, [{"id": hidden_id, "revision": 1}]).status_code == 404
    stale = {**a, "revision": 99}
    response = story(ctx, t, [stale])
    assert response.status_code == 409, response.text
    with ctx.sessions() as db:
        assert db.scalar(select(func.count()).select_from(TripStory)) == 0


def test_story_never_truncates_over_limit_sources(ctx):
    t = trip(ctx)
    sources = [record(ctx, t, title=f"长材料{i}", body="旅" * 8000) for i in range(3)]
    response = story(ctx, t, sources)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "STORY_CONTENT_TOO_LARGE"
    with ctx.sessions() as db:
        assert db.scalar(select(func.count()).select_from(SavedArtifact)) == 0


def test_source_change_withdraws_unsaved_story_and_saved_copy_survives_delete(ctx):
    t = trip(ctx)
    r = record(ctx, t)
    saved = save(ctx, story(ctx, t, [r]).json())
    pending = story(ctx, t, [r]).json()
    proof = confirmation(ctx, pending)
    payload = action(t, r, "delete")
    assert confirm(ctx, t, payload).status_code == 200
    stale = ctx.client.post(f"/api/v1/agent/runs/{pending['id']}/confirm", json=proof)
    assert stale.status_code == 409
    withdrawn = ctx.client.get(f"/api/v1/agent/runs/{pending['id']}").json()
    assert withdrawn["result"]["story_body"] == "" and withdrawn["status"] == "needs_input"
    snapshot = ctx.client.get(f"/api/v1/agent/runs/{saved['id']}").json()
    assert snapshot["result"]["story_body"] == saved["result"]["story_body"]
    versions = ctx.client.get(
        f"/api/v1/trips/{t['id']}/stories/{saved['saved_story_id']}/versions"
    ).json()
    assert versions["items"][0]["sources"][0]["status"] == "deleted"
    assert ctx.client.get(f"/api/v1/trips/{t['id']}/records/{r['id']}").status_code == 404


def test_story_revision_is_same_story_immutable_history_and_conflicting_branch_rejected(ctx):
    t = trip(ctx)
    r = record(ctx, t)
    original = save(ctx, story(ctx, t, [r]).json())
    a, b = fork(ctx, original), fork(ctx, original)
    edited = ctx.client.patch(
        f"/api/v1/agent/runs/{a['id']}/draft",
        json={"expected_revision": a["revision"], "story_body": "[验收输入] 用户修改后的正文"},
    ).json()
    assert edited["result"]["story_sections"] == []
    saved = save(ctx, edited)
    assert saved["saved_story_id"] == original["saved_story_id"]
    assert saved["saved_story_revision"] == 2
    proof = confirmation(ctx, b)
    conflict = ctx.client.post(f"/api/v1/agent/runs/{b['id']}/confirm", json=proof)
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "STORY_REVISION_CONFLICT"
    assert (
        ctx.client.get(f"/api/v1/agent/runs/{original['id']}").json()["result"]
        == original["result"]
    )
    with ctx.sessions() as db:
        assert db.scalar(select(func.count()).select_from(StoryVersion)) == 2
        assert db.scalar(select(func.count()).select_from(TripStory)) == 1
        assert db.scalar(select(func.count()).select_from(SavedArtifact)) == 2


def test_lists_paginate_and_unauthenticated_never_reads_private_records(ctx):
    t = trip(ctx)
    record(ctx, t)
    response = ctx.client.get(f"/api/v1/trips/{t['id']}/records?limit=1&offset=1")
    assert response.json()["total"] == 1 and response.json()["items"] == []
    assert ctx.client.get(f"/api/v1/trips/{t['id']}/records?limit=101").status_code == 422
    headers = dict(ctx.client.headers)
    ctx.client.headers.pop("Authorization")
    try:
        assert ctx.client.get(f"/api/v1/trips/{t['id']}/records").status_code == 401
    finally:
        ctx.client.headers.update(headers)


def test_record_concurrent_replay_is_one_record(ctx):
    from concurrent.futures import ThreadPoolExecutor

    t = trip(ctx)
    payload = draft(t)
    proof = preview(ctx, t, payload)
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: confirm(ctx, t, payload, proof), range(2)))
    assert [result.status_code for result in results] == [200, 200], [r.text for r in results]
    assert len({result.json()["record_id"] for result in results}) == 1
    with ctx.sessions() as db:
        assert db.scalar(select(func.count()).select_from(CityMemory)) == 1


def test_legacy_story_does_not_read_any_unselected_existing_record(ctx):
    t = trip(ctx)
    r = record(ctx, t, body="PRIVATE_NOT_SELECTED_BY_LEGACY_ENTRY")
    run = create(
        ctx,
        kind="story",
        candidates=[],
        allow_memory_access=True,
        start_date="2025-01-02",
        days=1,
        memory_ids=[],
    )
    assert run["status"] == "needs_input"
    assert run["result"]["story_body"] == ""
    assert r["body"] not in str(run)
    assert any(
        event["tool"] == "memory.read_authorized" and event["status"] == "skipped"
        for event in run["events"]
    )


@pytest.mark.parametrize("day,local_time", [("2025-03-09", "02:30"), ("2025-11-02", "01:30")])
def test_daylight_saving_ambiguous_times_are_not_fabricated(ctx, day, local_time):
    t = trip(ctx, timezone="America/New_York")
    response = ctx.client.post(
        f"/api/v1/trips/{t['id']}/records/preview",
        json=draft(t, occurred_on=day, time_precision="minute", local_time=local_time),
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "RECORD_AMBIGUOUS_LOCAL_TIME"
    assert preview(ctx, t, draft(t, occurred_on=day))["time_precision"] == "date"
