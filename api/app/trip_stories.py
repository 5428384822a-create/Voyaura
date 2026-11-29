"""Explicitly selected records -> local story -> immutable private versions."""

import copy
import uuid
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.agent.models import AgentRun, SavedArtifact
from app.agent.schemas import RevisionRequest
from app.agent.tools import ToolTrace
from app.errors import AppError
from app.memory_models import StoryVersion, TripStory
from app.models import CityMemory, Trip, User
from app.trip_records import record_out, require_trip, utc


def selected_records(
    db: Session, actor: User, trip: Trip, ids: list[uuid.UUID]
) -> list[CityMemory]:
    if not ids or len(ids) > 40 or len(set(ids)) != len(ids):
        raise AppError(
            "STORY_SELECTION_REQUIRED", "请逐条选择1至40条本次旅行的记录。", status_code=422
        )
    # No body/other-user record is read just to check an unselected source.
    allowed = set(
        db.scalars(
            select(CityMemory.id).where(
                CityMemory.id.in_(ids),
                CityMemory.user_id == actor.id,
                CityMemory.trip_id == trip.id,
            )
        )
    )
    if allowed != set(ids):
        raise AppError(
            "STORY_SOURCE_NOT_FOUND", "所选记录已变化或不属于本次旅行。", status_code=404
        )
    rows = list(
        db.scalars(
            select(CityMemory)
            .where(
                CityMemory.id.in_(ids),
                CityMemory.user_id == actor.id,
                CityMemory.trip_id == trip.id,
            )
            .order_by(CityMemory.id)
            .with_for_update()
        )
    )
    if {row.id for row in rows} != set(ids):
        raise AppError("STORY_SOURCES_CHANGED", "读取时来源已变化，请重新选择。", status_code=409)
    return sorted(rows, key=lambda row: (utc(row.occurred_at), str(row.id)))


def build_trip_story(db: Session, actor: User, request: dict, trace: ToolTrace) -> dict:
    from app.agent.service import media_fingerprint

    trip = require_trip(db, actor, uuid.UUID(request["trip_id"]))
    rows = selected_records(db, actor, trip, [uuid.UUID(value) for value in request["memory_ids"]])
    sources, sections = [], []
    for row in rows:
        if row.revision != request.get("memory_revisions", {}).get(str(row.id)):
            raise AppError(
                "STORY_SOURCE_REVISION_CONFLICT",
                "所选记录已有新版本，请重新读取并选择。",
                status_code=409,
            )
        item = record_out(db, row)
        source = {
            "id": str(row.id),
            "trip_id": str(trip.id),
            "title": row.title,
            "body": row.body or "",
            "date": item.occurred_on.isoformat(),
            "city": trip.destination_city_name,
            "place": item.place,
            "time_precision": item.time_precision,
            "timezone": item.timezone,
            "local_time": item.local_time,
            "provenance": "user_recorded",
            "source_revision": row.revision,
            "source_updated_at": utc(row.updated_at).isoformat(),
            "media_fingerprint": media_fingerprint(db, row.id),
            "photo_count": sum(
                a.kind == "photo" and a.upload_status == "ready" and a.scan_status == "clean"
                for a in row.media_assets
            ),
            "vlog_count": sum(
                a.kind == "vlog" and a.upload_status == "ready" and a.scan_status == "clean"
                for a in row.media_assets
            ),
        }
        sources.append(source)
        when = source["date"] + (" " + item.local_time if item.local_time else "")
        place = " · " + item.place["name"] if item.place else ""
        text = f"{when}{place}\n{row.title}\n{row.body or ''}".rstrip()
        sections.append({"source_ids": [str(row.id)], "text": text})
    body = "\n\n".join(section["text"] for section in sections)
    if len(body) > 16000:
        raise AppError(
            "STORY_CONTENT_TOO_LARGE",
            "所选材料超过16000字，请减少本次来源或分成多篇故事；未截断任何材料。",
            status_code=422,
        )
    trace.add(
        "tool",
        "memory.read_authorized",
        "succeeded",
        "仅在本地读取逐条选定的本次旅行记录。",
        details={
            "trip_id": str(trip.id),
            "memory_ids": [str(row.id) for row in rows],
            "memory_count": len(rows),
            "sent_externally": False,
        },
    )
    return {
        "intent_source": "local_rules",
        "verification_status": "conditional",
        "summary": f"已按发生日期整理{len(rows)}条所选记录，可继续编辑。",
        "warnings": ["本地整理用户记录，未调用模型或识别照片；记录不构成设备到访证明。"],
        "unknowns": [],
        "trip_id": str(trip.id),
        "source_memories": sources,
        "story_body": body,
        "story_sections": sections,
        "saved_copy_policy": "已保存故事是独立副本；删除或修改来源不会自动移除副本文字。",
    }


