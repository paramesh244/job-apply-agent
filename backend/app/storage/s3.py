"""S3-compatible storage (AWS S3, MinIO, R2). boto3 is sync, so calls run in a thread."""

from __future__ import annotations

import asyncio
from typing import Any

from app.storage.base import StorageError, validate_key


class S3Storage:
    def __init__(
        self,
        bucket: str,
        *,
        endpoint_url: str | None,
        region: str,
        access_key: str | None,
        secret_key: str | None,
        public_endpoint_url: str | None = None,
    ):
        import boto3
        from botocore.config import Config

        cfg = Config(signature_version="s3v4", s3={"addressing_style": "path"})
        common: dict[str, Any] = {
            "region_name": region,
            "aws_access_key_id": access_key,
            "aws_secret_access_key": secret_key,
            "config": cfg,
        }
        self.bucket = bucket
        self._client = boto3.client("s3", endpoint_url=endpoint_url, **common)
        # Presigned URLs must use the hostname the *browser* can reach.
        self._presign = boto3.client("s3", endpoint_url=public_endpoint_url or endpoint_url, **common)

    async def ensure_bucket(self) -> None:
        def _ensure() -> None:
            existing = {b["Name"] for b in self._client.list_buckets().get("Buckets", [])}
            if self.bucket not in existing:
                self._client.create_bucket(Bucket=self.bucket)

        await asyncio.to_thread(_ensure)

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        await asyncio.to_thread(
            self._client.put_object,
            Bucket=self.bucket,
            Key=validate_key(key),
            Body=data,
            ContentType=content_type,
            ServerSideEncryption="AES256",
        )

    async def get(self, key: str) -> bytes:
        def _get() -> bytes:
            try:
                return self._client.get_object(Bucket=self.bucket, Key=validate_key(key))["Body"].read()
            except self._client.exceptions.NoSuchKey as e:
                raise StorageError(f"not found: {key}") from e

        return await asyncio.to_thread(_get)

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(self._client.delete_object, Bucket=self.bucket, Key=validate_key(key))

    async def exists(self, key: str) -> bool:
        def _head() -> bool:
            try:
                self._client.head_object(Bucket=self.bucket, Key=validate_key(key))
                return True
            except Exception:
                return False

        return await asyncio.to_thread(_head)

    async def url(self, key: str, *, expires_s: int = 900, download_name: str | None = None) -> str:
        params: dict[str, Any] = {"Bucket": self.bucket, "Key": validate_key(key)}
        if download_name:
            params["ResponseContentDisposition"] = f'attachment; filename="{download_name}"'
        return await asyncio.to_thread(
            self._presign.generate_presigned_url, "get_object", Params=params, ExpiresIn=expires_s
        )
