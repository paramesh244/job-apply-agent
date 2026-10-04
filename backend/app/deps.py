"""Shared FastAPI dependencies."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.llm import LLMService, get_llm
from app.models import User
from app.security.auth import ACCESS_COOKIE, TokenError, decode_token
from app.storage import Storage, get_storage

SessionDep = Annotated[AsyncSession, Depends(get_session)]
LLMDep = Annotated[LLMService, Depends(get_llm)]


def get_storage_dep() -> Storage:
    return get_storage()


StorageDep = Annotated[Storage, Depends(get_storage_dep)]

_UNAUTHORIZED = HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")


def _token_from_request(request: Request) -> str | None:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.cookies.get(ACCESS_COOKIE)


async def authenticate(request: Request, session: AsyncSession) -> User:
    token = _token_from_request(request)
    if not token:
        raise _UNAUTHORIZED
    try:
        payload = decode_token(token, "access")
        user_id = uuid.UUID(payload["sub"])
    except (TokenError, ValueError) as e:
        raise _UNAUTHORIZED from e
    user = await session.get(User, user_id)
    if user is None or not user.is_active or user.token_version != payload.get("ver"):
        raise _UNAUTHORIZED
    return user


async def current_user(request: Request, session: SessionDep) -> User:
    return await authenticate(request, session)


CurrentUser = Annotated[User, Depends(current_user)]


def require_tos(user: CurrentUser) -> User:
    if user.tos_ack_at is None:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Acknowledge the platform Terms-of-Service warning before enabling automation.",
        )
    return user
