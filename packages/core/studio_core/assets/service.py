"""Content-addressed assets (docs/plan.md, principle P4 and section 7).

An asset is identified by the SHA-256 of its bytes and stored once, under
`cas/sha256/ab/cd/<sha256>.<ext>`. Two ways in:

- `begin_upload` + `complete_upload`: the console sends the bytes straight to the bucket
  with a presigned PUT, under a staging key; finalising hashes what actually arrived,
  compares it with the declared hash, then copies it to its content address.
- `put`: server-side ingestion (provider outputs, hard rule 6).

Either way the same bytes give the same asset: `assets.sha256` is unique and the insert
is `ON CONFLICT DO NOTHING`.
"""

from __future__ import annotations

import hashlib
import mimetypes
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, cast, get_args

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.assets.storage import ObjectStore, PresignedUpload
from studio_core.config import AssetsConfig
from studio_core.db import models
from studio_core.errors import InvalidInput, NotFound
from studio_core.logging import get_logger

AssetKind = Literal["image", "video", "audio", "mesh", "splat", "text", "json", "timeline"]
ASSET_KINDS: tuple[str, ...] = get_args(AssetKind)  # same order as models.ASSET_KINDS

STAGING_PREFIX = "uploads/"
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
MIME_RE = re.compile(r"^[a-z0-9][a-z0-9!#$&^_.+-]*/[a-z0-9][a-z0-9!#$&^_.+-]*$")

_KIND_BY_MIME: dict[str, AssetKind] = {
    "application/json": "json",
    "model/gltf-binary": "mesh",
    "model/gltf+json": "mesh",
    "model/obj": "mesh",
    "model/stl": "mesh",
}
_KIND_BY_TYPE: dict[str, AssetKind] = {
    "image": "image",
    "video": "video",
    "audio": "audio",
    "text": "text",
}
_EXTENSIONS = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
    "video/mp4": "mp4",
    "video/quicktime": "mov",
    "video/webm": "webm",
    "audio/mpeg": "mp3",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "model/gltf-binary": "glb",
    "model/gltf+json": "gltf",
    "application/json": "json",
    "text/plain": "txt",
}

log = get_logger("assets")


def normalize_mime(mime: str) -> str:
    """`Image/PNG; charset=x` → `image/png`; raise `InvalidInput` if it is not a MIME type."""
    value = mime.split(";", 1)[0].strip().lower()
    if not MIME_RE.match(value):
        raise InvalidInput(f"invalid MIME type {mime!r}", field="mime")
    return value


def infer_kind(mime: str, kind: str | None = None) -> AssetKind:
    """Explicit kind if given (checked), else derived from the MIME type."""
    if kind is not None:
        if kind not in ASSET_KINDS:
            raise InvalidInput(f"unknown asset kind {kind!r}", field="kind", allowed=ASSET_KINDS)
        return cast(AssetKind, kind)
    if mime in _KIND_BY_MIME:
        return _KIND_BY_MIME[mime]
    if (by_type := _KIND_BY_TYPE.get(mime.split("/", 1)[0])) is not None:
        return by_type
    raise InvalidInput(
        f"cannot infer the asset kind of {mime!r}: pass kind explicitly",
        field="kind",
        allowed=ASSET_KINDS,
    )


def extension(mime: str) -> str:
    if mime in _EXTENSIONS:
        return _EXTENSIONS[mime]
    guessed = mimetypes.guess_extension(mime, strict=False)
    return guessed.lstrip(".") if guessed else "bin"


def storage_key(sha256: str, mime: str) -> str:
    return f"cas/sha256/{sha256[:2]}/{sha256[2:4]}/{sha256}.{extension(mime)}"


def staging_key(upload_id: uuid.UUID) -> str:
    return f"{STAGING_PREFIX}{upload_id}"


def check_sha256(value: str) -> str:
    value = value.strip().lower()
    if not SHA256_RE.match(value):
        raise InvalidInput("sha256 must be 64 lowercase hex characters", field="sha256")
    return value


@dataclass(frozen=True, slots=True)
class UploadTicket:
    """Either the asset already exists (no upload needed) or where to send the bytes."""

    asset: models.Asset | None
    upload_id: uuid.UUID | None
    upload: PresignedUpload | None

    @property
    def deduplicated(self) -> bool:
        return self.asset is not None


@dataclass(frozen=True, slots=True)
class StoredAsset:
    asset: models.Asset
    created: bool


