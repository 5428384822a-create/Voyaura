import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agent.models import AgentRun, SavedArtifact
from app.agent.schemas import RunCreate, RunOut
from app.agent.service import create_run, out
from app.auth import get_actor
from app.database import get_db
from app.integrations.amap import AMapClient, get_amap_client
from app.memory_models import StoryVersion, TripStory
from app.models import User
from app.trip_records import require_trip
from app.trip_stories import selected_records, source_statuses

router = APIRouter(prefix="/trips/{trip_id}", tags=["trip-stories"])
Db = Annotated[Session, Depends(get_db)]
Actor = Annotated[User, Depends(get_actor)]


class StoryCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    client_request_id: uuid.UUID
    memory_ids: list[uuid.UUID] = Field(min_length=1, max_length=40)
    source_revisions: dict[uuid.UUID, Annotated[int, Field(ge=1)]] = Field(
        min_length=1, max_length=40
    )
    allow_memory_access: bool = False
    goal: str = Field(default="整理这次旅行中我选择的记录", min_length=2, max_length=1500)


class StorySummaryOut(BaseModel):
    id: uuid.UUID
    title: str
    revision: int
    run_id: uuid.UUID
    updated_at: datetime


class StoryListOut(BaseModel):
    items: list[StorySummaryOut]
    total: int
    limit: int
    offset: int


class StorySourceStatus(BaseModel):
    id: uuid.UUID
    title: str
    status: Literal["current", "changed", "deleted"]


class StoryVersionOut(BaseModel):
    revision: int
    run_id: uuid.UUID
    title: str
    created_at: datetime
    sources: list[StorySourceStatus]


class StoryVersionsOut(BaseModel):
    story_id: uuid.UUID
    current_revision: int
    items: list[StoryVersionOut]
    total: int
    limit: int
    offset: int


@router.post("/story-drafts", response_model=RunOut, status_code=201)
def create_story(
    trip_id: uuid.UUID,
    payload: StoryCreate,
    db: Db,
    actor: Actor,
    client: Annotated[AMapClient, Depends(get_amap_client)],
) -> RunOut:
    from app.errors import AppError

    trip = require_trip(db, actor, trip_id)
    if not payload.allow_memory_access:
        raise AppError("STORY_CONSENT_REQUIRED", "请先授权本次读取已选择的记录。", status_code=403)
    selected_records(db, actor, trip, payload.memory_ids)
    request = RunCreate(
        client_request_id=payload.client_request_id,
        kind="story",
        trip_id=trip.id,
        city_adcode=trip.destination_city_adcode,
        city_name=trip.destination_city_name,
        start_date=trip.start_date or date.today(),
        days=1,
        goal=payload.goal,
        allow_memory_access=True,
        memory_ids=payload.memory_ids,
        memory_revisions=payload.source_revisions,
    )
    return out(db, create_run(db, actor, request, client))


@router.get("/stories", response_model=StoryListOut)
def list_stories(
    trip_id: uuid.UUID,
    db: Db,
    actor: Actor,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict:
    require_trip(db, actor, trip_id)
    filters = [TripStory.trip_id == trip_id, TripStory.user_id == actor.id]
    rows = db.scalars(
        select(TripStory)
        .where(*filters)
        .order_by(TripStory.updated_at.desc(), TripStory.id)
        .limit(limit)
        .offset(offset)
    ).all()
    return {
        "items": [
            {
                "id": str(row.id),
                "title": row.title,
                "revision": row.revision,
                "run_id": str(row.current_run_id),
                "updated_at": row.updated_at,
            }
            for row in rows
        ],
        "total": db.scalar(select(func.count(TripStory.id)).where(*filters)) or 0,
        "limit": limit,
        "offset": offset,
    }


@router.get("/stories/{story_id}/versions", response_model=StoryVersionsOut)
def story_versions(
    trip_id: uuid.UUID,
    story_id: uuid.UUID,
    db: Db,
    actor: Actor,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict:
    from app.errors import AppError

    require_trip(db, actor, trip_id)
    story = db.scalar(
        select(TripStory).where(
            TripStory.id == story_id, TripStory.trip_id == trip_id, TripStory.user_id == actor.id
        )
    )
    if not story:
        raise AppError("STORY_NOT_FOUND", "找不到本次旅行的故事。", status_code=404)
    rows = db.execute(
        select(StoryVersion, SavedArtifact, AgentRun)
        .join(SavedArtifact, StoryVersion.artifact_id == SavedArtifact.id)
        .join(AgentRun, StoryVersion.run_id == AgentRun.id)
        .where(StoryVersion.story_id == story.id)
        .order_by(StoryVersion.revision.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return {
        "story_id": str(story.id),
        "current_revision": story.revision,
        "items": [
            {
                "revision": version.revision,
                "run_id": str(run.id),
                "title": artifact.title,
                "created_at": version.created_at,
                "sources": source_statuses(db, run),
            }
            for version, artifact, run in rows
        ],
        "total": story.revision,
        "limit": limit,
        "offset": offset,
    }
