"""Explicit, bounded real-map acceptance in this R0 profile; never a model mock."""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from local_setup import LOCAL, read_profile


class AcceptanceError(RuntimeError):
    pass


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true", help="Allow this isolated profile to query the configured real map service.")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not args.execute:
        parser.error("Use --execute only when real map queries are intended; model/image calls remain off.")
    profile = read_profile()
    database = profile.get("VOYAURA_DATABASE_URL", "")
    if not database.startswith("sqlite:///") or not Path(database.removeprefix("sqlite:///")).resolve().is_relative_to(LOCAL.resolve()):
        raise AcceptanceError("Real acceptance must use this R0 directory's separate SQLite profile.")
    base = "http://127.0.0.1:" + profile["VOYAURA_LOCAL_API_PORT"] + "/api/v1"
    token = profile["VOYAURA_AUTH_TOKEN"]
    report: dict = {
        "checked_at": datetime.now(UTC).isoformat(),
        "state": "running", "kind": "Real map responses + explicitly authored acceptance request",
        "personal_travel_history": False, "model_called": False, "image_called": False,
        "online_website_modified": False, "checks": [],
    }

    def api(path: str, payload: dict | None = None, *, method: str | None = None, expected: int = 200) -> dict:
        data = json.dumps(payload, ensure_ascii=False).encode() if payload is not None else None
        request = Request(base + path, data=data, method=method or ("POST" if data else "GET"),
                          headers={"Content-Type": "application/json", "Authorization": "Bearer " + token})
        try:
            with urlopen(request, timeout=180) as response:
                value = json.load(response)
                status = response.status
        except HTTPError as error:
            status = error.code
            value = json.loads(error.read())
        if status != expected:
            code = value.get("error", {}).get("code", "HTTP_" + str(status))
            raise AcceptanceError(f"{path}: {code}; expected HTTP {expected}, received {status}")
        return value

    try:
        report["build"] = api("/version")
        capability = api("/agent/capabilities")
        if not capability["amap_configured"]:
            raise AcceptanceError("AMap is not configured; no real result is claimed.")
        before = api("/map/overview")["stats"]["lit_cities"]
        selection = []
        for query in ("越秀公园", "中山纪念堂"):
            response = api("/agent/attractions/search", {
                "keywords": query, "city_adcode": "440100", "page": 1, "page_size": 6,
            })
            item = next((item for item in response["items"] if item["name"] == query), None)
            if item is None:
                raise AcceptanceError("The real search did not return an exact venue: " + query)
            selection.append({"id": item["id"], "name": item["name"]})
        report["checks"].append("two_real_named_POIs")
        payload = {
            "client_request_id": str(uuid.uuid4()), "kind": "plan",
            "goal": "[R0真实地图验收需求] 广州一日慢游；这是测试计划，不代表已经到访。",
            "city_adcode": "440100", "city_name": "广州市",
            "start_date": (date.today() + timedelta(days=7)).isoformat(), "days": 1,
            "daily_start": "09:00", "daily_end": "20:00", "budget_yuan": None,
            "transport": "walking", "pace": "relaxed", "interests": [],
            "must_visit": [item["name"] for item in selection], "selected_pois": selection,
            "candidates": [], "allow_external": True, "allow_model": False,
            "allow_memory_access": False, "memory_ids": [],
        }
        run = api("/agent/runs", payload, expected=201)
        result = run["result"]
        if any(any(word in item["name"] for word in ("打印店", "复印店", "图文快印"))
               for item in result.get("candidates", [])):
            raise AcceptanceError("A support business entered the sightseeing candidate pool.")
        stops = [stop for day in result.get("days", []) for stop in day["stops"]]
        legs = [leg for day in result.get("days", []) for leg in day["legs"]]
        if not all("amap:" + item["id"] in {stop["candidate_id"] for stop in stops} for item in selection):
            raise AcceptanceError("Selected real venues were not all scheduled.")
        if not stops or not all(stop["source"] == "amap" for stop in stops):
            raise AcceptanceError("The timeline contains no verified map candidate set.")
        if not legs or not all(leg["source"] == "amap" and leg["queried_at"] for leg in legs):
            raise AcceptanceError("Real route evidence is missing; no fallback is counted as live success.")
        if result["verification_status"] != "conditional":
            raise AcceptanceError("A partial city plan must remain a conditional draft.")
        report["checks"].extend(["real_map_timeline_and_legs", "unknowns_kept_conditional"])
        old = api(f"/agent/runs/{run['id']}/confirmation", {"expected_revision": run["revision"]})
        edited = api(f"/agent/runs/{run['id']}/draft", {
            "expected_revision": run["revision"], "title": "[R0真实地图验收] 广州一日慢游·已编辑",
        }, method="PATCH")
        api(f"/agent/runs/{run['id']}/confirm", {
            "expected_revision": old["revision"], "confirmation_token": old["confirmation_token"],
            "content_digest": old["content_digest"], "acknowledge_unverified": True,
        }, expected=409)
        report["checks"].append("stale_confirmation_rejected_after_edit")
        proof = api(f"/agent/runs/{run['id']}/confirmation", {"expected_revision": edited["revision"]})
        confirmation = {
            "expected_revision": proof["revision"], "confirmation_token": proof["confirmation_token"],
            "content_digest": proof["content_digest"], "acknowledge_unverified": True,
        }
        saved = api(f"/agent/runs/{run['id']}/confirm", confirmation)
        replay = api(f"/agent/runs/{run['id']}/confirm", confirmation)
        restored = api(f"/agent/runs/{run['id']}")
        if not saved["saved_artifact_id"] or saved["saved_artifact_id"] != replay["saved_artifact_id"]:
            raise AcceptanceError("Confirmed result was not idempotent.")
        if restored["status"] != "confirmed" or restored["revision"] != edited["revision"]:
            raise AcceptanceError("Saved result did not restore.")
        if api("/map/overview")["stats"]["lit_cities"] != before:
            raise AcceptanceError("Planning unexpectedly changed city visits.")
        report["checks"].extend(["explicit_confirmation_saved", "idempotent_confirmation", "read_after_refresh", "plan_did_not_light_up_city"])
        report.update(state="passed", run_id=saved["id"], revision=saved["revision"],
                      artifact_id=saved["saved_artifact_id"], verification_status=result["verification_status"],
                      stop_count=len(stops), route_count=len(legs),
                      candidate_evidence=result["candidates"], days=result["days"],
                      unknowns=result["unknowns"], events=restored["events"])
        (LOCAL / "r0-real-last-run.json").write_text(json.dumps({
            "run_id": saved["id"], "kind": "acceptance_request_with_real_map_evidence",
            "personal_travel_history": False,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
    except (OSError, ValueError, KeyError, AcceptanceError) as error:
        report.update(state="failed", reason=str(error))
    finally:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"state": report["state"], "checks": report["checks"], "reason": report.get("reason"),
                      "report": str(args.output)}, ensure_ascii=False, indent=2))
    if report["state"] != "passed":
        sys.exit(1)


if __name__ == "__main__":
    main()
