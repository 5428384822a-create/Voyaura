import json

from fastapi.testclient import TestClient

from app.main import app
from app.routers import version


def test_build_identity_is_public_and_filters_secrets(monkeypatch, tmp_path):
    file = tmp_path / "build.json"
    file.write_text(json.dumps({
        "product": "Voyaura", "release": "test-only", "source_commit": "a" * 40,
        "source_dirty": False, "built_at": "2026-11-29T00:00:00+00:00",
        "channel": "candidate", "auth_token": "never-publish", "database_url": "private",
    }), encoding="utf-8")
    monkeypatch.setattr(version, "RELEASE_INFO_PATH", file)
    response = TestClient(app).get("/api/v1/version")
    assert response.status_code == 200
    assert response.json()["source_commit"] == "a" * 40
    assert "auth_token" not in response.json()
    assert "database_url" not in response.json()
    assert response.headers["Cache-Control"] == "no-store"


def test_missing_build_identity_is_not_fabricated(monkeypatch, tmp_path):
    monkeypatch.setattr(version, "RELEASE_INFO_PATH", tmp_path / "missing.json")
    response = TestClient(app).get("/api/v1/version")
    assert response.json()["channel"] == "unversioned"
    assert response.json()["source_commit"] is None


def test_invalid_build_identity_remains_unversioned(monkeypatch, tmp_path):
    file = tmp_path / "invalid.json"
    file.write_text("[]", encoding="utf-8")
    monkeypatch.setattr(version, "RELEASE_INFO_PATH", file)
    response = TestClient(app).get("/api/v1/version")
    assert response.status_code == 200
    assert response.json()["channel"] == "unversioned"
