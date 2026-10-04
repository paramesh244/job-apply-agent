"""Serves objects from LocalStorage via HMAC-signed URLs (S3 uses presigned URLs instead)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Response, status

from app.deps import CurrentUser, StorageDep
from app.storage import LocalStorage, StorageError

router = APIRouter(prefix="/files", tags=["files"])


@router.get("/{key:path}")
async def get_file(
    key: str,
    user: CurrentUser,
    storage: StorageDep,
    exp: int,
    sig: Annotated[str, Query(max_length=128)],
    dl: Annotated[str | None, Query(max_length=255)] = None,
) -> Response:
    if not isinstance(storage, LocalStorage):
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    # Signature proves the URL was issued by us; the prefix check ties it to the logged-in user.
    if not storage.verify(key, exp, sig, dl) or not key.startswith(f"users/{user.id}/"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Invalid or expired link")
    try:
        data = await storage.get(key)
    except StorageError as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND) from e
    safe_name = (dl or key.rsplit("/", 1)[-1]).replace('"', "")
    disposition = "attachment" if dl else "inline"
    return Response(
        data,
        media_type=storage.guess_type(key),
        headers={
            "Content-Disposition": f'{disposition}; filename="{safe_name}"',
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox",
            "Cache-Control": "private, max-age=300",
        },
    )
