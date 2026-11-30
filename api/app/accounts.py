"""Password accounts with opaque server sessions; owner-token mode remains explicit."""

import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import case, delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError

from app.config import settings
from app.errors import AppError
from app.models import AccountSession, LoginAttempt, User

COOKIE = "voyaura_session"


def cookie_name():
    return settings.session_cookie_name


PASSWORDS = PasswordHasher(time_cost=2, memory_cost=65536, parallelism=2, type=Type.ID)
DUMMY_HASH = PASSWORDS.hash("not-a-user-password-" + secrets.token_hex(16))


def aware(value):
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def require_accounts():
    if settings.auth_mode != "accounts":
        raise AppError("ACCOUNT_MODE_DISABLED", "此实例使用私有访问模式。", status_code=409)


def csrf_token(token):
    return hmac.new(token.encode(), b"voyaura-csrf-v1", hashlib.sha256).hexdigest()


def require_origin(request):
    origin = request.headers.get("origin")
    expected = {str(request.base_url).rstrip("/"), *settings.cors_origin_list}
    if (origin and origin not in expected) or request.headers.get("sec-fetch-site") == "cross-site":
        raise AppError(
            "AUTH_ORIGIN_FORBIDDEN", "请求来源不受信任，请回到Voyaura页面操作。", status_code=403
        )


def consume_limit(db, namespace, value, limit, seconds):
    now = datetime.now(UTC)
    cutoff = now - timedelta(seconds=seconds)
    key = hashlib.sha256((namespace + ":" + value).encode()).hexdigest()
    if db.get_bind().dialect.name == "sqlite":
        from sqlalchemy.dialects.sqlite import insert
    else:
        from sqlalchemy.dialects.postgresql import insert
    statement = insert(LoginAttempt).values(bucket=key, window_start=now, count=1)
    statement = statement.on_conflict_do_update(
        index_elements=["bucket"],
        set_={
            "window_start": case(
                (LoginAttempt.window_start <= cutoff, now), else_=LoginAttempt.window_start
            ),
            "count": case((LoginAttempt.window_start <= cutoff, 1), else_=LoginAttempt.count + 1),
        },
        where=or_(LoginAttempt.window_start <= cutoff, LoginAttempt.count < limit),
    )
    # psycopg can report rowcount=-1 for prepared INSERTs; RETURNING verifies
    # whether the conditional upsert actually consumed a slot on both engines.
    if db.scalar(statement.returning(LoginAttempt.bucket)) is None:
        db.rollback()
        raise AppError(
            "AUTH_RATE_LIMITED", "尝试次数较多，请稍后再试。", status_code=429, retryable=True
        )
    # Remove old opaque rate buckets; they are operational state, not travel history.
    db.execute(delete(LoginAttempt).where(LoginAttempt.window_start < now - timedelta(days=2)))
    return key


def verify_password(encoded, password):
    try:
        return PASSWORDS.verify(encoded, password)
    except (VerificationError, InvalidHashError):
        return False


def find_user(db, username, *, lock=False):
    user = db.scalar(select(User).where(func.lower(User.username) == username.lower()))
    if user is not None and lock:
        # Serialize password verification/reset/session issuance on both SQLite and PG.
        db.execute(update(User).where(User.id == user.id).values(username=User.username))
        db.refresh(user)
    return user


def initialize_password(db, username, password, *, reset=False, operator=False):
    """Local operator recovery only; callers must hold an admitted maintenance write."""
    if not 12 <= len(password) <= 128:
        raise ValueError("Use a 12–128 character password")
    user = find_user(db, username, lock=True)
    if user is None:
        raise ValueError("Existing user not found; register a new account instead")
    if user.password_hash and not reset:
        raise ValueError("Password already initialized; explicit reset is required")
    user.password_hash = PASSWORDS.hash(password)
    if operator:
        user.role = "operator"
    db.execute(
        update(AccountSession)
        .where(AccountSession.user_id == user.id)
        .values(revoked_at=datetime.now(UTC))
    )
    db.commit()


