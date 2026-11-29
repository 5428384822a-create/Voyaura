"""Versioned local edits and explicit external refresh; never implicit provider work."""

import copy
import re
import uuid
from datetime import UTC, datetime

from pydantic import ValidationError
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.agent.models import AgentRun, TripVersion
from app.agent.schemas import RequirementsPreviewRequest, RevisionRequest, RunCreate
from app.agent.service import build_plan, digest, get_run
from app.agent.tools import ToolTrace, collect_legs
from app.agent.travel_chat import CITY_GUIDES, model_credentials, resolve_turn
from app.errors import AppError
from app.integrations.amap import AMapClient
from app.models import City, Trip, User

PLANNING_FIELDS = (
    "goal",
    "city_adcode",
    "city_name",
    "start_date",
    "days",
    "daily_start",
    "daily_end",
    "budget_yuan",
    "transport",
    "pace",
    "interests",
    "must_visit",
)


def preview_requirements(db: Session, payload: RequirementsPreviewRequest) -> dict:
    before = payload.current.model_dump(mode="json")
    if payload.current.kind != "plan":
        raise AppError("AGENT_WRONG_EDIT_KIND", "需求预览仅用于行程。", status_code=422)
    if payload.allow_model and not model_credentials()[0]:
        raise AppError(
            "MODEL_NOT_CONFIGURED",
            "模型尚未配置，可以关闭模型后使用本地条件识别。",
            status_code=409,
        )
    request = copy.deepcopy(before)
    request.update(chat_message=payload.message, allow_model=payload.allow_model)
    cities = {code: item[0] for code, item in CITY_GUIDES.items()}
    cities.update({city.adcode: city.name_zh for city in db.scalars(select(City))})
    trace = ToolTrace()
    source = resolve_turn(request, cities, trace)
    budget = re.search(
        r"(?:总?预算|预算上限)\s*(?:为|是|约)?\s*(\d+(?:\.\d{1,2})?)\s*(?:元|人民币)?",
        payload.message,
    )
    if budget:
        request["budget_yuan"] = float(budget[1])
    date_match = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", payload.message)
    if date_match:
        request["start_date"] = date_match[1]
    proposed = {**before, **{key: request[key] for key in PLANNING_FIELDS}}
    if proposed["city_adcode"] != before["city_adcode"]:
        proposed.update(candidates=[], selected_pois=[], guide_references=None)
    proposed["goal"] = payload.message
    try:
        normalized = RunCreate.model_validate(proposed).model_dump(mode="json")
    except ValidationError:
        raise AppError(
            "REQUIREMENTS_INVALID",
            "识别后的条件超出支持范围或时间冲突，请调整后再试。",
            status_code=422,
        ) from None
    changes = [
        {"field": key, "current": before[key], "proposed": normalized[key]}
        for key in PLANNING_FIELDS
        if before[key] != normalized[key]
    ]
    unsupported = [
        key
        for key in ("stops_per_day", "rest_minutes", "avoid_places")
        if request.get(key) is not None
    ]
    warnings = []
    if unsupported:
        labels = {
            "stops_per_day": "每日景点上限",
            "rest_minutes": "每日休息时长",
            "avoid_places": "排除地点",
        }
        warnings.append(
            "以下附加要求尚不能通过本表单确认，未带入生成："
            + "、".join(labels[key] for key in unsupported)
        )
    if payload.allow_model and source != "deepseek":
        warnings.append("模型未返回可用结果，本次仅提议本地规则识别出的条件。")
    return {
        "proposed": normalized,
        "changes": changes,
        "intent_source": source,
        "warnings": warnings,
        "requires_user_application": True,
    }


