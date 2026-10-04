from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, Request, Response, status
from sqlalchemy import select

from app.config import get_settings
from app.deps import CurrentUser, SessionDep
from app.models import EngineSettings, EngineState, User
from app.models.enums import Actor
from app.schemas.auth import LoginIn, RegisterIn, UserOut
from app.security.auth import (
    ACCESS_COOKIE,
    REFRESH_COOKIE,
    TokenError,
    create_token,
    decode_token,
    hash_password,
    verify_password,
)
from app.security.crypto import Envelope
from app.services.events import emit_event

router = APIRouter(prefix="/auth", tags=["auth"])

# Verified against when the email doesn't exist, so response timing doesn't reveal accounts.
_DUMMY_HASH = hash_password("dummy-password-for-timing-0")
REFRESH_PATH = "/api/auth"


def set_auth_cookies(response: Response, user: User) -> None:
    s = get_settings()
    access, access_exp = create_token(user.id, user.token_version, "access")
    refresh, refresh_exp = create_token(user.id, user.token_version, "refresh")
    common = {"httponly": True, "secure": s.cookie_secure, "domain": s.cookie_domain}
    response.set_cookie(ACCESS_COOKIE, access, samesite="lax", path="/", expires=access_exp, **common)
    response.set_cookie(REFRESH_COOKIE, refresh, samesite="strict", path=REFRESH_PATH, expires=refresh_exp,
                        **common)


def clear_auth_cookies(response: Response) -> None:
    s = get_settings()
    response.delete_cookie(ACCESS_COOKIE, path="/", domain=s.cookie_domain)
    response.delete_cookie(REFRESH_COOKIE, path=REFRESH_PATH, domain=s.cookie_domain)


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def register(body: RegisterIn, response: Response, session: SessionDep) -> User:
    s = get_settings()
    if not s.allow_registration:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Registration is disabled")
    email = body.email.lower()
    if await session.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with this email already exists")
    user = User(
        id=uuid.uuid4(),
        email=email,
        password_hash=hash_password(body.password),
        full_name=body.full_name,
        wrapped_dek=Envelope.from_settings().new_wrapped_dek(),
        monthly_llm_budget_usd=s.llm_default_monthly_budget_usd,
    )
    session.add(user)
    await session.flush()
    session.add_all([EngineState(user_id=user.id), EngineSettings(user_id=user.id)])
    await emit_event(session, user_id=user.id, type="auth.registered", message="Account created", actor=Actor.user)
    await session.commit()
    await session.refresh(user)
    set_auth_cookies(response, user)
    return user


@router.post("/login", response_model=UserOut)
async def login(body: LoginIn, response: Response, session: SessionDep) -> User:
    user = await session.scalar(select(User).where(User.email == body.email.lower()))
    ok = verify_password(user.password_hash if user else _DUMMY_HASH, body.password)
    if not user or not ok or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password")
    await emit_event(session, user_id=user.id, type="auth.login", message="Signed in", actor=Actor.user)
    await session.commit()
    set_auth_cookies(response, user)
    return user


@router.post("/refresh", response_model=UserOut)
async def refresh(request: Request, response: Response, session: SessionDep) -> User:
    token = request.cookies.get(REFRESH_COOKIE)
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")
    try:
        payload = decode_token(token, "refresh")
        user = await session.get(User, uuid.UUID(payload["sub"]))
    except (TokenError, ValueError) as e:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated") from e
    if user is None or not user.is_active or user.token_version != payload.get("ver"):
        clear_auth_cookies(response)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")
    set_auth_cookies(response, user)
    return user


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout() -> Response:
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    clear_auth_cookies(response)
    return response


@router.post("/logout-all", status_code=status.HTTP_204_NO_CONTENT)
async def logout_all(user: CurrentUser, session: SessionDep) -> Response:
    user.token_version += 1
    await emit_event(session, user_id=user.id, type="auth.logout_all", message="Signed out of all sessions",
                     actor=Actor.user)
    await session.commit()
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    clear_auth_cookies(response)
    return response