def create_session(db, user, request, response):
    now = datetime.now(UTC)
    secret = secrets.token_urlsafe(40)
    db.execute(update(User).where(User.id == user.id).values(username=User.username))
    # Bound concurrent device sessions without silently revoking an existing device.
    active = list(
        db.scalars(
            select(AccountSession).where(
                AccountSession.user_id == user.id,
                AccountSession.revoked_at.is_(None),
                AccountSession.expires_at > now,
                AccountSession.last_seen_at
                > now - timedelta(hours=min(max(settings.session_idle_hours, 1), 720)),
            )
        )
    )
    if len(active) >= 10:
        raise AppError(
            "AUTH_DEVICE_LIMIT", "已达到10个在线会话，请先退出旧设备或撤销会话。", status_code=409
        )
    session = AccountSession(
        user_id=user.id,
        token_hash=hashlib.sha256(secret.encode()).hexdigest(),
        created_at=now,
        last_seen_at=now,
        expires_at=now + timedelta(hours=min(max(settings.session_max_hours, 1), 720)),
        device_label=(request.headers.get("user-agent") or "浏览器")[:160],
    )
    db.add(session)
    db.commit()
    db.refresh(session)
    response.set_cookie(
        cookie_name(),
        secret,
        httponly=True,
        secure=settings.session_cookie_secure or settings.environment == "production",
        samesite="lax",
        max_age=int((aware(session.expires_at) - now).total_seconds()),
        path="/",
    )
    return {
        "user": {
            "id": str(user.id),
            "username": user.username,
            "display_name": user.display_name,
            "role": user.role,
        },
        "csrf_token": csrf_token(secret),
        "expires_at": aware(session.expires_at),
        "session_id": str(session.id),
    }


def session_actor(db, request, *, write=False):
    require_accounts()
    token = request.cookies.get(cookie_name(), "")
    if not 40 <= len(token) <= 100:
        raise AppError("AUTH_REQUIRED", "登录后继续使用私人档案。", status_code=401)
    session = db.scalar(
        select(AccountSession).where(
            AccountSession.token_hash == hashlib.sha256(token.encode()).hexdigest()
        )
    )
    now = datetime.now(UTC)
    if (
        session is None
        or session.revoked_at
        or aware(session.expires_at) <= now
        or aware(session.last_seen_at)
        <= now - timedelta(hours=min(max(settings.session_idle_hours, 1), 720))
    ):
        raise AppError("AUTH_SESSION_EXPIRED", "登录已过期，请重新登录后继续。", status_code=401)
    if write:
        require_origin(request)
        supplied = request.headers.get("x-csrf-token", "")
        if not supplied or not hmac.compare_digest(supplied, csrf_token(token)):
            raise AppError("AUTH_CSRF_REQUIRED", "页面授权已失效，请刷新后重试。", status_code=403)
    user = db.get(User, session.user_id)
    if user is None:
        raise AppError("AUTH_SESSION_EXPIRED", "登录已失效，请重新登录。", status_code=401)
    request.state.session_id = session.id
    if aware(session.last_seen_at) < now - timedelta(minutes=1):
        # Session state is excluded from application backup hashes.
        db.execute(
            update(AccountSession)
            .where(AccountSession.id == session.id, AccountSession.revoked_at.is_(None))
            .values(last_seen_at=now)
        )
        db.commit()
    return user, session


def register(db, payload, request, response):
    require_accounts()
    require_origin(request)
    if not settings.registration_enabled:
        raise AppError(
            "AUTH_REGISTRATION_CLOSED", "此实例暂未开放注册，请联系维护者。", status_code=403
        )
    consume_limit(db, "register-ip", request.client.host if request.client else "unknown", 5, 1800)
    db.commit()
    if find_user(db, payload.username):
        raise AppError(
            "AUTH_USERNAME_UNAVAILABLE", "这个用户名暂不可用，请换一个。", status_code=409
        )
    user = User(
        username=payload.username,
        display_name=payload.display_name,
        password_hash=PASSWORDS.hash(payload.password),
        role="traveler",
        is_test_user=False,
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError as error:
        db.rollback()
        raise AppError(
            "AUTH_USERNAME_UNAVAILABLE", "这个用户名暂不可用，请换一个。", status_code=409
        ) from error
    return create_session(db, user, request, response)


def login(db, payload, request, response):
    require_accounts()
    require_origin(request)
    consume_limit(db, "login-ip", request.client.host if request.client else "unknown", 30, 60)
    key = consume_limit(db, "login-name", payload.username.lower(), 5, 900)
    db.commit()
    user = find_user(db, payload.username, lock=True)
    if not verify_password(
        user.password_hash if user and user.password_hash else DUMMY_HASH, payload.password
    ):
        raise AppError("AUTH_INVALID_CREDENTIALS", "用户名或密码不正确。", status_code=401)
    db.execute(delete(LoginAttempt).where(LoginAttempt.bucket == key))
    if PASSWORDS.check_needs_rehash(user.password_hash):
        user.password_hash = PASSWORDS.hash(payload.password)
    db.commit()
    return create_session(db, user, request, response)
