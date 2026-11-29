import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app import trip_records as records
from app.auth import get_actor
from app.database import get_db
from app.errors import AppError
from app.models import User
from app.record_schemas import (
    RecordConfirm,
    RecordDraft,
    RecordList,
    RecordOut,
    RecordPreview,
    RecordResult,
)

router = APIRouter(prefix="/trips/{trip_id}", tags=["trip-records"])
Db = Annotated[Session, Depends(get_db)]
Actor = Annotated[User, Depends(get_actor)]


@router.get("/records", response_model=RecordList)
def list_records(
    trip_id: uuid.UUID,
    db: Db,
    actor: Actor,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    unlinked: bool = False,
) -> dict:
    return records.list_records(
        db, actor, records.require_trip(db, actor, trip_id), limit, offset, unlinked
    )


@router.get("/records/{record_id}", response_model=RecordOut)
def get_record(trip_id: uuid.UUID, record_id: uuid.UUID, db: Db, actor: Actor) -> RecordOut:
    records.require_trip(db, actor, trip_id)
    record = records.require_record(db, actor, record_id)
    if record.trip_id != trip_id:
        raise AppError("RECORD_NOT_FOUND", "找不到这次旅行中的记录。", status_code=404)
    return records.record_out(db, record)


@router.post("/records/preview", response_model=RecordPreview)
def preview_record(trip_id: uuid.UUID, payload: RecordDraft, db: Db, actor: Actor) -> RecordPreview:
    return records.preview(db, actor, records.require_trip(db, actor, trip_id), payload)


@router.post("/records/confirm", response_model=RecordResult)
def confirm_record(
    trip_id: uuid.UUID, payload: RecordConfirm, db: Db, actor: Actor
) -> RecordResult:
    return records.confirm(
        db,
        actor,
        records.require_trip(db, actor, trip_id),
        payload.draft,
        payload.confirmation_token,
    )
