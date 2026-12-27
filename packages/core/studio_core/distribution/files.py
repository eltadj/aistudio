"""The files of a published episode, ready for the networks (D-02, ADR 0025).

What leaves is an exact file of the release, or its horizontal version (`wide`): the whole image
on a background made of itself, never cut. Both can be played before anything is confirmed. The
thumbnail is a moment of the very file that leaves. Everything is made here, by FFmpeg: free."""

from __future__ import annotations

import asyncio
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal, get_args
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.buildgraph import BuildGraph, Node
from studio_core.config import WideConfig
from studio_core.db import models
from studio_core.distribution.base import FileFacts
from studio_core.errors import ConfigError, InvalidInput, InvalidStateTransition, NotFound
from studio_core.logging import get_logger
from studio_core.media import MediaTools
from studio_core.post.render import frame_of
from studio_core.production.script import episode_row
from studio_core.production.state import BuildState

if TYPE_CHECKING:
    from studio_core.deps import StudioDeps

log = get_logger("distribution.files")
VideoKey = Literal["direct", "close", "moment", "clean", "wide"]
VIDEOS: tuple[VideoKey, ...] = get_args(VideoKey)
# As the creator reads them; the first four are the names of the export.
LABELS: dict[VideoKey, str] = {
    "direct": "Ouverture directe",
    "close": "Autre cadrage",
    "moment": "Moment fort",
    "clean": "Sans sous-titres",
    "wide": "Version 16:9",
}
_CONTAINERS = {"video/mp4": "mp4", "video/quicktime": "mov"}


@dataclass(frozen=True)
class SentFile:
    """A video of the episode. `asset` None: it can be made and is not yet (the 16:9 version)."""

    key: VideoKey
    asset: models.Asset | None

    @property
    def label(self) -> str:
        return LABELS[self.key]


def facts(asset: models.Asset) -> FileFacts:
    """What the studio read in this file when it stored it."""
    if not (asset.duration_ms and asset.width and asset.height):
        raise InvalidInput("the studio could not read this video", field="file_key")
    media = asset.meta.get("media") or {}
    heard = media.get("audio")
    return FileFacts(
        sha256=asset.sha256,
        bytes=asset.bytes,
        seconds=asset.duration_ms / 1000,
        width=asset.width,
        height=asset.height,
        container=_CONTAINERS.get(asset.mime, asset.mime),
        video_codec=media.get("video_codec"),
        audio_codec=heard.get("codec") if isinstance(heard, dict) else None,
    )


def wide_node(video_sha256: str, config: WideConfig) -> Node:
    return Node("wide", {"video": video_sha256, **config.model_dump()})


async def widen(media: MediaTools, config: WideConfig, src: Path, dst: Path) -> Path:
    """`src` whole in the middle of a horizontal image, on itself: larger, blurred, darker."""
    width, height = frame_of(config.aspect, config.short_side)
    # Blurred small, then enlarged: the same look for a tenth of the work.
    small_w, small_h = width // 8 * 2, height // 8 * 2
    tint = f"128+(val-128)*{config.dim:g}"
    graph = (
        "[0:v]split=2[far][near];"
        f"[far]scale={small_w}:{small_h}:force_original_aspect_ratio=increase:flags=area,"
        f"crop={small_w}:{small_h},gblur=sigma={config.blur / 4:g},"
        f"lutyuv=y='16+(val-16)*{config.dim:g}':u='{tint}':v='{tint}',scale={width}:{height}:flags=bicubic,setsar=1[bg];"
        f"[near]scale={width}:{height}:force_original_aspect_ratio=decrease:"
        "force_divisible_by=2:flags=lanczos,setsar=1[fg];"
        "[bg][fg]overlay=(W-w)/2:(H-h)/2,format=yuv420p[v]"
    )
    await media.ffmpeg(
        *("-i", str(src), "-filter_complex", graph, "-map", "[v]", "-map", "0:a?"),
        *("-c:v", "libx264", "-profile:v", "high", "-preset", config.preset),
        *("-crf", str(config.crf), "-maxrate", f"{config.max_kbps}k"),
        *("-bufsize", f"{config.max_kbps * 2}k", "-colorspace", "bt709"),
        *("-color_primaries", "bt709", "-color_trc", "bt709"),
        *("-c:a", "copy", "-movflags", "+faststart", str(dst)),
    )
    return dst


