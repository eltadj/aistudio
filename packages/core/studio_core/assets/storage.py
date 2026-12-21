"""Object storage behind the S3 API: Cloudflare R2 in production, MinIO locally.

The bucket is never public. Clients read and write through presigned URLs that the API
hands out (docs/plan.md, sections 4 and 19). boto3 is synchronous, so every network call
runs in a worker thread.
"""

from __future__ import annotations

import asyncio
import hashlib
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from studio_core.errors import StorageError

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

    from studio_core.settings import Settings

CHUNK_BYTES = 8 * 1024 * 1024
_MISSING = {"404", "NoSuchKey", "NotFound"}


@dataclass(frozen=True, slots=True)
class PresignedUpload:
    """What a client needs to send one file: every header listed is signed and required."""

    url: str
    method: str
    headers: dict[str, str]
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class ObjectInfo:
    key: str
    size: int
    content_type: str
    metadata: dict[str, str] = field(default_factory=dict)


class ObjectStore(Protocol):
    bucket: str

    async def presign_put(
        self, key: str, *, content_type: str, metadata: dict[str, str], ttl_s: int
    ) -> PresignedUpload: ...

    async def presign_get(self, key: str, *, ttl_s: int, filename: str | None = None) -> str:
        """`filename`: served as an attachment under that name (a download, ST-18)."""
        ...

    async def head(self, key: str) -> ObjectInfo | None: ...

    async def sha256(self, key: str) -> tuple[str, int]:
        """Hex SHA-256 and size of the stored bytes, streamed."""
        ...

    async def put_bytes(
        self, key: str, data: bytes, *, content_type: str, metadata: dict[str, str] | None = None
    ) -> None: ...

    async def get_bytes(self, key: str) -> bytes: ...

    async def download(self, key: str, path: Path) -> None:
        """Write the object to a local file (multipart for large objects)."""
        ...

    async def copy(
        self, src: str, dst: str, *, content_type: str, metadata: dict[str, str] | None = None
    ) -> None: ...

    async def delete(self, key: str) -> None: ...


def _is_missing(exc: ClientError) -> bool:
    return str(exc.response.get("Error", {}).get("Code", "")) in _MISSING


class S3ObjectStore:
    def __init__(
        self,
        *,
        bucket: str,
        access_key_id: str,
        secret_access_key: str,
        endpoint_url: str | None = None,
        region: str = "auto",
    ) -> None:
        self.bucket = bucket
        self._client: S3Client = boto3.client(
            "s3",
            endpoint_url=endpoint_url or None,
            aws_access_key_id=access_key_id,
            aws_secret_access_key=secret_access_key,
            region_name=region,
            config=Config(
                signature_version="s3v4",
                # MinIO on localhost has no virtual-host buckets; R2 accepts both styles.
                s3={"addressing_style": "path" if endpoint_url else "auto"},
                # Default CRC checksums are not supported by every S3-compatible store.
                request_checksum_calculation="when_required",
                response_checksum_validation="when_required",
                retries={"max_attempts": 3, "mode": "standard"},
            ),
        )

    @classmethod
    def from_settings(cls, settings: Settings) -> S3ObjectStore:
        return cls(
            bucket=settings.s3_bucket,
            access_key_id=settings.s3_access_key_id,
            secret_access_key=settings.s3_secret_access_key.get_secret_value(),
            endpoint_url=settings.s3_endpoint_url,
            region=settings.s3_region,
        )

    async def _run(self, op: str, key: str, fn: Any, *args: Any, **kwargs: Any) -> Any:
        try:
            return await asyncio.to_thread(fn, *args, **kwargs)
        except ClientError as exc:
            raise StorageError(f"{op} {key}: {exc}", key=key) from exc
        except BotoCoreError as exc:
            raise StorageError(f"{op} {key}: {exc}", key=key) from exc

    async def presign_put(
        self, key: str, *, content_type: str, metadata: dict[str, str], ttl_s: int
    ) -> PresignedUpload:
        url = self._client.generate_presigned_url(
            "put_object",
            Params={
                "Bucket": self.bucket,
                "Key": key,
                "ContentType": content_type,
                "Metadata": metadata,
            },
            ExpiresIn=ttl_s,
        )
        headers = {"Content-Type": content_type}
        headers.update({f"x-amz-meta-{k}": v for k, v in metadata.items()})
        return PresignedUpload(
            url=url,
            method="PUT",
            headers=headers,
            expires_at=datetime.now(UTC) + timedelta(seconds=ttl_s),
        )

    async def presign_get(self, key: str, *, ttl_s: int, filename: str | None = None) -> str:
        params = {"Bucket": self.bucket, "Key": key}
        if filename is not None:
            params["ResponseContentDisposition"] = f'attachment; filename="{filename}"'
        return self._client.generate_presigned_url("get_object", Params=params, ExpiresIn=ttl_s)

    async def head(self, key: str) -> ObjectInfo | None:
        def run() -> ObjectInfo | None:
            try:
                res = self._client.head_object(Bucket=self.bucket, Key=key)
            except ClientError as exc:
                if _is_missing(exc):
                    return None
                raise
            return ObjectInfo(
                key=key,
                size=int(res["ContentLength"]),
                content_type=str(res.get("ContentType") or "application/octet-stream"),
                metadata={k.lower(): v for k, v in res.get("Metadata", {}).items()},
            )

        result: ObjectInfo | None = await self._run("head", key, run)
        return result

    async def sha256(self, key: str) -> tuple[str, int]:
        def run() -> tuple[str, int]:
            body = self._client.get_object(Bucket=self.bucket, Key=key)["Body"]
            digest, size = hashlib.sha256(), 0
            try:
                for chunk in body.iter_chunks(CHUNK_BYTES):
                    digest.update(chunk)
                    size += len(chunk)
            finally:
                body.close()
            return digest.hexdigest(), size

        result: tuple[str, int] = await self._run("hash", key, run)
        return result

    async def put_bytes(
        self, key: str, data: bytes, *, content_type: str, metadata: dict[str, str] | None = None
    ) -> None:
        await self._run(
            "put",
            key,
            self._client.put_object,
            Bucket=self.bucket,
            Key=key,
            Body=data,
            ContentType=content_type,
            Metadata=metadata or {},
        )

    async def get_bytes(self, key: str) -> bytes:
        def run() -> bytes:
            body = self._client.get_object(Bucket=self.bucket, Key=key)["Body"]
            try:
                return body.read()
            finally:
                body.close()

        result: bytes = await self._run("get", key, run)
        return result

    async def download(self, key: str, path: Path) -> None:
        await self._run("download", key, self._client.download_file, self.bucket, key, str(path))

    async def copy(
        self, src: str, dst: str, *, content_type: str, metadata: dict[str, str] | None = None
    ) -> None:
        await self._run(
            "copy",
            src,
            self._client.copy_object,
            Bucket=self.bucket,
            Key=dst,
            CopySource={"Bucket": self.bucket, "Key": src},
            MetadataDirective="REPLACE",
            ContentType=content_type,
            Metadata=metadata or {},
        )

    async def delete(self, key: str) -> None:
        await self._run("delete", key, self._client.delete_object, Bucket=self.bucket, Key=key)
