"""Account-authenticated private media, including byte ranges; no shareable read signatures."""

import re
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import StreamingResponse
from minio.error import S3Error
from sqlalchemy import or_, select
from sqlalchemy.orm import Session
from urllib3.exceptions import HTTPError as StorageTransportError

from app.config import settings
from app.database import get_db
from app.errors import AppError
from app.integrations.media_storage import MediaStorage, get_media_storage
from app.models import CityMemory, ImageGenerationJob, MediaAsset

router = APIRouter(tags=["private-media"])


@router.get(
    "/private-media/{key:path}", operation_id="read_private_media", response_class=StreamingResponse
)
@router.head(
    "/private-media/{key:path}", operation_id="head_private_media", response_class=Response
)
def private_content(
    key: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    storage: Annotated[MediaStorage, Depends(get_media_storage)],
    download: bool = Query(False),
):
    actor = db.info.get("actor_id")
    if settings.auth_mode != "accounts":
        raise AppError(
            "PRIVATE_MEDIA_MODE_UNAVAILABLE", "此实例使用原有私有媒体访问方式。", status_code=404
        )
    if not key or len(key) > 512:
        raise AppError("MEDIA_NOT_FOUND", "找不到这份媒体。", status_code=404)
    asset = db.scalar(
        select(MediaAsset)
        .join(CityMemory, CityMemory.id == MediaAsset.memory_id)
        .where(
            CityMemory.user_id == actor,
            MediaAsset.upload_status == "ready",
            MediaAsset.scan_status == "clean",
            MediaAsset.deletion_pending.is_(False),
            or_(MediaAsset.storage_key == key, MediaAsset.thumbnail_key == key),
        )
    )
    job = None
    if asset is None:
        job = db.scalar(
            select(ImageGenerationJob).where(
                ImageGenerationJob.user_id == actor,
                ImageGenerationJob.status == "succeeded",
                ImageGenerationJob.deletion_pending.is_(False),
                ImageGenerationJob.output_storage_key == key,
            )
        )
    if asset is None and job is None:
        raise AppError("MEDIA_NOT_FOUND", "找不到这份媒体。", status_code=404)
    try:
        info = storage.stat(key)
    except AppError as error:
        if error.code == "MEDIA_OBJECT_NOT_FOUND":
            raise AppError("MEDIA_NOT_FOUND", "找不到这份媒体。", status_code=404) from error
        raise
    start, end, status = 0, info.size - 1, 200
    value = request.headers.get("range")
    if value:
        found = re.fullmatch(r"bytes=(\d{0,20})-(\d{0,20})", value)
        if not found or (not found[1] and not found[2]):
            return Response(status_code=416, headers={"Content-Range": f"bytes */{info.size}"})
        if found[1]:
            start = int(found[1])
            end = min(int(found[2]), end) if found[2] else end
        else:
            start = max(0, info.size - int(found[2]))
        if start > end or start >= info.size:
            return Response(status_code=416, headers={"Content-Range": f"bytes */{info.size}"})
        status = 206
    length = max(0, end - start + 1)
    headers = {
        "Accept-Ranges": "bytes",
        "Content-Length": str(length),
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
    }
    if status == 206:
        headers["Content-Range"] = f"bytes {start}-{end}/{info.size}"
    if download:
        filename = asset.original_filename if asset else "voyaura-work.webp"
        from urllib.parse import quote

        headers["Content-Disposition"] = "attachment; filename*=UTF-8''" + quote(filename, safe="")
    if request.method == "HEAD":
        return Response(status_code=status, headers=headers, media_type=info.content_type)
    try:
        response = storage.client.get_object(storage.bucket, key, offset=start, length=length)
    except (S3Error, OSError, StorageTransportError) as error:
        raise AppError(
            "MEDIA_STORAGE_UNAVAILABLE",
            "媒体暂时无法读取，请稍后重试。",
            status_code=503,
            retryable=True,
        ) from error

    def chunks():
        try:
            yield from response.stream(64 * 1024)
        finally:
            response.close()
            response.release_conn()

    return StreamingResponse(
        chunks(), status_code=status, headers=headers, media_type=info.content_type
    )