class EpisodeFiles:
    """The videos an episode can send. Made on demand, found again by what they are made of."""

    def __init__(self, deps: StudioDeps) -> None:
        if deps.publishers is None:
            raise ConfigError("the distribution's configuration was not given to this process")
        self.deps = deps
        self.config = deps.publishers.config.files

    async def of(self, s: AsyncSession, episode: models.Episode) -> list[SentFile]:
        """Those of its release, then the horizontal one when its film is not horizontal. None
        before the episode is published."""
        release = BuildState.read(episode).release
        if episode.status != "published" or release is None:
            return []
        found = []
        for key in VIDEOS:
            asset_id = release.files.get(key)
            if asset_id is not None:
                found.append(SentFile(key, await s.get_one(models.Asset, asset_id)))
        film = next((f.asset for f in found if f.key == "direct"), None)
        if film is not None and film.width and film.height and film.width <= film.height:
            made = await BuildGraph(s).lookup([(node := self._wide(film)).key])
            wide = made.get(node.key)
            asset = await s.get_one(models.Asset, wide) if wide else None
            found.append(SentFile("wide", asset))
        return found

    def _wide(self, film: models.Asset) -> Node:
        return wide_node(film.sha256, self.config.wide)

    async def one(self, s: AsyncSession, episode: models.Episode, key: str) -> models.Asset:
        """The file of this name, ready to leave."""
        files = await self.of(s, episode)
        if not files:
            raise InvalidStateTransition("only a published episode can be sent to the networks")
        file = next((f for f in files if f.key == key), None)
        if file is None:
            raise NotFound(f"no video {key!r} in this episode", field="file_key")
        if file.asset is None:
            raise InvalidStateTransition("the 16:9 version is not ready yet")
        return file.asset

    async def make_wide(self, episode_id: UUID) -> UUID:
        """The horizontal version of the episode; the one there is when it was made already."""
        async with self.deps.db.session() as s:
            row = await episode_row(s, episode_id)
            files = {f.key: f.asset for f in await self.of(s, row.episode)}
            if "wide" not in files:
                raise InvalidStateTransition("this episode has no 16:9 version to make")
            if (ready := files["wide"]) is not None:
                return ready.id
            film = files["direct"]
            assert film is not None  # `of` offers no wide version without it
            node, source = self._wide(film), film.storage_key
            name = f"ep{row.episode.number:02d}-16x9.mp4"
        if self.deps.media is None:
            raise ConfigError("this process has no FFmpeg")
        with tempfile.TemporaryDirectory(prefix="wide-") as tmp:
            src, dst = Path(tmp) / "film.mp4", Path(tmp) / "wide.mp4"
            await self.deps.store.download(source, src)
            await widen(self.deps.media, self.config.wide, src, dst)
            data = await asyncio.to_thread(dst.read_bytes)
        async with self.deps.db.session() as s:
            meta = {"export_of": str(episode_id), "filename": name}
            stored = await self.deps.assets(s).put(data, mime="video/mp4", meta=meta)
            await BuildGraph(s).made(node, stored.asset.id)
            log.info("distribution.wide", episode_id=str(episode_id), bytes=len(data))
            return stored.asset.id

    async def moment(self, s: AsyncSession, video: models.Asset, at_s: float) -> models.Asset:
        """The image of this video at this time, as a file of its own."""
        if self.deps.media is None:
            raise ConfigError("this process has no FFmpeg")
        length = (video.duration_ms or 0) / 1000
        if not 0 <= at_s <= length:
            raise InvalidInput("this moment is not in the video", field="thumbnail_at_s")
        with tempfile.TemporaryDirectory(prefix="moment-") as tmp:
            src, dst = Path(tmp) / "film.mp4", Path(tmp) / "moment.jpg"
            await self.deps.store.download(video.storage_key, src)
            await self.deps.media.still(src, dst, at_s=at_s, side_px=self.config.thumbnail_px)
            data = await asyncio.to_thread(dst.read_bytes)
        meta = {"moment_of": str(video.id), "at_s": round(at_s, 3)}
        return (await self.deps.assets(s).put(data, mime="image/jpeg", meta=meta)).asset