class AssetService:
    def __init__(
        self,
        session: AsyncSession,
        store: ObjectStore,
        config: AssetsConfig,
        *,
        presign_ttl_s: int,
    ) -> None:
        self.session = session
        self.store = store
        self.config = config
        self.presign_ttl_s = presign_ttl_s

    # ------------------------------------------------------------------ lookups
    async def get(self, asset_id: uuid.UUID) -> models.Asset:
        asset = await self.session.get(models.Asset, asset_id)
        if asset is None:
            raise NotFound(f"asset {asset_id} not found", asset_id=str(asset_id))
        return asset

    async def by_sha256(self, sha256: str) -> models.Asset | None:
        stmt = select(models.Asset).where(models.Asset.sha256 == sha256)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def read_url(
        self, asset_id: uuid.UUID, *, ttl_s: int | None = None
    ) -> tuple[str, datetime]:
        asset = await self.get(asset_id)
        ttl = ttl_s or self.presign_ttl_s
        url = await self.store.presign_get(asset.storage_key, ttl_s=ttl)
        return url, datetime.now(UTC) + timedelta(seconds=ttl)

    # ------------------------------------------------------------------ presigned upload
    def _check_size(self, size: int) -> None:
        if size <= 0:
            raise InvalidInput("an asset cannot be empty", field="bytes")
        if size > self.config.max_upload_bytes:
            raise InvalidInput(
                f"{size} bytes is over the {self.config.max_upload_bytes}-byte upload limit",
                field="bytes",
                max_bytes=self.config.max_upload_bytes,
            )

    async def begin_upload(
        self, *, sha256: str, mime: str, size: int, kind: str | None = None
    ) -> UploadTicket:
        """Presigned PUT for a file the client has hashed; nothing to send if it is known."""
        sha256 = check_sha256(sha256)
        mime = normalize_mime(mime)
        asset_kind = infer_kind(mime, kind)
        self._check_size(size)
        if (existing := await self.by_sha256(sha256)) is not None:
            log.info("asset.upload_deduplicated", asset_id=str(existing.id), sha256=sha256)
            return UploadTicket(asset=existing, upload_id=None, upload=None)
        upload_id = uuid.uuid4()
        presigned = await self.store.presign_put(
            staging_key(upload_id),
            content_type=mime,
            # Signed into the URL: the client cannot change them, so finalising trusts them.
            metadata={"sha256": sha256, "kind": asset_kind, "bytes": str(size)},
            ttl_s=self.presign_ttl_s,
        )
        log.info("asset.upload_started", upload_id=str(upload_id), sha256=sha256, bytes=size)
        return UploadTicket(asset=None, upload_id=upload_id, upload=presigned)

    async def complete_upload(self, upload_id: uuid.UUID) -> StoredAsset:
        """Hash what arrived, compare with the declared hash, store it at its address."""
        key = staging_key(upload_id)
        info = await self.store.head(key)
        if info is None:
            raise NotFound(
                f"upload {upload_id} not found: not sent yet, expired or already completed",
                upload_id=str(upload_id),
            )
        expected = info.metadata.get("sha256", "")
        declared = info.metadata.get("bytes")
        mime = normalize_mime(info.content_type)
        kind = infer_kind(mime, info.metadata.get("kind"))
        if info.size > self.config.max_upload_bytes or (
            declared is not None and declared != str(info.size)
        ):
            await self.store.delete(key)
            raise InvalidInput(
                f"upload {upload_id} is {info.size} bytes, {declared} were declared",
                upload_id=str(upload_id),
                declared_bytes=declared,
                actual_bytes=info.size,
            )
        actual, size = await self.store.sha256(key)
        if actual != expected:
            await self.store.delete(key)
            log.warning("asset.upload_hash_mismatch", upload_id=str(upload_id), expected=expected)
            raise InvalidInput(
                "uploaded bytes do not match the declared sha256",
                upload_id=str(upload_id),
                expected_sha256=expected,
                actual_sha256=actual,
            )
        if (existing := await self.by_sha256(actual)) is not None:
            await self.store.delete(key)
            log.info("asset.upload_deduplicated", asset_id=str(existing.id), sha256=actual)
            return StoredAsset(existing, created=False)
        final = storage_key(actual, mime)
        await self.store.copy(key, final, content_type=mime, metadata={"sha256": actual})
        stored = await self._insert(sha256=actual, kind=kind, mime=mime, size=size, key=final)
        await self.store.delete(key)
        return stored

    # ------------------------------------------------------------------ server-side ingestion
    async def put(
        self,
        data: bytes,
        *,
        mime: str,
        kind: str | None = None,
        meta: dict[str, Any] | None = None,
    ) -> StoredAsset:
        mime = normalize_mime(mime)
        asset_kind = infer_kind(mime, kind)
        if not data:
            raise InvalidInput("an asset cannot be empty", field="data")
        sha256 = hashlib.sha256(data).hexdigest()
        if (existing := await self.by_sha256(sha256)) is not None:
            return StoredAsset(existing, created=False)
        key = storage_key(sha256, mime)
        # Object first, row second: a row never points at a missing object.
        await self.store.put_bytes(key, data, content_type=mime, metadata={"sha256": sha256})
        return await self._insert(
            sha256=sha256, kind=asset_kind, mime=mime, size=len(data), key=key, meta=meta
        )

    async def _insert(
        self,
        *,
        sha256: str,
        kind: str,
        mime: str,
        size: int,
        key: str,
        meta: dict[str, Any] | None = None,
    ) -> StoredAsset:
        stmt = (
            insert(models.Asset)
            .values(
                sha256=sha256, kind=kind, mime=mime, bytes=size, storage_key=key, meta=meta or {}
            )
            .on_conflict_do_nothing(index_elements=[models.Asset.sha256])
            .returning(models.Asset.id)
        )
        new_id = (await self.session.execute(stmt)).scalar_one_or_none()
        if new_id is None:  # stored concurrently by another request
            existing = await self.by_sha256(sha256)
            assert existing is not None
            return StoredAsset(existing, created=False)
        asset = await self.get(new_id)
        log.info("asset.stored", asset_id=str(asset.id), sha256=sha256, kind=kind, bytes=size)
        return StoredAsset(asset, created=True)
