"""Public account entry and authenticated session lifecycle; no credential material in output."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import accounts
from app.auth import get_actor
from app.config import settings
from app.database import get_db
from app.errors import AppError
from app.maintenance import admitted_write, validate_binding
from app.models import AccountSession, User

router = APIRouter(prefix="/auth", tags=["accounts"])


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=3, max_length=32, pattern=r"^[A-Za-z][A-Za-z0-9_]{2,31}$")
    password: str = Field(
        min_length=12,
        max_length=128,
        repr=False,
        json_schema_extra={"format": "password", "writeOnly": True},
    )


class Registration(Credentials):
    display_name: str = Field(min_length=1, max_length=60)


class AccountUserOut(BaseModel):
    id: uuid.UUID
    username: str
    display_name: str
    role: str


class SessionOut(BaseModel):
    user: AccountUserOut
    csrf_token: str
    expires_at: datetime
    session_id: uuid.UUID


class AccountConfigOut(BaseModel):
    mode: str
    registration_enabled: bool


class DeviceOut(BaseModel):
    id: uuid.UUID
    device_label: str
    created_at: datetime
    last_seen_at: datetime
    expires_at: datetime
    current: bool


class DevicesOut(BaseModel):
    items: list[DeviceOut]


class SessionActionOut(BaseModel):
    status: str
    current: bool | None = None


@router.get("/config", response_model=AccountConfigOut)
def config():
    return {
        "mode": settings.auth_mode,
        "registration_enabled": settings.auth_mode == "accounts" and settings.registration_enabled,
    }


@router.post("/register", status_code=201, response_model=SessionOut)
def register(
    payload: Registration,
    request: Request,
    response: Response,
    db: Annotated[Session, Depends(get_db)],
):
    validate_binding(db)
    with admitted_write(db, "POST"):
        return accounts.register(db, payload, request, response)


@router.post("/login", response_model=SessionOut)
def login(
    payload: Credentials,
    request: Request,
    response: Response,
    db: Annotated[Session, Depends(get_db)],
):
    validate_binding(db)
    with admitted_write(db, "POST"):
        return accounts.login(db, payload, request, response)


@router.get("/session", response_model=SessionOut)
def current_session(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    actor: Annotated[User, Depends(get_actor)],
):
    accounts.require_accounts()
    session = db.get(AccountSession, request.state.session_id)
    return {
        "user": {
            "id": str(actor.id),
            "username": actor.username,
            "display_name": actor.display_name,
            "role": actor.role,
        },
        "csrf_token": accounts.csrf_token(request.cookies[accounts.cookie_name()]),
        "expires_at": accounts.aware(session.expires_at),
        "session_id": str(session.id),
    }


@router.get("/sessions", response_model=DevicesOut)
def sessions(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    actor: Annotated[User, Depends(get_actor)],
):
    accounts.require_accounts()
    now = datetime.now(UTC)
    return {
        "items": [
            {
                "id": str(row.id),
                "device_label": row.device_label,
                "created_at": accounts.aware(row.created_at),
                "last_seen_at": accounts.aware(row.last_seen_at),
                "expires_at": accounts.aware(row.expires_at),
                "current": row.id == request.state.session_id,
            }
            for row in db.scalars(
                select(AccountSession)
                .where(
                    AccountSession.user_id == actor.id,
                    AccountSession.revoked_at.is_(None),
                    AccountSession.expires_at > now,
                    AccountSession.last_seen_at
                    > now - timedelta(hours=min(max(settings.session_idle_hours, 1), 720)),
                )
                .order_by(AccountSession.created_at.desc())
            )
        ]
    }


@router.post("/logout", response_model=SessionActionOut, response_model_exclude_none=True)
def logout(request: Request, response: Response, db: Annotated[Session, Depends(get_db)]):
    # Revocation remains available in maintenance. Expired cookies can be cleared.
    accounts.require_origin(request)
    try:
        _, session = accounts.session_actor(db, request, write=True)
    except AppError as error:
        if error.status_code != 401:
            raise
    else:
        session.revoked_at = datetime.now(UTC)
        db.commit()
    response.delete_cookie(
        accounts.cookie_name(),
        path="/",
        secure=settings.session_cookie_secure or settings.environment == "production",
        httponly=True,
        samesite="lax",
    )
    return {"status": "signed_out"}


@router.post(
    "/sessions/revoke-others", response_model=SessionActionOut, response_model_exclude_none=True
)
def revoke_others(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    actor: Annotated[User, Depends(get_actor)],
):
    accounts.require_accounts()
    db.execute(
        update(AccountSession)
        .where(
            AccountSession.user_id == actor.id,
            AccountSession.id != request.state.session_id,
            AccountSession.revoked_at.is_(None),
        )
        .values(revoked_at=datetime.now(UTC))
    )
    db.commit()
    return {"status": "other_sessions_revoked"}


@router.delete("/sessions/{session_id}", response_model=SessionActionOut)
def revoke(
    session_id: uuid.UUID,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    actor: Annotated[User, Depends(get_actor)],
):
    accounts.require_accounts()
    session = db.get(AccountSession, session_id)
    if session is None or session.user_id != actor.id:
        raise AppError("AUTH_SESSION_NOT_FOUND", "找不到这项会话。", status_code=404)
    session.revoked_at = datetime.now(UTC)
    db.commit()
    return {"status": "revoked", "current": session_id == request.state.session_id}
