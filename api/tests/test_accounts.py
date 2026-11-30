"""Actual API/DB account and cross-user tests; media/scanner below explicitly use test doubles."""

import hashlib
import io
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from urllib.parse import quote

import pytest
from sqlalchemy import select
from test_agent import ctx as base_fixture
from test_agent import plan_payload
from test_media_workflow import media as media_fixture
from test_media_workflow import ready

from app import accounts
from app.config import settings
from app.models import AccountSession, MediaAsset, User

PASSWORD = "[EXPLICIT_TEST]not-a-real-password!"


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    yield from base_fixture.__wrapped__(tmp_path, monkeypatch)


@pytest.fixture
def enabled(ctx, monkeypatch):
    monkeypatch.setattr(settings, "auth_mode", "accounts")
    monkeypatch.setattr(settings, "registration_enabled", True)
    return ctx


def register(ctx, name="TravelerA"):
    ctx.client.cookies.clear()
    ctx.client.headers.pop("X-CSRF-Token", None)
    response = ctx.client.post(
        "/api/v1/auth/register",
        json={"username": name, "display_name": "[软件测试]" + name, "password": PASSWORD},
    )
    assert response.status_code == 201, response.text
    data = response.json()
    ctx.client.headers["X-CSRF-Token"] = data["csrf_token"]
    return data, ctx.client.cookies.get(accounts.COOKIE)


def use(ctx, secret, csrf):
    ctx.client.cookies.clear()
    ctx.client.cookies.set(accounts.COOKIE, secret)
    ctx.client.headers["X-CSRF-Token"] = csrf


def test_password_cookie_hash_and_owner_token_disabled(enabled):
    ctx = enabled
    assert ctx.client.get("/api/v1/auth/me").status_code == 401
    data, secret = register(ctx)
    assert ctx.client.get("/api/v1/auth/me").json()["username"] == "TravelerA"
    assert secret not in str(data)
    with ctx.sessions() as db:
        user = db.scalar(select(User).where(User.username == "TravelerA"))
        assert user.password_hash.startswith("$argon2id$") and PASSWORD not in user.password_hash
        session = db.scalar(select(AccountSession).where(AccountSession.user_id == user.id))
        assert session.token_hash == hashlib.sha256(secret.encode()).hexdigest()
    login = ctx.client.post(
        "/api/v1/auth/login", json={"username": "travelera", "password": PASSWORD}
    )
    assert login.status_code == 200
    assert (
        "HttpOnly" in login.headers["set-cookie"] and "SameSite=lax" in login.headers["set-cookie"]
    )
    assert "password" not in str(login.json()) and secret not in login.text


def test_csrf_and_cross_origin_rejected_without_writing(enabled):
    ctx = enabled
    data, _ = register(ctx)
    ctx.client.headers.pop("X-CSRF-Token")
    assert (
        ctx.client.post("/api/v1/agent/runs", json=plan_payload()).json()["error"]["code"]
        == "AUTH_CSRF_REQUIRED"
    )
    ctx.client.headers["X-CSRF-Token"] = data["csrf_token"]
    assert (
        ctx.client.post(
            "/api/v1/agent/runs",
            json=plan_payload(),
            headers={"Origin": "https://malicious.invalid"},
        ).status_code
        == 403
    )
    assert (
        ctx.client.post(
            "/api/v1/auth/login",
            json={"username": "TravelerA", "password": PASSWORD},
            headers={"Origin": "null"},
        ).status_code
        == 403
    )


def test_casefold_and_existing_owner_cannot_be_claimed(enabled):
    ctx = enabled
    register(ctx)
    for name in ["travelera", "AuroraRovella"]:
        response = ctx.client.post(
            "/api/v1/auth/register",
            json={"username": name, "display_name": "takeover attempt", "password": PASSWORD},
        )
        assert response.status_code == 409
    with ctx.sessions() as db:
        assert db.get(User, ctx.owner_id).password_hash is None
        from sqlalchemy.exc import IntegrityError

        # The database also protects competing registrations, even after their precheck.
        db.add(User(username="travelera", display_name="[test]competing registration"))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()


def test_two_users_cannot_read_change_confirm_or_delete_each_others_trip(enabled):
    ctx = enabled
    a, token = register(ctx)
    created = ctx.client.post("/api/v1/agent/runs", json=plan_payload())
    assert created.status_code == 201, created.text
    run = created.json()
    proof = ctx.client.post(
        f"/api/v1/agent/runs/{run['id']}/confirmation", json={"expected_revision": run["revision"]}
    ).json()
    saved = ctx.client.post(
        f"/api/v1/agent/runs/{run['id']}/confirm",
        json={
            "expected_revision": run["revision"],
            "confirmation_token": proof["confirmation_token"],
            "content_digest": proof["content_digest"],
            "acknowledge_unverified": True,
        },
    ).json()
    trip = saved["saved_trip_id"]
    register(ctx, "TravelerB")
    assert ctx.client.get("/api/v1/trips").json()["total"] == 0
    assert ctx.client.get(f"/api/v1/trips/{trip}").status_code == 404
    assert ctx.client.get(f"/api/v1/agent/runs/{run['id']}").status_code == 404
    assert (
        ctx.client.patch(
            f"/api/v1/agent/runs/{run['id']}/draft",
            json={"expected_revision": run["revision"], "title": "cross user"},
        ).status_code
        == 404
    )
    assert ctx.client.get("/api/v1/map/overview?username=TravelerA").status_code == 403
    assert ctx.client.get("/api/v1/users/TravelerA").status_code == 403
    use(ctx, token, a["csrf_token"])
    assert ctx.client.get(f"/api/v1/trips/{trip}").status_code == 200


