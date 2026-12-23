"""What the studio reads in a clip once it is stored (docs/plan.md 15; tickets M5-02, M8-03).

    stored -> perceiving    committed first, then nothing is held while a service works
    put back together       a repair that made a part of the clip only (`Recipe`)
    the words said          when the clip has lines: their times make the subtitles
    everything checked      `quality.py`: a report, its defects and how sure the studio is
    perceiving -> …         its last image is kept, and somebody (or the checks) decides

A service that fails never blocks a clip: what it would have said is missing, that is all.
"""

from __future__ import annotations

import asyncio
import tempfile
from collections.abc import Sequence
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.assets import ObjectStore
from studio_core.buildgraph import BuildGraph, Graph, Node
from studio_core.db import models
from studio_core.errors import ConfigError, StudioError
from studio_core.ir.generation import GenerationUnitIR
from studio_core.logging import get_logger
from studio_core.perception.speech import Transcriber, Word, dump_words, load_words
from studio_core.post.render import Renderer
from studio_core.production.recipe import Recipe

if TYPE_CHECKING:
    from studio_core.deps import StudioDeps
    from studio_core.production.takes import ToPerceive

log = get_logger("production.perceive")


def has_lines(unit_ir: dict[str, object] | GenerationUnitIR) -> bool:
    unit = GenerationUnitIR.model_validate(unit_ir) if isinstance(unit_ir, dict) else unit_ir
    return any(shot.dialogue for shot in unit.shots)


def price_of_hearing(transcriber: Transcriber | None, unit: GenerationUnitIR) -> Decimal:
    """What writing down the lines of a clip costs: a part of the price of the clip."""
    if transcriber is None or not has_lines(unit):
        return Decimal(0)
    return transcriber.price(unit.duration_s)


def transcript_node(video_sha256: str, transcriber: Transcriber) -> Node:
    """The words of a clip. The request is written before it is sent, with the file named by its
    content: the address it is given is signed and only lives for a while."""
    request = transcriber.request(f"sha256:{video_sha256}")
    return Node("transcript", {"video": video_sha256, "request": request})


async def words_of(
    session: AsyncSession, store: ObjectStore, videos: Sequence[str]
) -> dict[str, list[Word]]:
    """The words known of these clips, by the sha256 of the clip, whoever wrote them down."""
    known = await BuildGraph(session).transcripts(videos)
    a = models.Asset
    keys = {
        row.id: row.storage_key
        for row in await session.scalars(select(a).where(a.id.in_(list(known.values()))))
    }
    return {
        video: load_words(await store.get_bytes(keys[asset_id]))
        for video, asset_id in known.items()
    }


class Perception:
    def __init__(self, deps: StudioDeps) -> None:
        self.deps = deps

    async def take(self, take_id: UUID) -> str:
        """Everything read from a take, then its state."""
        async with self.deps.db.session() as s:
            found = await self.deps.takes(s).perceiving(take_id)
        if isinstance(found, str):
            return found  # an earlier attempt went further
        if found.recipe is not None:
            found = await self.assemble(found, found.recipe)
        words = await self.listen(found)
        report = None if self.deps.qc is None else await self.deps.quality().check(found, words)
        async with self.deps.db.session() as s:
            return await self.deps.takes(s).perceived(take_id, report)

    async def assemble(self, found: ToPerceive, recipe: Recipe) -> ToPerceive:
        """The whole clip, from what the repair made and the clip it repairs."""
        media, production = self.deps.media, self.deps.production
        if media is None or production is None:
            raise ConfigError("a repaired clip needs FFmpeg")
        renderer = Renderer(media, production.post)
        with tempfile.TemporaryDirectory(prefix="repair-") as tmp:
            made, source, dst = (Path(tmp) / name for name in ("made", "source", "clip.mp4"))
            async with self.deps.db.session() as s:
                before = await self.deps.assets(s).get(recipe.source)
            await self.deps.store.download(found.clip.storage_key, made)
            await self.deps.store.download(before.storage_key, source)
            await recipe.make(renderer, made=made, source=source, dst=dst)
            data = await asyncio.to_thread(dst.read_bytes)
        async with self.deps.db.session() as s:
            stored = await self.deps.assets(s).put(
                data, mime="video/mp4", meta={"repaired_from": str(before.id)}
            )
            clip = await self.deps.takes(s).assembled(found.take_id, stored.asset.id)
        log.info("take.assembled", take_id=str(found.take_id), kind=recipe.kind)
        return replace(found, clip=clip, recipe=None)

    async def listen(self, found: ToPerceive) -> list[Word] | None:
        """Writes down what is said in the clip, once. None: nobody can say."""
        transcriber, media = self.deps.transcriber, self.deps.media
        clip = found.clip
        if transcriber is None or media is None or not has_lines(found.unit):
            return None
        node = transcript_node(clip.sha256, transcriber)
        async with self.deps.db.session() as s:
            graph = BuildGraph(s)
            if known := (await graph.lookup([node.key])).get(node.key):
                asset = await self.deps.assets(s).get(known)
                return load_words(await self.deps.store.get_bytes(asset.storage_key))
            await graph.record(Graph.of([node]))
        try:
            words = await self._words(found, transcriber)
        except StudioError as exc:
            log.warning("take.not_heard", take_id=str(found.take_id), code=exc.code, why=exc.detail)
            return None
        async with self.deps.db.session() as s:
            stored = await self.deps.assets(s).put(
                dump_words(words), mime="application/json", meta={"transcript_of": str(clip.id)}
            )
            await BuildGraph(s).made(node, stored.asset.id)
        log.info("take.heard", take_id=str(found.take_id), words=len(words))
        return words

    async def _words(self, found: ToPerceive, transcriber: Transcriber) -> list[Word]:
        media, clip = self.deps.media, found.clip
        assert media is not None
        with tempfile.TemporaryDirectory(prefix="listen-") as tmp:
            source, sound = Path(tmp) / "clip.mp4", Path(tmp) / "sound.m4a"
            await self.deps.store.download(clip.storage_key, source)
            if not (await media.probe(source)).has_audio:
                return []
            await media.transcode_audio(source, sound)
            async with self.deps.db.session() as s:
                stored = await self.deps.assets(s).put(
                    sound.read_bytes(),
                    mime="audio/mp4",
                    meta={"sound_of": str(clip.id)},
                    analyze=False,
                )
                key = stored.asset.storage_key
            url = await self.deps.store.presign_get(key, ttl_s=self.deps.presign_ttl_s)
            seconds = (clip.duration_ms or 0) / 1000 or found.unit.duration_s
            async with self.deps.guard.spend(
                provider=transcriber.provider,
                usd=transcriber.price(seconds),
                units=round(seconds / 60, 4),
                unit="minutes",
                episode_id=found.episode_id,
                take_id=found.take_id,
            ) as call:
                heard = await transcriber.words(sound, transcriber.request(url))
                call.provider_request_id = heard.request_id
                return heard.words


__all__ = ["Perception", "has_lines", "price_of_hearing", "words_of"]
