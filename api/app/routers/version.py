"""Public, non-secret build identity; not a dependency-readiness endpoint."""

import json
from pathlib import Path

from fastapi import APIRouter

router = APIRouter(tags=["system"])
RELEASE_INFO_PATH = Path(__file__).resolve().parents[1] / "release-info.json"
PUBLIC_FIELDS = (
    "product", "release", "source_commit", "source_dirty", "built_at", "channel",
)


@router.get("/api/v1/version")
def version() -> dict:
    try:
        data = json.loads(RELEASE_INFO_PATH.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise TypeError("Build identity must be an object")
    except (OSError, ValueError, TypeError):
        return {"product": "Voyaura", "channel": "unversioned", "source_commit": None}
    return {key: data[key] for key in PUBLIC_FIELDS if key in data}
