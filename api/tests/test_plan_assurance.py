"""R4 real API/DB; map sources below are explicit stubs, not online evidence."""
import copy
from datetime import UTC, datetime, timedelta

import pytest
from test_agent import confirmation, create
from test_agent import ctx as base_fixture

from app.agent.assurance import VenueRule, day_assurance


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    yield from base_fixture.__wrapped__(tmp_path, monkeypatch)


def edit(ctx, run, **fields):
    response = ctx.client.patch(f"/api/v1/agent/runs/{run['id']}/draft", json={"expected_revision": run["revision"], **fields})
    assert response.status_code == 200, response.text
    return response.json()


def rule(run, **fields):
    return {"candidate_id": run["result"]["days"][0]["stops"][0]["candidate_id"], "valid_on": run["request"]["start_date"],
            "checked_at": datetime.now(UTC).isoformat(), "closed": False, "intervals": [{"start": "09:00", "end": "18:00"}],
            "reservation": "unknown", "ticket_price_yuan": 0, "source_url": "https://example.org/explicit-software-fixture", **fields}


def test_cost_categories_unknown_zero_and_party_math(ctx):
    run = create(ctx, budget_yuan=1000)
    run = edit(ctx, run, party_size=3, expenses=[
        {"category": "accommodation", "label": "两晚房费", "unit_amount_yuan": 200, "quantity": 2, "per_person": False},
        {"category": "meals", "label": "每人两天餐食", "unit_amount_yuan": 50, "quantity": 2, "per_person": True},
    ], not_applicable_categories=["local_transport", "round_trip"])
    costs = run["result"]["validation"]["costs"]
    # Four explicitly authored ticket prices of 10, three people =120; plus400+300.
    assert costs["known_total_yuan"] == 820
    assert costs["budget_status"] == "within_declared"
    assert costs["remaining_yuan"] == 180
    assert costs["unknown_item_count"] == 0
    assert all(item["source"] == "user_provided" for item in costs["items"])
    run = edit(ctx, run, expenses=[{"category": "meals", "label": "金额待定", "unit_amount_yuan": None}], not_applicable_categories=[])
    costs = run["result"]["validation"]["costs"]
    assert costs["budget_status"] == "incomplete" and costs["remaining_yuan"] is None
    assert costs["unknown_item_count"] >= 4
    assert run["result"]["verification_status"] == "conditional"


def test_decimal_money_and_zero_budget_conflict(ctx):
    run = create(ctx)
    run = edit(ctx, run, budget_yuan=40.30, expenses=[{"category": "other", "label": "精确小额", "unit_amount_yuan": 0.10, "quantity": 3}])
    assert run["result"]["validation"]["costs"]["known_total_yuan"] == 40.30
    run = edit(ctx, run, budget_yuan=0)
    assert run["result"]["verification_status"] == "conflict"
    proof = ctx.client.post(f"/api/v1/agent/runs/{run['id']}/confirmation", json={"expected_revision": run["revision"]})
    assert proof.status_code == 409


def test_closed_or_no_reservation_blocks_confirmation_and_edit_recovers(ctx):
    run = create(ctx)
    proof = confirmation(ctx, run)
    closed = rule(run, closed=True, intervals=[])
    changed = edit(ctx, run, venue_rules=[closed])
    assert changed["result"]["verification_status"] == "conflict"
    old = ctx.client.post(f"/api/v1/agent/runs/{run['id']}/confirm", json={**proof, "acknowledge_unverified": True})
    assert old.status_code in (409, 422)
    changed = edit(ctx, changed, venue_rules=[rule(run, reservation="unavailable")])
    assert changed["result"]["verification_status"] == "conflict"
    recovered = edit(ctx, changed, venue_rules=[rule(run, reservation="user_confirmed")])
    assert recovered["result"]["verification_status"] == "conditional"
    assert ctx.provider.calls == 0
    first = recovered["result"]["days"][0]["stops"][0]["assurance"]
    assert first["reservation_status"] == "user_confirmed" and first["source"] == "user_provided"


def test_date_change_does_not_reuse_other_date_closure(ctx):
    run = create(ctx)
    run = edit(ctx, run, venue_rules=[rule(run, closed=True, intervals=[])])
    assert run["result"]["verification_status"] == "conflict"
    new_date = (datetime.fromisoformat(run["request"]["start_date"]) + timedelta(days=5)).date().isoformat()
    run = edit(ctx, run, start_date=new_date)
    assert run["result"]["days"][0]["date"] == new_date
    assert run["result"]["verification_status"] == "conditional"
    assert run["request"]["venue_rules"][0]["valid_on"] != new_date


def test_stale_evidence_is_unknown_not_confirmed_free(ctx):
    run = create(ctx)
    run = edit(ctx, run, venue_rules=[rule(run, ticket_price_yuan=0, checked_at=(datetime.now(UTC)-timedelta(days=8)).isoformat())])
    stop = run["result"]["days"][0]["stops"][0]
    assert stop["assurance"]["opening_status"] == "stale"
    ticket = next(item for item in run["result"]["validation"]["costs"]["items"] if item.get("candidate_id") == stop["candidate_id"])
    assert ticket["amount_yuan"] is None


