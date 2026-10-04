"""Local filesystem storage. URLs point at the API's /files route with an HMAC signature + expiry."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import mimetypes
import time
from pathlib import Path
from urllib.parse import quote, urlencode

from app.storage.base import StorageError, validate_key


class LocalStorage:
    def __init__(self, root: str, signing_secret: str, url_prefix: str = "/api/files"):
        self.root = Path(root).resolve()
        self._secret = signing_secret.encode()
        self.url_prefix = url_prefix

    def _path(self, key: str) -> Path:
        p = (self.root / validate_key(key)).resolve()
        if not p.is_relative_to(self.root):
            raise StorageError("path escapes storage root")
        return p

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        p = self._path(key)

        def _write() -> None:
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_suffix(p.suffix + ".tmp")
            tmp.write_bytes(data)
            tmp.replace(p)

        await asyncio.to_thread(_write)

    async def get(self, key: str) -> bytes:
        p = self._path(key)
        if not p.exists():
            raise StorageError(f"not found: {key}")
        return await asyncio.to_thread(p.read_bytes)

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(self._path(key).unlink, True)

    async def exists(self, key: str) -> bool:
        return self._path(key).exists()

    # --- signed URLs ---
    def sign(self, key: str, exp: int, download_name: str | None) -> str:
        msg = f"{key}|{exp}|{download_name or ''}".encode()
        return hmac.new(self._secret, msg, hashlib.sha256).hexdigest()

    def verify(self, key: str, exp: int, sig: str, download_name: str | None) -> bool:
        if exp < int(time.time()):
            return False
        return hmac.compare_digest(self.sign(key, exp, download_name), sig)

    async def url(self, key: str, *, expires_s: int = 900, download_name: str | None = None) -> str:
        validate_key(key)
        exp = int(time.time()) + expires_s
        params = {"exp": exp, "sig": self.sign(key, exp, download_name)}
        if download_name:
            params["dl"] = download_name
        return f"{self.url_prefix}/{quote(key)}?{urlencode(params)}"

    @staticmethod
    def guess_type(key: str) -> str:
        return mimetypes.guess_type(key)[0] or "application/octet-stream"
