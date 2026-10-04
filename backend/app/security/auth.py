"""Password hashing (argon2id) and JWT access/refresh tokens."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.config import get_settings

ACCESS_COOKIE = "jp_access"
REFRESH_COOKIE = "jp_refresh"
_ALG = "HS256"
_hasher = PasswordHasher()

TokenType = Literal["access", "refresh"]


class TokenError(Exception):
    pass


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def _secret() -> str:
    secret = get_settings().jwt_secret.get_secret_value()
    if len(secret) < 32:
        raise RuntimeError("JWT_SECRET must be set to at least 32 characters")
    return secret


def create_token(user_id: uuid.UUID, token_version: int, kind: TokenType) -> tuple[str, datetime]:
    s = get_settings()
    now = datetime.now(UTC)
    exp = now + (
        timedelta(minutes=s.access_token_ttl_min) if kind == "access" else timedelta(days=s.refresh_token_ttl_days)
    )
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "typ": kind,
        "ver": token_version,
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
        "jti": uuid.uuid4().hex,
    }
    return jwt.encode(payload, _secret(), algorithm=_ALG), exp


def decode_token(token: str, expected: TokenType) -> dict[str, Any]:
    try:
        payload = jwt.decode(token, _secret(), algorithms=[_ALG], options={"require": ["sub", "exp", "typ"]})
    except jwt.PyJWTError as e:
        raise TokenError(str(e)) from e
    if payload.get("typ") != expected:
        raise TokenError("wrong token type")
    return payload
