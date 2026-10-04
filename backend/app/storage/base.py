from __future__ import annotations

import re
import uuid
from typing import Protocol

_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9/_\-.]{0,500}$")


class StorageError(Exception):
    pass


def validate_key(key: str) -> str:
    if not _KEY_RE.match(key) or ".." in key or "//" in key:
        raise StorageError(f"invalid storage key: {key!r}")
    return key


def user_key(user_id: uuid.UUID | str, *parts: str) -> str:
    """All user objects live under users/<id>/... so ownership is visible from the key."""
    return validate_key("/".join(["users", str(user_id), *parts]))


class Storage(Protocol):
    async def put(self, key: str, data: bytes, content_type: str) -> None: ...
    async def get(self, key: str) -> bytes: ...
    async def delete(self, key: str) -> None: ...
    async def exists(self, key: str) -> bool: ...
    async def url(self, key: str, *, expires_s: int = 900, download_name: str | None = None) -> str: ...
