"""Project a user-confirmed plan in the caller's confirmation transaction."""

import copy
import uuid
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

from sqlalchemy import select, update
from sqlalchemy.orm import Session, selectinload

from app.agent.assurance import day_assurance, rules_for
from app.agent.models import AgentRun, SavedArtifact, TripVersion
from app.errors import AppError
from app.models import ItineraryEvidence, ItineraryStop, TransferLeg, Trip, TripDay, User


def timestamp(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def save_trip_version(db: Session, actor: User, run: AgentRun, artifact: SavedArtifact) -> Trip:
    request, result = run.request_snapshot, run.result_snapshot
    context = request.get("trip_context")
    now = datetime.now(UTC)
    if context:
        expected = context["revision"]
        changed = db.execute(
            update(Trip)
            .where(
                Trip.id == uuid.UUID(context["trip_id"]),
                Trip.user_id == actor.id,
                Trip.revision == expected,
            )
            .values(revision=expected + 1, source_run_id=run.id, updated_at=now)
            .execution_options(synchronize_session=False)
        )
        if changed.rowcount != 1:
            db.rollback()
            raise AppError(
                "TRIP_REVISION_CONFLICT",
                "行程已有新版本。草案已保留，请先打开最新行程。",
                status_code=409,
            )
        trip = db.scalar(
            select(Trip)
            .options(selectinload(Trip.days), selectinload(Trip.evidence))
            .where(Trip.id == uuid.UUID(context["trip_id"]), Trip.user_id == actor.id)
        )
        db.refresh(trip)
        # Preserve immutable runs/artifacts; replace only the latest relational projection.
        trip.evidence.clear()
        trip.days.clear()
        db.flush()
    else:
        trip = Trip(
            user_id=actor.id,
            client_request_id=uuid.uuid5(run.id, "formal-trip"),
            request_fingerprint=artifact.content_digest,
            revision=1,
            source_run_id=run.id,
        )
        db.add(trip)
    trip.title, trip.status = run.title, "confirmed"
    trip.destination_city_name = request["city_name"]
    trip.destination_city_adcode = request["city_adcode"]
    trip.start_date = date.fromisoformat(request["start_date"])
    trip.end_date = trip.start_date + timedelta(days=request["days"] - 1)
    trip.day_count, trip.timezone = request["days"], "Asia/Shanghai"
    trip.party_type, trip.pace = "unspecified", request["pace"]
    trip.interests, trip.transport_modes = request["interests"], [request["transport"]]
    trip.dietary_constraints = []
    trip.total_budget_yuan = (
        Decimal(str(request["budget_yuan"])) if request["budget_yuan"] is not None else None
    )
    trip.daily_start_time, trip.daily_end_time = (
        time.fromisoformat(request["daily_start"]),
        time.fromisoformat(request["daily_end"]),
    )
    trip.requirements_snapshot = copy.deepcopy(request)
    trip.verification_status = result["verification_status"]
    trip.confirmed_at, trip.updated_at = now, now
    by_id = {item["id"]: item for item in result["candidates"]}
    evidence_records = []
    db.flush()
    for day in result["days"]:
        projected = TripDay(
            day_number=day["day"],
            travel_date=date.fromisoformat(day["date"]),
            status="confirmed",
            start_time=time.fromisoformat(day["start"]),
            end_time=time.fromisoformat(day["end"]),
            walking_intensity=("unknown" if not day["legs"] or any(leg.get("mode", request["transport"]) != "walking" or leg.get("distance_meters") is None for leg in day["legs"]) else
                               "low" if sum(leg["distance_meters"] for leg in day["legs"]) <= 3000 else
                               "moderate" if sum(leg["distance_meters"] for leg in day["legs"]) <= 8000 else "high"),
        )
        trip.days.append(projected)
        stops = {}
        for index, stop in enumerate(day["stops"], 1):
            candidate = by_id[stop["candidate_id"]]
            matching_rules = rules_for(request, candidate, day["date"])
            ticket = matching_rules[0].get("ticket_price_yuan") if matching_rules else candidate.get("cost_yuan")
            assurance = stop.get("assurance") or day_assurance(request, candidate, day["date"])
            if assurance["opening_status"] == "stale":
                ticket = None
            record = ItineraryStop(
                id=uuid.uuid4(),
                sequence=index,
                kind="attraction",
                name=stop["name"],
                poi_id=candidate["id"].removeprefix("amap:")
                if candidate["source"] == "amap"
                else None,
                address=candidate.get("address"),
                longitude=stop["longitude"],
                latitude=stop["latitude"],
                coordinate_system="GCJ02",
                start_time=time.fromisoformat(stop["arrival"]),
                end_time=time.fromisoformat(stop["departure"]),
                suggested_duration_minutes=stop["stay_minutes"],
                opening_status="needs_verification",
                opening_hours=(" / ".join(f"{start // 60:02d}:{start % 60:02d}—{end // 60:02d}:{end % 60:02d}"
                                           for start, end in assurance["windows"]) or None),
                ticket_price_yuan=Decimal(str(ticket))
                if ticket is not None
                else None,
                verification_status="verified" if candidate["source"] == "amap" else "unverified",
                status="confirmed",
                source_queried_at=timestamp(candidate.get("queried_at")),
            )
            projected.stops.append(record)
            stops[stop["candidate_id"]] = record
            evidence_records.append(
                ItineraryEvidence(
                    stop_id=record.id,
                    evidence_type="poi",
                    provider=candidate["source"],
                    external_id=candidate["id"],
                    source_name=candidate["name"],
                    source_url=candidate.get("source_url"),
                    queried_at=timestamp(candidate.get("queried_at")) or now,
                    confidence_status="verified" if candidate["source"] == "amap" else "unverified",
                    value_snapshot=copy.deepcopy(candidate),
                    usage_note="仅说明地点来源，不代表日期开放、完整费用或实际到访。",
                )
            )
            if matching_rules:
                rule = matching_rules[0]
                evidence_records.append(ItineraryEvidence(
                    stop_id=record.id, evidence_type="opening_hours", provider="user_provided",
                    external_id=candidate["id"], source_name=candidate["name"], source_url=rule.get("source_url"),
                    queried_at=timestamp(rule["checked_at"]), confidence_status="unverified",
                    value_snapshot=copy.deepcopy(assurance), usage_note=assurance["disclosure"],
                ))
        for index, leg in enumerate(day["legs"], 1):
            projected.transfer_legs.append(
                TransferLeg(
                    sequence=index,
                    from_stop_id=stops[leg["from_id"]].id,
                    to_stop_id=stops[leg["to_id"]].id,
                    mode=leg.get("mode") or request["transport"],
                    provider=leg["source"],
                    distance_meters=leg["distance_meters"],
                    duration_seconds=leg["duration_minutes"] * 60
                    if leg["duration_minutes"] is not None
                    else None,
                    verification_status="verified"
                    if leg["source"] == "amap" and leg["duration_minutes"] is not None
                    else "estimated",
                    queried_at=timestamp(leg.get("queried_at")),
                    route_snapshot=copy.deepcopy(leg),
                )
            )
    db.flush()
    trip.evidence.extend(evidence_records)
    db.add(
        TripVersion(trip_id=trip.id, revision=trip.revision, run_id=run.id, artifact_id=artifact.id)
    )
    return trip