def test_private_photo_is_authorized_on_each_range_and_head_request(enabled):
    ctx = enabled
    a, token = register(ctx)
    media = media_fixture.__wrapped__(ctx)
    _, _, asset, _ = ready(ctx, media)

    class Stream(io.BytesIO):
        def stream(self, size):
            while value := self.read(size):
                yield value

        def release_conn(self):
            pass

    def get_object(bucket, key, offset=0, length=None):
        return Stream(
            media.objects[key][0][offset : offset + length if length is not None else None]
        )

    media.client = SimpleNamespace(get_object=get_object)
    media.bucket = "explicit-test"
    with ctx.sessions() as db:
        key = db.get(MediaAsset, asset).storage_key
    path = "/api/v1/private-media/" + quote(key, safe="/")
    full = ctx.client.get(path)
    assert full.status_code == 200
    partial = ctx.client.get(path, headers={"Range": "bytes=0-9"})
    assert partial.status_code == 206
    assert partial.content == full.content[:10] and partial.headers["content-range"].startswith(
        "bytes 0-9/"
    )
    assert ctx.client.head(path).content == b""
    assert ctx.client.get(path, headers={"Range": "bytes=999999999-"}).status_code == 416
    register(ctx, "TravelerB")
    assert ctx.client.get(path).status_code == 404
    assert ctx.client.head(path).status_code == 404
    assert (
        ctx.client.post(
            "/api/v1/image-jobs",
            json={
                "source_asset_id": str(asset),
                "client_request_id": str(uuid.uuid4()),
                "style_id": "watercolor_postcard",
                "allow_source_processing": True,
            },
        ).status_code
        == 404
    )
    use(ctx, token, a["csrf_token"])
    assert ctx.client.post("/api/v1/auth/logout", json={}).status_code == 200
    assert ctx.client.get(path).status_code == 401


def test_session_revoke_others_expiry_and_logout(enabled):
    ctx = enabled
    first, secret = register(ctx)
    second = ctx.client.post(
        "/api/v1/auth/login", json={"username": "TravelerA", "password": PASSWORD}
    ).json()
    token = ctx.client.cookies.get(accounts.COOKIE)
    ctx.client.headers["X-CSRF-Token"] = second["csrf_token"]
    assert len(ctx.client.get("/api/v1/auth/sessions").json()["items"]) == 2
    assert ctx.client.post("/api/v1/auth/sessions/revoke-others", json={}).status_code == 200
    use(ctx, secret, first["csrf_token"])
    assert ctx.client.get("/api/v1/auth/me").status_code == 401
    use(ctx, token, second["csrf_token"])
    with ctx.sessions.begin() as db:
        db.get(AccountSession, uuid.UUID(second["session_id"])).expires_at = datetime.now(
            UTC
        ) - timedelta(seconds=1)
    assert ctx.client.get("/api/v1/auth/me").json()["error"]["code"] == "AUTH_SESSION_EXPIRED"
    assert ctx.client.post("/api/v1/auth/logout", json={}).status_code == 200


def test_unknown_user_wrong_password_and_rate_limit(enabled):
    ctx = enabled
    register(ctx)
    ctx.client.cookies.clear()
    for _ in range(5):
        response = ctx.client.post(
            "/api/v1/auth/login",
            json={"username": "TravelerA", "password": "wrong-password-that-is-long"},
        )
        assert response.status_code == 401
    response = ctx.client.post(
        "/api/v1/auth/login", json={"username": "TravelerA", "password": PASSWORD}
    )
    assert response.status_code == 429
    assert PASSWORD not in response.text


def test_registration_switch_and_operator_information_boundary(enabled, monkeypatch):
    ctx = enabled
    register(ctx)
    assert ctx.client.get("/api/v1/system/readiness").status_code == 403
    assert ctx.client.get("/api/v1/system/operations").status_code == 403
    monkeypatch.setattr(settings, "registration_enabled", False)
    assert (
        ctx.client.post(
            "/api/v1/auth/register",
            json={"username": "ClosedUser", "display_name": "closed", "password": PASSWORD},
        ).status_code
        == 403
    )


def test_validation_never_reflects_password_and_security_cookie(enabled, monkeypatch):
    ctx = enabled
    response = ctx.client.post(
        "/api/v1/auth/register",
        json={"username": "x", "password": "private-short", "display_name": "x"},
    )
    assert response.status_code == 422 and "private-short" not in response.text
    monkeypatch.setattr(settings, "session_cookie_secure", True)
    response = ctx.client.post(
        "/api/v1/auth/register",
        json={"username": "SecureUser", "display_name": "secure", "password": PASSWORD},
    )
    assert "Secure" in response.headers["set-cookie"]


