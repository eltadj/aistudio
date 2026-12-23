"""Content-addressed assets (docs/plan.md, principle P4 and section 7).

An asset is identified by the SHA-256 of its bytes and stored once, under
`cas/sha256/ab/cd/<sha256>.<ext>`. Two ways in:

- `begin_upload` + `complete_upload`: the console sends the bytes straight to the bucket
  with a presigned PUT, under a staging key; finalising hashes what actually arrived,
  compares it with the declared hash, then copies it to its content address.
- `put`: server-side ingestion (provider outputs, hard rule 6).

Either way the same bytes give the same asset: `assets.sha256` is unique and the insert
is `ON CONFLICT DO NOTHING`. A new image, video or audio asset is then probed (width,
height, duration, fps) and pictures get a JPEG thumbnail, itself an asset, referenced by
`meta.thumbnail_asset_id`. A file FFmpeg cannot read is kept, with `meta.media_error`.
"""

from __future__ import annotations

import asyncio
import hashlib
import mimetypes
import re
import tempfile
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, cast, get_args

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.assets.storage import ObjectStore, PresignedUpload
from studio_core.config import AssetsConfig
from studio_core.db import models
from studio_core.errors import InvalidInput, MediaError, NotFound
from studio_core.logging import get_logger
from studio_core.media import MediaTools

AssetKind = Literal["image", "video", "audio", "mesh", "splat", "text", "json", "timeline"]
ASSET_KINDS: tuple[str, ...] = get_args(AssetKind)  # same order as models.ASSET_KINDS

MEDIA_KINDS = frozenset({"image", "video", "audio"})
STAGING_PREFIX = "uploads/"
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
MIME_RE = re.compile(r"^[a-z0-9][a-z0-9!#$&^_.+-]*/[a-z0-9][a-z0-9!#$&^_.+-]*$")

_KIND_BY_MIME: dict[str, AssetKind] = {
    "application/json": "json",
    "application/x-otio+json": "timeline",
    "application/x-subrip": "text",
    "application/zip": "timeline",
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
    "image/gif": "gif",
    "video/mp4": "mp4",
    "video/quicktime": "mov",
    "video/webm": "webm",
    "audio/mpeg": "mp3",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/mp4": "m4a",
    "model/gltf-binary": "glb",
    "model/gltf+json": "gltf",
    "application/json": "json",
    "application/x-otio+json": "otio",
    "application/x-subrip": "srt",
    "application/zip": "zip",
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


def _sha256_file(path: Path) -> tuple[str, int]:
    digest, size = hashlib.sha256(), 0
    with path.open("rb") as f:
        while chunk := f.read(1024 * 1024):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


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
        media: MediaTools | None = None,
    ) -> None:
        """`media=None` stores files without probing them (no FFmpeg needed)."""
        self.session = session
        self.store = store
        self.config = config
        self.presign_ttl_s = presign_ttl_s
        self.media = media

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
        self, asset_id: uuid.UUID, *, ttl_s: int | None = None, download: bool = False
    ) -> tuple[str, datetime]:
        """`download`: the browser saves the file (named after its kind and hash) instead
        of showing it."""
        asset = await self.get(asset_id)
        ttl = ttl_s or self.presign_ttl_s
        filename = download_name(asset) if download else None
        url = await self.store.presign_get(asset.storage_key, ttl_s=ttl, filename=filename)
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
        with tempfile.TemporaryDirectory(prefix="asset-") as tmp:
            # One read of the bytes serves both the hash check and the media probe.
            local = Path(tmp) / f"upload.{extension(mime)}"
            await self.store.download(key, local)
            actual, size = await asyncio.to_thread(_sha256_file, local)
            if actual != expected:
                await self.store.delete(key)
                log.warning(
                    "asset.upload_hash_mismatch", upload_id=str(upload_id), expected=expected
                )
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
            if stored.created:
                await self._analyze(stored.asset, local)
            return stored

    # ------------------------------------------------------------------ server-side ingestion
    async def put(
        self,
        data: bytes,
        *,
        mime: str,
        kind: str | None = None,
        meta: dict[str, Any] | None = None,
        analyze: bool = True,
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
        stored = await self._insert(
            sha256=sha256, kind=asset_kind, mime=mime, size=len(data), key=key, meta=meta
        )
        if analyze and stored.created and self._analyzable(stored.asset):
            with tempfile.TemporaryDirectory(prefix="asset-") as tmp:
                local = Path(tmp) / f"asset.{extension(mime)}"
                await asyncio.to_thread(local.write_bytes, data)
                await self._analyze(stored.asset, local)
        return stored

    # ------------------------------------------------------------------ media analysis
    def _analyzable(self, asset: models.Asset) -> bool:
        return self.media is not None and asset.kind in MEDIA_KINDS

    async def analyze(self, asset_id: uuid.UUID) -> models.Asset:
        """Probe a stored asset again (backfill, or after a failed analysis)."""
        asset = await self.get(asset_id)
        if self._analyzable(asset):
            with tempfile.TemporaryDirectory(prefix="asset-") as tmp:
                local = Path(tmp) / f"asset.{extension(asset.mime)}"
                await self.store.download(asset.storage_key, local)
                await self._analyze(asset, local)
        return asset

    async def _analyze(self, asset: models.Asset, local: Path) -> None:
        """Record dimensions, duration and fps; make the thumbnail of a picture."""
        if self.media is None or not self._analyzable(asset):
            return
        meta = {k: v for k, v in asset.meta.items() if k not in ("media", "media_error")}
        try:
            info = await self.media.probe(local)
            asset.width, asset.height = info.width, info.height
            asset.duration_ms, asset.fps = info.duration_ms, info.fps
            meta["media"] = info.to_meta()
            if asset.kind in ("image", "video") and info.has_video:
                thumb = local.with_name("thumbnail.jpg")
                await self.media.thumbnail(local, thumb, info)
                thumb_info = await self.media.probe(thumb)
                derived = await self.put(
                    await asyncio.to_thread(thumb.read_bytes),
                    mime="image/jpeg",
                    meta={"derived": "thumbnail"},
                    analyze=False,
                )
                if derived.created:
                    derived.asset.width, derived.asset.height = thumb_info.width, thumb_info.height
                meta["thumbnail_asset_id"] = str(derived.asset.id)
        except MediaError as exc:
            meta["media_error"] = exc.detail
            log.warning("asset.media_unreadable", asset_id=str(asset.id), error=exc.detail)
        else:
            log.info(
                "asset.probed",
                asset_id=str(asset.id),
                width=asset.width,
                height=asset.height,
                duration_ms=asset.duration_ms,
                fps=str(asset.fps) if asset.fps is not None else None,
            )
        asset.meta = meta
        await self.session.flush()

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


def download_name(asset: models.Asset) -> str:
    """Its own name when it was given one ("ep14-moment-fort.mp4"), else its kind and the start
    of its hash ("image-3f2a7c19e0d8.png"). ASCII only."""
    if isinstance(name := asset.meta.get("filename"), str) and name.isascii():
        return name
    return f"{asset.kind}-{asset.sha256[:12]}.{extension(asset.mime)}"
