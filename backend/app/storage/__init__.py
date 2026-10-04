from __future__ import annotations

from functools import lru_cache

from app.config import get_settings
from app.storage.base import Storage, StorageError, user_key, validate_key
from app.storage.local import LocalStorage
from app.storage.s3 import S3Storage


@lru_cache
def get_storage() -> Storage:
    s = get_settings()
    if s.storage_backend == "s3":
        return S3Storage(
            s.s3_bucket,
            endpoint_url=s.s3_endpoint_url,
            region=s.s3_region,
            access_key=s.s3_access_key.get_secret_value() if s.s3_access_key else None,
            secret_key=s.s3_secret_key.get_secret_value() if s.s3_secret_key else None,
            public_endpoint_url=s.s3_public_endpoint_url,
        )
    return LocalStorage(s.storage_local_root, signing_secret=s.jwt_secret.get_secret_value())


__all__ = ["LocalStorage", "S3Storage", "Storage", "StorageError", "get_storage", "user_key", "validate_key"]