def test_cross_user_session_revocation_and_idle_limit(enabled):
    ctx = enabled
    first, secret = register(ctx)
    register(ctx, "TravelerB")
    assert ctx.client.delete("/api/v1/auth/sessions/" + first["session_id"]).status_code == 404
    use(ctx, secret, first["csrf_token"])
    with ctx.sessions.begin() as db:
        db.get(AccountSession, uuid.UUID(first["session_id"])).last_seen_at = datetime.now(
            UTC
        ) - timedelta(days=2)
    assert ctx.client.get("/api/v1/auth/session").status_code == 401
    response = ctx.client.post(
        "/api/v1/auth/login", json={"username": "TravelerA", "password": PASSWORD}
    )
    assert response.status_code == 200
    ctx.client.headers["X-CSRF-Token"] = response.json()["csrf_token"]
    assert len(ctx.client.get("/api/v1/auth/sessions").json()["items"]) == 1


def test_active_device_cap_and_local_password_recovery(enabled):
    ctx = enabled
    first, secret = register(ctx)
    with ctx.sessions.begin() as db:
        current = db.get(AccountSession, uuid.UUID(first["session_id"]))
        for _ in range(9):
            db.add(
                AccountSession(
                    user_id=current.user_id,
                    token_hash=uuid.uuid4().hex,
                    created_at=datetime.now(UTC),
                    last_seen_at=datetime.now(UTC),
                    expires_at=datetime.now(UTC) + timedelta(days=1),
                    device_label="[test]",
                )
            )
    assert (
        ctx.client.post(
            "/api/v1/auth/login", json={"username": "TravelerA", "password": PASSWORD}
        ).status_code
        == 409
    )
    from app.maintenance import admitted_write

    with ctx.sessions() as db, admitted_write(db, "POST"):
        with pytest.raises(ValueError, match="explicit reset"):
            accounts.initialize_password(db, "TravelerA", PASSWORD)
        db.rollback()
    with ctx.sessions() as db, admitted_write(db, "POST"):
        accounts.initialize_password(db, "TravelerA", PASSWORD + "reset", reset=True)
    use(ctx, secret, first["csrf_token"])
    assert ctx.client.get("/api/v1/auth/session").status_code == 401
    assert (
        ctx.client.post(
            "/api/v1/auth/login", json={"username": "TravelerA", "password": PASSWORD}
        ).status_code
        == 401
    )
    assert (
        ctx.client.post(
            "/api/v1/auth/login", json={"username": "TravelerA", "password": PASSWORD + "reset"}
        ).status_code
        == 200
    )


def test_revocation_before_commit_fences_an_already_admitted_write(enabled):
    ctx = enabled
    first, _ = register(ctx)
    from app.errors import AppError
    from app.maintenance import admitted_write

    with ctx.sessions() as db:
        db.info["account_session_id"] = uuid.UUID(first["session_id"])
        with admitted_write(db, "POST"):
            user = accounts.find_user(db, "TravelerA")
            user.display_name = "[test]must-not-commit"
            with ctx.sessions.begin() as revoker:
                revoker.get(
                    AccountSession, uuid.UUID(first["session_id"])
                ).revoked_at = datetime.now(UTC)
            with pytest.raises(AppError, match="登录已失效"):
                db.commit()
            db.rollback()
    with ctx.sessions() as db:
        assert accounts.find_user(db, "TravelerA").display_name != "[test]must-not-commit"


def test_record_story_and_media_task_ids_do_not_bypass_ownership(enabled):
    ctx = enabled
    first, token = register(ctx)
    media = media_fixture.__wrapped__(ctx)
    trip, record, asset, path = ready(ctx, media)
    from test_media_workflow import create_job

    job_id, _ = create_job(ctx, asset)
    register(ctx, "TravelerB")
    for suffix in ["/status", "/delete-preview"]:
        response = (
            ctx.client.get(path + "/" + str(asset) + suffix)
            if suffix == "/status"
            else ctx.client.post(
                path + "/" + str(asset) + suffix, json={"client_request_id": str(uuid.uuid4())}
            )
        )
        assert response.status_code == 404
    assert ctx.client.get(f"/api/v1/trips/{trip['id']}/records/{record['id']}").status_code == 404
    assert (
        ctx.client.post(
            f"/api/v1/trips/{trip['id']}/story-drafts",
            json={
                "client_request_id": str(uuid.uuid4()),
                "memory_ids": [record["id"]],
                "source_revisions": {record["id"]: record["revision"]},
                "allow_memory_access": True,
            },
        ).status_code
        == 404
    )
    assert ctx.client.get("/api/v1/image-jobs/" + str(job_id)).status_code == 404
    assert (
        ctx.client.post(
            f"/api/v1/image-jobs/{job_id}/delete-confirm",
            json={"client_request_id": str(uuid.uuid4())},
        ).status_code
        == 404
    )
    use(ctx, token, first["csrf_token"])
    assert ctx.client.get("/api/v1/image-jobs/" + str(job_id)).status_code == 200
