"""Bounded real-map R1 acceptance in this release's independent local profile."""

import argparse
import copy
import json
import sys
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from local_setup import LOCAL, read_profile


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not args.execute:
        parser.error("Use --execute only when this real-map acceptance is intended.")
    profile = read_profile()
    database = profile["VOYAURA_DATABASE_URL"]
    if not database.startswith("sqlite:///") or not Path(
        database.removeprefix("sqlite:///")
    ).resolve().is_relative_to(LOCAL.resolve()):
        parser.error(
            "Live acceptance requires this release's independent local SQLite profile."
        )
    base = "http://127.0.0.1:" + profile["VOYAURA_LOCAL_API_PORT"] + "/api/v1"
    token = profile["VOYAURA_AUTH_TOKEN"]
    report = {
        "checked_at": datetime.now(UTC).isoformat(),
        "state": "running",
        "checks": [],
        "kind": "Real AMap + authored acceptance plan, not personal travel",
        "personal_travel_history": False,
        "model_called": False,
        "image_called": False,
        "online_website_modified": False,
    }

    def api(path: str, body=None, *, method=None, expected=200):
        request = Request(
            base + path,
            method=method or ("POST" if body is not None else "GET"),
            data=json.dumps(body, ensure_ascii=False).encode()
            if body is not None
            else None,
            headers={
                "Authorization": "Bearer " + token,
                "Content-Type": "application/json",
            },
        )
        try:
            with urlopen(request, timeout=150) as response:
                value, status = json.load(response), response.status
        except HTTPError as error:
            value, status = json.loads(error.read()), error.code
        if status != expected:
            raise RuntimeError(
                f"{path}: HTTP {status}; "
                + value.get("error", {}).get("code", "unexpected_response")
            )
        return value

    def placements(run):
        return [
            {
                "candidate_id": stop["candidate_id"],
                "day": day["day"],
                "stay_minutes": stop["stay_minutes"],
            }
            for day in run["result"]["days"]
            for stop in day["stops"]
        ]

    def confirm(run):
        proof = api(
            f"/agent/runs/{run['id']}/confirmation",
            {"expected_revision": run["revision"]},
        )
        body = {
            "expected_revision": proof["revision"],
            "confirmation_token": proof["confirmation_token"],
            "content_digest": proof["content_digest"],
            "acknowledge_unverified": True,
        }
        saved = api(f"/agent/runs/{run['id']}/confirm", body)
        replay = api(f"/agent/runs/{run['id']}/confirm", body)
        assert (
            saved["saved_trip_id"] == replay["saved_trip_id"]
            and saved["saved_artifact_id"] == replay["saved_artifact_id"]
        )
        return saved

    try:
        report["build"] = api("/version")
        if not api("/agent/capabilities")["amap_configured"]:
            raise RuntimeError("AMap is not configured; no live success claimed.")
        before = api("/map/overview")["stats"]
        selected = []
        for name in ("越秀公园", "中山纪念堂"):
            search = api(
                "/agent/attractions/search",
                {"keywords": name, "city_adcode": "440100", "page": 1, "page_size": 6},
            )
            item = next(
                (item for item in search["items"] if item["name"] == name), None
            )
            if item is None:
                raise RuntimeError("Exact real venue missing: " + name)
            selected.append({"id": item["id"], "name": item["name"]})
        report["checks"].append("real_named_poi_search")
        run = api(
            "/agent/runs",
            {
                "client_request_id": str(uuid.uuid4()),
                "kind": "plan",
                "goal": "[R1真实地图验收] 广州两日城市活动测试计划，不代表已经到访。",
                "city_adcode": "440100",
                "city_name": "广州市",
                "start_date": (date.today() + timedelta(days=7)).isoformat(),
                "days": 2,
                "daily_start": "09:00",
                "daily_end": "20:00",
                "budget_yuan": None,
                "transport": "walking",
                "pace": "relaxed",
                "interests": [],
                "must_visit": [item["name"] for item in selected],
                "selected_pois": selected,
                "candidates": [],
                "allow_external": True,
                "allow_model": False,
            },
            expected=201,
        )
        assert run["result"]["verification_status"] == "conditional"
        assert any(day["legs"] for day in run["result"]["days"])
        assert all(
            stop["source"] == "amap"
            for day in run["result"]["days"]
            for stop in day["stops"]
        )
        assert all(
            leg["source"] == "amap"
            for day in run["result"]["days"]
            for leg in day["legs"]
        )
        report["checks"].append("real_pois_and_route_evidence")
        old = api(
            f"/agent/runs/{run['id']}/confirmation",
            {"expected_revision": run["revision"]},
        )
        original_layout = placements(run)
        layout = copy.deepcopy(original_layout)
        source_day = max(run["result"]["days"], key=lambda day: len(day["stops"]))
        target_day = 2 if source_day["day"] == 1 else 1
        moved = next(item for item in layout if item["day"] == source_day["day"])
        moved.update(day=target_day, stay_minutes=min(180, moved["stay_minutes"] + 15))
        edited = api(
            f"/agent/runs/{run['id']}/draft",
            {
                "expected_revision": run["revision"],
                "activities": layout,
                "title": "[R1真实地图验收] 广州两日城市活动计划",
            },
            method="PATCH",
        )
        api(
            f"/agent/runs/{run['id']}/confirm",
            {
                "expected_revision": old["revision"],
                "confirmation_token": old["confirmation_token"],
                "content_digest": old["content_digest"],
                "acknowledge_unverified": True,
            },
            expected=409,
        )
        report["checks"].append("cross_day_stay_edit_and_stale_confirmation_409")
        api(
            f"/agent/runs/{run['id']}/routes/refresh",
            {"expected_revision": edited["revision"], "allow_external": False},
            expected=403,
        )
        refreshed = api(
            f"/agent/runs/{run['id']}/routes/refresh",
            {"expected_revision": edited["revision"], "allow_external": True},
        )
        assert all(
            leg["source"] == "amap" and leg["queried_at"]
            for day in refreshed["result"]["days"]
            for leg in day["legs"]
        )
        report["checks"].append("explicit_route_refresh_and_real_feedback")
        if refreshed["result"]["verification_status"] == "conflict":
            api(
                f"/agent/runs/{run['id']}/confirmation",
                {"expected_revision": refreshed["revision"]},
                expected=409,
            )
            report["conflict_before_recovery"] = {
                "checks": refreshed["result"]["validation"]["checks"],
                "days": refreshed["result"]["days"],
            }
            # Explicit acceptance recovery: restore the original day assignment and shorten one stay.
            # Keep the actual failure in the report rather than weakening validation.
            original_layout[0]["stay_minutes"] = max(
                15, original_layout[0]["stay_minutes"] - 15
            )
            refreshed = api(
                f"/agent/runs/{run['id']}/draft",
                {
                    "expected_revision": refreshed["revision"],
                    "activities": original_layout,
                },
                method="PATCH",
            )
            report["checks"].append(
                "conflict_blocked_save_and_explicit_layout_recovery"
            )
        saved = confirm(refreshed)
        trip_id = saved["saved_trip_id"]
        assert trip_id and saved["saved_trip_revision"] == 1
        detail = api(f"/trips/{trip_id}")
        assert detail["revision"] == 1 and detail["source_run_id"] == saved["id"]
        original_result = copy.deepcopy(saved["result"])
        report["checks"].append("atomic_formal_trip_save_and_idempotence")
        revision_body = {
            "client_request_id": str(uuid.uuid4()),
            "expected_revision": saved["revision"],
        }
        child = api(f"/agent/runs/{saved['id']}/revision", revision_body, expected=201)
        assert (
            api(f"/agent/runs/{saved['id']}/revision", revision_body, expected=201)[
                "id"
            ]
            == child["id"]
        )
        assert api(f"/trips/{trip_id}")["revision"] == 1
        new_layout = placements(child)
        new_layout[0]["stay_minutes"] = max(15, new_layout[0]["stay_minutes"] - 15)
        child = api(
            f"/agent/runs/{child['id']}/draft",
            {"expected_revision": child["revision"], "activities": new_layout},
            method="PATCH",
        )
        latest = confirm(child)
        assert latest["saved_trip_id"] == trip_id and latest["saved_trip_revision"] == 2
        assert api(f"/agent/runs/{saved['id']}")["result"] == original_result
        versions = api(f"/trips/{trip_id}/versions")
        assert [item["revision"] for item in versions["items"]] == [2, 1]
        assert api(f"/agent/runs/{latest['id']}")["status"] == "confirmed"
        assert api("/map/overview")["stats"] == before
        report["checks"].extend(
            [
                "revision_draft_does_not_change_saved_trip",
                "same_trip_revision_two_and_immutable_history",
                "get_restore_no_extra_calls",
                "plan_did_not_create_city_visit",
            ]
        )
        report.update(
            state="passed",
            run_id=latest["id"],
            first_run_id=saved["id"],
            trip_id=trip_id,
            trip_revision=2,
            verification_status=latest["result"]["verification_status"],
            days=latest["result"]["days"],
            candidate_evidence=latest["result"]["candidates"],
            unknowns=latest["result"]["unknowns"],
            first_execution_events=refreshed["events"],
            revision_events=latest["events"],
        )
    except (OSError, ValueError, KeyError, RuntimeError, AssertionError) as error:
        report.update(state="failed", reason=str(error) or type(error).__name__)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "state": report["state"],
                "checks": report["checks"],
                "reason": report.get("reason"),
                "report": str(args.output),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    if report["state"] != "passed":
        sys.exit(1)


if __name__ == "__main__":
    main()