def fork_plan(db: Session, actor: User, run_id: uuid.UUID, payload: RevisionRequest) -> AgentRun:
    parent = get_run(db, actor, run_id)
    fingerprint = digest(
        {"revision_parent": str(parent.id), "expected_revision": payload.expected_revision}
    )
    existing = db.scalar(
        select(AgentRun).where(
            AgentRun.user_id == actor.id, AgentRun.client_request_id == payload.client_request_id
        )
    )
    if existing:
        if existing.input_hash != fingerprint:
            raise AppError(
                "AGENT_IDEMPOTENCY_CONFLICT", "请求编号已用于另一项操作。", status_code=409
            )
        return existing
    if (
        parent.kind != "plan"
        or parent.status != "confirmed"
        or parent.revision != payload.expected_revision
    ):
        raise AppError(
            "AGENT_REVISION_NOT_READY", "仅可从当前已保存的行程创建修订。", status_code=409
        )
    version = db.scalar(select(TripVersion).where(TripVersion.run_id == parent.id))
    request = copy.deepcopy(parent.request_snapshot)
    request.pop("trip_context", None)
    if version:
        trip = db.scalar(select(Trip).where(Trip.id == version.trip_id, Trip.user_id == actor.id))
        if trip is None or trip.revision != version.revision:
            raise AppError(
                "TRIP_REVISION_CONFLICT", "请从最新已保存的行程开始修改。", status_code=409
            )
        request["trip_context"] = {"trip_id": str(trip.id), "revision": trip.revision}
    request.update(allow_external=False, allow_model=False)
    request["activity_layout"] = [
        {
            "candidate_id": stop["candidate_id"],
            "day": day["day"],
            "stay_minutes": stop["stay_minutes"],
        }
        for day in parent.result_snapshot["days"]
        for stop in day["stops"]
    ]
    result = copy.deepcopy(parent.result_snapshot)
    child = AgentRun(
        user_id=actor.id,
        client_request_id=payload.client_request_id,
        input_hash=fingerprint,
        kind="plan",
        status="awaiting_confirmation",
        revision=1,
        title=parent.title,
        request_snapshot=request,
        result_snapshot=result,
        events=[
            {
                "sequence": 1,
                "at": datetime.now(UTC).isoformat(),
                "stage": "revision",
                "tool": "trip.create_revision",
                "status": "succeeded",
                "attempt": 1,
                "message": "已从已保存版本建立修订草案，原行程未改变，未重新调用外部服务。",
                "details": {"parent_run_id": str(parent.id)},
            }
        ],
    )
    db.add(child)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = db.scalar(
            select(AgentRun).where(
                AgentRun.user_id == actor.id,
                AgentRun.client_request_id == payload.client_request_id,
            )
        )
        if existing and existing.input_hash == fingerprint:
            return existing
        raise AppError(
            "AGENT_IDEMPOTENCY_CONFLICT", "请求编号发生并发冲突，请重新读取。", status_code=409
        ) from None
    return child


def refresh_routes(
    db: Session, actor: User, run_id: uuid.UUID, revision: int, authorized: bool, client: AMapClient
) -> AgentRun:
    if not authorized:
        raise AppError("EXTERNAL_CONSENT_REQUIRED", "请先授权本次交通查询。", status_code=403)
    run = get_run(db, actor, run_id)
    if run.kind != "plan" or run.status != "awaiting_confirmation" or run.revision != revision:
        raise AppError(
            "AGENT_REVISION_CONFLICT", "草案状态或版本已变化，请重新读取。", status_code=409
        )
    if not client.key:
        raise AppError(
            "AMAP_NOT_CONFIGURED", "地图服务尚未配置，现有行程与未知信息已保留。", status_code=503
        )
    request, previous = copy.deepcopy(run.request_snapshot), copy.deepcopy(run.result_snapshot)
    candidates = {item["id"]: item for item in previous["candidates"]}
    evidence = list(previous.get("evidence_legs", []))
    known = {
        (item["from_id"], item["to_id"])
        for item in evidence
        if item.get("duration_minutes") is not None and item.get("source") == "amap"
    }
    trace = ToolTrace()
    trace.events = copy.deepcopy(run.events)
    query = {**request, "allow_external": True}
    for day in previous["days"]:
        for a, b in zip(day["stops"], day["stops"][1:]):
            edge = (a["candidate_id"], b["candidate_id"])
            if edge not in known:
                fresh = collect_legs(
                    query, [[candidates[edge[0]], candidates[edge[1]]]], client, trace
                )
                evidence = [
                    item for item in evidence if (item["from_id"], item["to_id"]) != edge
                ] + fresh
    result = build_plan(request, previous["candidates"], evidence)
    for key in ("intent_source", "chat", "city_guide"):
        if key in previous:
            result[key] = previous[key]
    trace.add(
        "validation",
        "route_refresh",
        result["verification_status"],
        "交通查询结束，依实际返回重新检查；失败或缺失的路段仍保留未知，旧确认失效。",
    )
    changed = db.execute(
        update(AgentRun)
        .where(
            AgentRun.id == run.id,
            AgentRun.user_id == actor.id,
            AgentRun.revision == revision,
            AgentRun.status == "awaiting_confirmation",
        )
        .values(
            result_snapshot=result,
            events=trace.events,
            revision=revision + 1,
            confirmation_hash=None,
            confirmation_expires_at=None,
            content_digest=None,
            updated_at=datetime.now(UTC),
        )
        .execution_options(synchronize_session=False)
    )
    if changed.rowcount != 1:
        db.rollback()
        raise AppError(
            "AGENT_REVISION_CONFLICT", "查询期间草案已变化，未覆盖新版本。", status_code=409
        )
    db.commit()
    db.refresh(run)
    return run