def save_story_version(
    db: Session, actor: User, run: AgentRun, artifact: SavedArtifact
) -> TripStory:
    trip = require_trip(db, actor, uuid.UUID(run.request_snapshot["trip_id"]))
    context = run.request_snapshot.get("story_context")
    if context:
        changed = db.execute(
            update(TripStory)
            .where(
                TripStory.id == uuid.UUID(context["story_id"]),
                TripStory.user_id == actor.id,
                TripStory.trip_id == trip.id,
                TripStory.revision == context["revision"],
            )
            .values(
                revision=context["revision"] + 1,
                title=run.title,
                current_run_id=run.id,
                updated_at=datetime.now(UTC),
            )
            .execution_options(synchronize_session=False)
        )
        if changed.rowcount != 1:
            db.rollback()
            raise AppError(
                "STORY_REVISION_CONFLICT",
                "故事已有新版本。草案已保留，请先打开最新故事。",
                status_code=409,
            )
        story = db.get(TripStory, uuid.UUID(context["story_id"]))
        db.refresh(story)
    else:
        story = TripStory(
            user_id=actor.id, trip_id=trip.id, title=run.title, current_run_id=run.id, revision=1
        )
        db.add(story)
        db.flush()
    db.add(
        StoryVersion(
            story_id=story.id, revision=story.revision, run_id=run.id, artifact_id=artifact.id
        )
    )
    return story


def fork_story(db: Session, actor: User, run_id: uuid.UUID, payload: RevisionRequest) -> AgentRun:
    from app.agent.service import digest, get_run, story_sources_current

    fingerprint = digest({"story_parent": str(run_id), "revision": payload.expected_revision})
    existing = db.scalar(
        select(AgentRun).where(
            AgentRun.user_id == actor.id, AgentRun.client_request_id == payload.client_request_id
        )
    )
    if existing:
        if existing.input_hash != fingerprint:
            raise AppError("IDEMPOTENCY_CONFLICT", "请求编号已用于其他任务。", status_code=409)
        return get_run(db, actor, existing.id)
    parent = get_run(db, actor, run_id)
    version = db.scalar(select(StoryVersion).where(StoryVersion.run_id == parent.id))
    if (
        parent.kind != "story"
        or parent.status != "confirmed"
        or parent.revision != payload.expected_revision
        or not version
    ):
        raise AppError(
            "STORY_REVISION_UNAVAILABLE", "请从已保存的旅行故事创建修订。", status_code=409
        )
    story = db.scalar(
        select(TripStory).where(TripStory.id == version.story_id, TripStory.user_id == actor.id)
    )
    if not story or story.current_run_id != parent.id:
        raise AppError("STORY_REVISION_CONFLICT", "请先打开最新故事版本。", status_code=409)
    if not story_sources_current(db, parent):
        raise AppError(
            "STORY_SOURCES_CHANGED",
            "原材料已变化，保存副本仍可阅读；请选择当前记录重新整理。",
            status_code=409,
        )
    request = copy.deepcopy(parent.request_snapshot)
    request["client_request_id"] = str(payload.client_request_id)
    request["story_context"] = {"story_id": str(story.id), "revision": story.revision}
    child = AgentRun(
        user_id=actor.id,
        client_request_id=payload.client_request_id,
        input_hash=fingerprint,
        kind="story",
        title=parent.title,
        request_snapshot=request,
        result_snapshot=copy.deepcopy(parent.result_snapshot),
        events=[
            {
                "sequence": 1,
                "at": datetime.now(UTC).isoformat(),
                "stage": "revision",
                "tool": "story.revise",
                "status": "succeeded",
                "attempt": 1,
                "message": "从已保存故事建立可编辑草案，旧版保持不变。",
            }
        ],
        status="awaiting_confirmation",
        revision=1,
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
            return get_run(db, actor, existing.id)
        raise AppError("IDEMPOTENCY_CONFLICT", "并发故事修订请求冲突。", status_code=409) from None
    return child


def source_statuses(db: Session, run: AgentRun) -> list[dict]:
    from app.agent.service import media_fingerprint

    result = []
    for source in run.result_snapshot.get("source_memories", []):
        row = db.scalar(
            select(CityMemory).where(
                CityMemory.id == uuid.UUID(source["id"]), CityMemory.user_id == run.user_id
            )
        )
        status = "deleted" if row is None else "current"
        if row and (
            row.revision != source.get("source_revision")
            or utc(row.updated_at).isoformat() != source["source_updated_at"]
            or str(row.trip_id) != source.get("trip_id")
            or media_fingerprint(db, row.id) != source.get("media_fingerprint")
        ):
            status = "changed"
        result.append({"id": source["id"], "title": source["title"], "status": status})
    return result
