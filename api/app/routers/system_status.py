"""Owner-only readiness; liveness /health deliberately remains cheap."""

from datetime import UTC, datetime, timedelta
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends
from redis import Redis
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.auth import get_actor, require_operator
from app.config import settings
from app.database import get_db
from app.integrations.media_storage import get_media_storage
from app.job_leases import utc
from app.maintenance import mode
from app.models import ImageGenerationJob, MediaAsset, ObjectCleanup, User, WorkerHeartbeat

router = APIRouter(prefix="/system", tags=["system-readiness"])


@router.get("/readiness")
def readiness(db: Annotated[Session, Depends(get_db)], actor: Annotated[User, Depends(get_actor)]):
    require_operator(actor)
    checks = {}
    db.execute(text("SELECT 1"))
    checks["database"] = "ready"
    try:
        with Redis.from_url(settings.redis_url,socket_connect_timeout=2,socket_timeout=2) as client:
            checks["redis"] = "ready" if client.ping() else "unavailable"
    except Exception:  # noqa: BLE001 - report unavailable without leaking credential-bearing exception strings
        checks["redis"] = "unavailable"
    try:
        storage = get_media_storage()
        checks["storage"] = (
            "ready"
            if getattr(storage, "health_client", storage.client).bucket_exists(
                settings.minio_bucket
            )
            else "not_initialized"
        )
    except Exception:  # noqa: BLE001
        checks["storage"] = "unavailable"
    checks["image_provider"] = "disabled"
    if settings.image_provider == "comfyui":
        try:
            checks["image_provider"] = (
                "ready"
                if httpx.get(settings.comfyui_base_url + "/system_stats", timeout=3).status_code
                == 200
                else "unavailable"
            )
        except httpx.HTTPError:
            checks["image_provider"] = "unavailable"
    maintenance_mode = mode(db)
    now = datetime.now(UTC)
    rows = list(db.scalars(select(WorkerHeartbeat)))
    for kind in ("media", "image"):
        checks[kind + "_worker"] = (
            "ready"
            if any(
                row.kind == kind
                and row.status == "running"
                and utc(row.updated_at) >= now - timedelta(seconds=35)
                for row in rows
            )
            else "stale_or_missing"
        )
    # Redis is only a wake-up optimization; report degraded, not lost DB work.
    return {
        "status": "maintenance"
        if maintenance_mode != "running"
        else "ready"
        if all(value in {"ready", "disabled", "not_initialized"} for value in checks.values())
        else "degraded",
        "checks": checks,
        "maintenance_mode": maintenance_mode,
        "checked_at": now.isoformat(),
        "map_configured": bool(settings.amap_web_key),
        "note": "依赖可连接与Worker心跳检查，不代表票务/日期数据或模型效果已经核实。",
    }


@router.get("/operations")
def operations(db: Annotated[Session, Depends(get_db)], actor: Annotated[User, Depends(get_actor)]):
    require_operator(actor)
    now = datetime.now(UTC)
    groups = {}
    oldest = {}
    for name, model, column in [
        ("media", MediaAsset, MediaAsset.upload_status),
        ("image", ImageGenerationJob, ImageGenerationJob.status),
        ("cleanup", ObjectCleanup, ObjectCleanup.status),
    ]:
        groups[name] = {
            status: count
            for status, count in db.execute(select(column, func.count()).group_by(column))
        }
        active = (
            column.in_(["pending", "processing"])
            if name == "media"
            else column.in_(["queued", "running", "unknown"])
        )
        first = db.scalar(select(func.min(model.created_at)).where(active))
        oldest[name] = max(0, int((now - utc(first)).total_seconds())) if first else None
    alerts = []
    for name, counts in groups.items():
        if counts.get("failed", 0) or counts.get("unknown", 0):
            alerts.append(
                {
                    "code": name.upper() + "_ATTENTION",
                    "count": counts.get("failed", 0) + counts.get("unknown", 0),
                }
            )
        if (oldest[name] or 0) > 300:
            alerts.append({"code": name.upper() + "_BACKLOG", "age_seconds": oldest[name]})
    return {
        "checked_at": now.isoformat(),
        "maintenance_mode": mode(db),
        "counts": groups,
        "oldest_pending_seconds": oldest,
        "alerts": alerts,
        "note": "仅含运行计数，不包含照片、行程正文或访问凭证；心跳不代表任务已经完成。",
    }
