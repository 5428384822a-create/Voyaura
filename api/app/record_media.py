"""Media scoped to one owned actual record, independent of city lighting."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.errors import AppError
from app.integrations.media_storage import MediaStorage, get_media_storage
from app.models import City
from app.routers.media_uploads import media_out
from app.routers.trip_records import Actor, Db
from app.schemas import MediaAssetOut, MediaTaskOut
from app.trip_records import require_record, require_trip

router = APIRouter(prefix="/trips/{trip_id}", tags=["record-media"])


class RecordMediaOut(BaseModel):
    trip_id: uuid.UUID
    record_id: uuid.UUID
    record_revision: int
    city_adcode: str
    city_name: str
    record_title: str
    media: list[MediaAssetOut]
    tasks: list[MediaTaskOut]


@router.get("/records/{record_id}/media", response_model=RecordMediaOut)
def get_record_media(
    trip_id: uuid.UUID,
    record_id: uuid.UUID,
    db: Db,
    actor: Actor,
    storage: Annotated[MediaStorage, Depends(get_media_storage)],
):
    require_trip(db, actor, trip_id)
    record = require_record(db, actor, record_id)
    if record.trip_id != trip_id:
        raise AppError("RECORD_NOT_FOUND", "找不到这次旅行中的记录。", status_code=404)
    city = db.get(City, record.city_id)
    return RecordMediaOut(
        trip_id=trip_id,
        record_id=record_id,
        record_revision=record.revision,
        city_adcode=city.adcode,
        city_name=city.name_zh,
        record_title=record.title,
        media=[
            media_out(asset, storage)
            for asset in record.media_assets
            if asset.upload_status == "ready"
            and asset.scan_status == "clean"
            and not asset.deletion_pending
        ],
        tasks=[
            MediaTaskOut(
                asset_id=asset.id,
                memory_id=record.id,
                memory_title=record.title,
                kind=asset.kind,
                original_filename=asset.original_filename,
                byte_size=asset.byte_size,
                upload_status=asset.upload_status,
                scan_status=asset.scan_status,
                failure_code=asset.failure_code,
                failure_message=asset.processing_error
                or (
                    "历史文件尚未经过安全扫描，请重新选择文件上传；现有文件未被删除。"
                    if asset.scan_status == "not_scanned"
                    else None
                ),
                retryable=asset.failure_code
                in {
                    "MEDIA_SCANNER_UNAVAILABLE",
                    "MEDIA_STORAGE_UNAVAILABLE",
                    "MEDIA_PROCESSING_ERROR",
                    "MEDIA_WORKER_INTERRUPTED",
                },
                deletion_pending=asset.deletion_pending,
                created_at=asset.created_at,
            )
            for asset in record.media_assets
            if asset.upload_status != "ready"
            or asset.deletion_pending
            or asset.scan_status != "clean"
        ],
    )
