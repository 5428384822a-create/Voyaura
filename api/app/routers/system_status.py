"""Owner-only readiness; liveness /health deliberately remains cheap."""
from datetime import UTC, datetime, timedelta
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends
from redis import Redis
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.auth import get_actor
from app.config import settings
from app.database import get_db
from app.integrations.media_storage import get_media_storage
from app.job_leases import utc
from app.models import User, WorkerHeartbeat

router = APIRouter(prefix="/system", tags=["system-readiness"])


@router.get("/readiness")
def readiness(db: Annotated[Session, Depends(get_db)], actor: Annotated[User, Depends(get_actor)]):
    checks = {}
    db.execute(text("SELECT 1"))
    checks["database"] = "ready"
    try:
        checks["redis"] = "ready" if Redis.from_url(settings.redis_url, socket_connect_timeout=2, socket_timeout=2).ping() else "unavailable"
    except Exception:  # noqa: BLE001 - report unavailable without leaking credential-bearing exception strings
        checks["redis"] = "unavailable"
    try:
        checks["storage"] = "ready" if get_media_storage().client.bucket_exists(settings.minio_bucket) else "not_initialized"
    except Exception:  # noqa: BLE001
        checks["storage"] = "unavailable"
    checks["image_provider"] = "disabled"
    if settings.image_provider == "comfyui":
        try:
            checks["image_provider"] = "ready" if httpx.get(settings.comfyui_base_url + "/system_stats", timeout=3).status_code == 200 else "unavailable"
        except httpx.HTTPError:
            checks["image_provider"] = "unavailable"
    now = datetime.now(UTC)
    rows = list(db.scalars(select(WorkerHeartbeat)))
    for kind in ("media", "image"):
        checks[kind + "_worker"] = "ready" if any(row.kind == kind and row.status == "running" and utc(row.updated_at) >= now - timedelta(seconds=35) for row in rows) else "stale_or_missing"
    # Redis is only a wake-up optimization; report degraded, not lost DB work.
    return {"status": "ready" if all(value in {"ready", "disabled", "not_initialized"} for value in checks.values()) else "degraded",
            "checks": checks, "checked_at": now.isoformat(), "map_configured": bool(settings.amap_web_key),
            "note": "依赖可连接与Worker心跳检查，不代表票务/日期数据或模型效果已经核实。"}