@pytest.mark.parametrize("fields", [
    {"party_size": 0}, {"party_size": 21}, {"expenses": [{"category": "meals", "label": "x", "unit_amount_yuan": -1}]},
    {"not_applicable_categories": ["tickets"]}, {"not_applicable_categories": ["meals"], "expenses": [{"category": "meals", "label": "x"}]},
    {"expenses": None},
])
def test_invalid_cost_inputs_rejected_without_changing_revision(ctx, fields):
    run = create(ctx)
    response = ctx.client.patch(f"/api/v1/agent/runs/{run['id']}/draft", json={"expected_revision": run["revision"], **fields})
    assert response.status_code == 422
    assert ctx.client.get(f"/api/v1/agent/runs/{run['id']}").json()["revision"] == run["revision"]


def test_source_url_credentials_and_future_check_rejected(ctx):
    run = create(ctx)
    for changes in ({"source_url": "file:///private"}, {"source_url": "https://token@site.invalid"},
                    {"checked_at": (datetime.now(UTC)+timedelta(days=1)).isoformat()}, {"candidate_id": "unknown"}):
        value = rule(run, **changes)
        response = ctx.client.patch(f"/api/v1/agent/runs/{run['id']}/draft", json={"expected_revision": run["revision"], "venue_rules": [value]})
        assert response.status_code == 422, response.text


def test_map_today_window_is_not_applied_to_future_date():
    candidate = {"id": "amap:explicit", "source": "amap", "opening_date": "2026-11-30", "opening_start": "09:00", "opening_end": "17:00"}
    assert day_assurance({}, candidate, "2026-12-01")["opening_status"] == "unknown"
    assert day_assurance({}, candidate, "2026-11-30")["windows"] == [(540,1020)]


def test_overnight_opening_tail_requires_previous_date_evidence():
    value = VenueRule(candidate_id="x", valid_on="2026-11-30", intervals=[{"start":"22:00","end":"02:00"}], checked_at=datetime.now(UTC))
    request = {"venue_rules": [value.model_dump(mode="json")]}
    candidate = {"id": "x", "source": "amap"}
    assert day_assurance(request, candidate, "2026-11-30")["windows"] == [(1320,1560)]
    assert day_assurance(request, candidate, "2026-12-01")["windows"] == [(0,120)]


def test_saved_trip_and_immutable_version_keep_cost_and_evidence(ctx):
    from test_trip_workflow import fork, save
    run = create(ctx)
    run = edit(ctx, run, party_size=2, expenses=[{"category":"meals","label":"用户餐费估计","unit_amount_yuan":20,"per_person":True}])
    before = copy.deepcopy(run["result"])
    saved = save(ctx, run)
    trip = ctx.client.get(f"/api/v1/trips/{saved['saved_trip_id']}").json()
    assert trip["requirements_snapshot"]["party_size"] == 2
    child = fork(ctx, saved)
    edit(ctx, child, party_size=3)
    assert ctx.client.get(f"/api/v1/agent/runs/{run['id']}").json()["result"] == before


def test_evidence_expiring_after_preview_cannot_be_confirmed(ctx, monkeypatch):
    from app.agent import assurance
    run = create(ctx)
    run = edit(ctx, run, venue_rules=[rule(run, ticket_price_yuan=0)])
    proof = confirmation(ctx, run)
    class Later(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) + timedelta(days=8)
    monkeypatch.setattr(assurance, "datetime", Later)
    response = ctx.client.post(f"/api/v1/agent/runs/{run['id']}/confirm", json=proof)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "PLAN_EVIDENCE_STALE"


def test_formal_projection_uses_date_evidence_not_candidate_today_window(ctx):
    from test_trip_workflow import save
    run=create(ctx)
    candidate_id=run["result"]["days"][0]["stops"][0]["candidate_id"]
    run=edit(ctx,run,venue_rules=[rule(run,intervals=[{"start":"14:00","end":"19:00"}],ticket_price_yuan=0)])
    saved=save(ctx,run)
    trip=ctx.client.get(f"/api/v1/trips/{saved['saved_trip_id']}").json()
    stop=next(s for d in trip["days"] for s in d["stops"] if s["name"]==run["result"]["days"][0]["stops"][0]["name"])
    assert stop["opening_hours"]=="14:00—19:00"
    assert float(stop["ticket_price_yuan"])==0
    evidence=next(e for e in trip["evidence"] if e["evidence_type"]=="opening_hours" and e["external_id"]==candidate_id)
    assert evidence["provider"]=="user_provided" and evidence["confidence_status"]=="unverified"
    assert evidence["value_snapshot"]["date"]==run["request"]["start_date"]
