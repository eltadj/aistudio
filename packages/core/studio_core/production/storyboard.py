"""The storyboard of an episode and its animatic (docs/plan.md 12; ticket M5-07).

    plan      each shot with its key image, each line with its temporary voice: what exists,
              what is being made, what is missing and what it costs
    launch    the missing ones, or one again; they are generations of the episode
    animatic  the key images one after the other, for the time of their shot, with the lines:
              one MP4, made by FFmpeg, free

The voice of a line is the one its character has in the canon; else a ready voice, only to hear
the rhythm. Changing a line, a reference or a voice changes the key of what is made from it:
nothing else is made again.
"""

from __future__ import annotations

import tempfile
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.buildgraph import BuildGraph, Node, cache_key, request_inputs
from studio_core.db import models
from studio_core.errors import ConfigError, InvalidInput, InvalidStateTransition, NotFound
from studio_core.ir.lab import GenerationSpec
from studio_core.ir.shot import ShotIR
from studio_core.ir.story import DialogueLine
from studio_core.lab.generations import Priced
from studio_core.lab.image_model import ImageChoice, kept_manner
from studio_core.lab.jobs import ACTIVE_STATUSES, announce
from studio_core.lab.voices import VoiceRef
from studio_core.logging import get_logger
from studio_core.production.compile import Still
from studio_core.production.pictures import LINE, STORYBOARD, Made, key_images, marked, spoken
from studio_core.production.script import EpisodeRow, episode_row, story_of
from studio_core.production.state import BuildState

if TYPE_CHECKING:
    from studio_core.deps import StudioDeps

log = get_logger("production.storyboard")


@dataclass(frozen=True)
class Sound:
    """A line as it is said for now."""

    line: DialogueLine
    speaker: str
    temporary: bool  # a ready voice, for want of the character's own
    key: str = ""
    spec: GenerationSpec | None = None  # none: no model speaks here
    made: Made | None = None
    job: models.Generation | None = None  # the last one asked for with this key


@dataclass(frozen=True)
class Card:
    """A shot of the storyboard."""

    still: Still
    made: Made | None
    job: models.Generation | None  # the last one asked for with this key
    sounds: list[Sound] = field(default_factory=list)

    @property
    def shot(self) -> ShotIR:
        return self.still.shot

    @property
    def fresh(self) -> bool:
        """The image shown is the one of the shot as it is now, whichever model drew it."""
        return self.made is not None and self.made.key in self.still.keys


@dataclass(frozen=True)
class Storyboard:
    cards: list[Card]

    @property
    def drawn(self) -> bool:
        return bool(self.cards) and all(c.made is not None for c in self.cards)

    @property
    def heard(self) -> bool:
        """Nothing is left to say: a line no model can say, or that failed, stays silent."""
        return all(
            s.made is not None or s.spec is None or (s.job is not None and not _busy(s.job))
            for c in self.cards
            for s in c.sounds
        )

    def jobs(self) -> list[models.Generation]:
        """What is asked for and not there yet."""
        rows = [c.job for c in self.cards] + [s.job for c in self.cards for s in c.sounds]
        return [j for j in rows if j is not None and _busy(j)]


@dataclass(frozen=True)
class Wanted:
    """A picture or a sound to make."""

    kind: str
    key: str
    label: str
    shot_id: UUID
    cell: str
    priced: Priced
    instruction: str = ""


def _busy(job: models.Generation) -> bool:
    return job.status in ACTIVE_STATUSES


def frame_size(aspect: str, short_side: int) -> tuple[int, int]:
    """The even width and height of this shape."""
    w, h = (int(n) for n in aspect.split(":"))
    long_side = round(short_side * max(w, h) / min(w, h) / 2) * 2
    return (long_side, short_side) if w > h else (short_side, long_side)


class StoryboardService:
    def __init__(self, session: AsyncSession, deps: StudioDeps) -> None:
        if deps.production is None or deps.voices is None:
            raise ConfigError("the production's configuration was not given to this process")
        self.session = session
        self.deps = deps
        self.config = deps.production.storyboard
        self.voices = deps.voice_studio(session)
        self.generations = deps.generations(session)
        self.compiler = deps.compiler(session)
        self.graph = BuildGraph(session)

    # ------------------------------------------------------------------ what there is
    async def plan(self, episode_id: UUID) -> Storyboard:
        row = await episode_row(self.session, episode_id)
        drawn = await marked(self.session, episode_id, STORYBOARD)
        stills = await self.compiler.stills(episode_id, self._drawn_with(drawn))
        images = await key_images(
            self.session,
            row.episode,
            {s.row.id: s.key for s in stills},
            {s.row.id: s.keys for s in stills},
        )
        last: dict[str, models.Generation] = {}
        for g in [*drawn, *await marked(self.session, episode_id, LINE)]:  # newest first
            last.setdefault(str((g.sheet or {}).get("key", "")), g)
        lines = await self.sounds(row, [line for x in stills for line in x.shot.dialogue])
        said = await spoken(self.session, episode_id, [s.key for s in lines.values() if s.key])
        cards = []
        for still in stills:
            sounds = []
            for line in still.shot.dialogue:
                sound = lines[line.line_id]
                sounds.append(
                    Sound(
                        line=line,
                        speaker=sound.speaker,
                        temporary=sound.temporary,
                        key=sound.key,
                        spec=sound.spec,
                        made=said.get(sound.key),
                        job=last.get(sound.key),
                    )
                )
            cards.append(
                Card(
                    still=still,
                    made=images.get(still.row.id),
                    job=max(
                        (last[k] for k in still.keys if k in last),
                        key=lambda g: (g.created_at, g.id),
                        default=None,
                    ),
                    sounds=sounds,
                )
            )
        return Storyboard(cards)

    def _drawn_with(self, drawn: Sequence[models.Generation]) -> dict[UUID, list[ImageChoice]]:
        """The models each shot was asked of, working as they did then."""
        found: dict[UUID, list[ImageChoice]] = {}
        for g in drawn:
            if g.shot_id is None or g.backend_id not in self.deps.backends.registry:
                continue  # a model that left the catalogue
            caps = self.deps.backends.registry.get(g.backend_id)
            choice = ImageChoice(caps, kept_manner(caps, g.spec.get("params") or {}))
            known = found.setdefault(g.shot_id, [])
            if all((c.backend_id, c.manner) != (choice.backend_id, choice.manner) for c in known):
                known.append(choice)
        return found

    async def sounds(self, row: EpisodeRow, lines: Sequence[DialogueLine]) -> dict[str, Sound]:
        """How each line is said, by line id."""
        speakers = list(dict.fromkeys(line.speaker.entity_id for line in lines))
        e = models.Entity
        names = {
            r.id: r.name for r in await self.session.scalars(select(e).where(e.id.in_(speakers)))
        }
        own = {
            v.entity.id: VoiceRef(asset_id=v.asset.id)
            for v in await self.voices.of_universe(row.universe.id)
            if v.speaks
        }
        ready = self._ready()
        temporary = [i for i in speakers if i not in own]
        voices = own | (
            {i: ready[n % len(ready)] for n, i in enumerate(temporary)} if ready else {}
        )
        found = {}
        for line in lines:
            who = line.speaker.entity_id
            voice = voices.get(who)
            spec = None if voice is None else await self.voices.spec(voice, line.text)
            model = "" if spec is None else spec.backend_id
            found[line.line_id] = Sound(
                line=line,
                speaker=names.get(who, line.speaker.slug),
                temporary=who not in own,
                key="" if spec is None else cache_key("audio", request_inputs(spec, model)),
                spec=spec,
            )
        return found

    def _ready(self) -> list[VoiceRef]:
        """The voices of `temp_voices` a model of the studio speaks with, else any it has."""
        library = {v.voice.id: v.backend_id for v in reversed(self.voices.library())}
        names = [n for n in self.config.temp_voices if n in library] or list(library)[:6]
        return [VoiceRef(backend_id=library[n], voice_id=n) for n in names]

    # ------------------------------------------------------------------ making
    async def wanted(
        self,
        board: Storyboard,
        shots: Sequence[UUID] | None = None,
        *,
        instruction: str = "",
        never_asked: bool = False,
        only_ready: bool = False,
    ) -> list[Wanted]:
        """What a launch would make. Without `shots`: whatever is missing. With them: their
        images again, whatever they show now, and the lines they lack."""
        if shots is not None:
            known = {c.still.row.id for c in board.cards}
            if unknown := [s for s in shots if s not in known]:
                raise NotFound(f"shot {unknown[0]} is not in this episode")
        out: list[Wanted] = []
        for n, card in enumerate(board.cards, start=1):
            if shots is not None and card.still.row.id not in shots:
                continue
            busy = card.job is not None and (never_asked or _busy(card.job))
            if not busy and (shots is not None or card.made is None):
                if card.still.plan.blocking and only_ready:
                    continue
                if card.still.plan.blocking:
                    raise InvalidInput(
                        f"Une référence manque au plan {n} : corrigez ses références",
                        field="references",
                        shot_id=str(card.still.row.id),
                    )
                out.append(
                    Wanted(
                        kind=STORYBOARD,
                        key=card.still.key,
                        label="Storyboard",
                        shot_id=card.still.row.id,
                        cell=f"Plan {n}",
                        priced=await self.generations.price(
                            self.compiler.asked(card.still.spec, instruction)
                        ),
                        instruction=" ".join(instruction.split()),
                    )
                )
            for sound in card.sounds:
                if sound.spec is None or sound.made is not None:
                    continue
                if sound.job is not None and (never_asked or _busy(sound.job)):
                    continue
                if any(w.key == sound.key for w in out):
                    continue  # the same words by the same voice: said once
                out.append(
                    Wanted(
                        kind=LINE,
                        key=sound.key,
                        label="Voix provisoires",
                        shot_id=card.still.row.id,
                        cell=sound.speaker,
                        priced=await self.generations.price(sound.spec),
                    )
                )
        return out

    async def launch(
        self, episode_id: UUID, wanted: Sequence[Wanted], *, by: str
    ) -> list[models.Generation]:
        """One generation each, waiting for its turn in the workflow of the episode."""
        row = await episode_row(self.session, episode_id, lock=True)
        state = BuildState.read(row.episode)
        made = []
        for item in wanted:
            if item.kind == STORYBOARD:
                state.images.pop(str(item.shot_id), None)  # the new one is what is shown
            made.append(
                await self.generations.create_in_episode(
                    row.episode,
                    row.universe.id,
                    item.priced,
                    created_by=by,
                    shot_id=item.shot_id,
                    instruction=item.instruction,
                    sheet={
                        "set": item.kind,
                        "label": item.label,
                        "key": item.key,
                        "cells": [{"key": item.cell, "label": item.cell, "attrs": {}}],
                    },
                )
            )
        state.done("storyboard")
        state.write(row.episode)
        await self.session.flush()
        await announce(self.session, made)
        log.info("storyboard.launched", episode_id=str(episode_id), jobs=len(made), by=by)
        return made

    async def choose(self, episode_id: UUID, shot_id: UUID, asset_id: UUID | None) -> None:
        """Another image for a shot: an older one, or any image of the studio. None: back to
        the last one made for it."""
        row = await episode_row(self.session, episode_id, lock=True)
        shot = await self.session.get(models.Shot, shot_id)
        if shot is None or shot.episode_id != episode_id:
            raise NotFound(f"shot {shot_id} is not in this episode")
        state = BuildState.read(row.episode)
        if asset_id is None:
            state.images.pop(str(shot_id), None)
        else:
            asset = await self.session.get(models.Asset, asset_id)
            if asset is None or asset.kind != "image":
                raise InvalidInput("Choisissez une image", field="asset_id")
            state.images[str(shot_id)] = asset_id
        state.write(row.episode)
        await self.session.flush()

    # ------------------------------------------------------------------ the animatic
    async def animatic_node(self, episode_id: UUID, board: Storyboard) -> Node:
        """What the animatic of the storyboard as it is would be made from."""
        row = await episode_row(self.session, episode_id)
        story = story_of(row.episode)
        aspect = story.aspect if story else "9:16"
        width, height = frame_size(aspect, self.config.short_side_px)
        return Node(
            "animatic",
            {
                "episode": str(episode_id),
                "size": [width, height],
                "fps": self.config.fps,
                "gap": self.config.line_gap_s,
                "shots": [
                    {
                        "image": c.made.asset.sha256 if c.made else None,
                        "seconds": c.shot.duration_s,
                        "lines": [s.made.asset.sha256 for s in c.sounds if s.made],
                    }
                    for c in board.cards
                ],
            },
        )

    async def animatic(self, episode_id: UUID, board: Storyboard) -> models.Asset | None:
        """The animatic of the storyboard as it is, when it is made."""
        node = await self.animatic_node(episode_id, board)
        found = (await self.graph.lookup([node.key])).get(node.key)
        return None if found is None else await self.session.get(models.Asset, found)

    async def last_animatic(self, episode_id: UUID) -> models.Asset | None:
        a, x = models.Artifact, models.Asset
        found: models.Asset | None = await self.session.scalar(
            select(x)
            .join(a, a.asset_id == x.id)
            .where(a.kind == "animatic", a.inputs["episode"].astext == str(episode_id))
            .order_by(a.created_at.desc())
            .limit(1)
        )
        return found

    async def make_animatic(self, episode_id: UUID) -> models.Asset:
        """The MP4 of the storyboard as it is."""
        board = await self.plan(episode_id)
        if known := await self.animatic(episode_id, board):
            return known
        if not board.drawn:
            raise InvalidStateTransition("Il manque des images clés pour faire l’animatique")
        if self.deps.media is None:
            raise ConfigError("FFmpeg is not available in this process")
        node = await self.animatic_node(episode_id, board)
        width, height = node.inputs["size"]
        assets = self.deps.assets(self.session)
        with tempfile.TemporaryDirectory(prefix="animatic-") as tmp:
            files: dict[UUID, Path] = {}

            async def local(asset: models.Asset) -> Path:
                if asset.id not in files:
                    files[asset.id] = Path(tmp) / f"{len(files)}{Path(asset.storage_key).suffix}"
                    await assets.store.download(asset.storage_key, files[asset.id])
                return files[asset.id]

            images: list[tuple[Path, float]] = []
            sounds: list[tuple[Path, float]] = []
            start = 0.0
            for card in board.cards:
                assert card.made is not None
                images.append((await local(card.made.asset), card.shot.duration_s))
                at = start
                for sound in card.sounds:
                    at += self.config.line_gap_s
                    if sound.made is not None:
                        sounds.append((await local(sound.made.asset), at))
                        at += (sound.made.asset.duration_ms or 0) / 1000
                start += card.shot.duration_s
            film = await self.deps.media.slideshow(
                images,
                sounds,
                Path(tmp) / "animatic.mp4",
                width=width,
                height=height,
                fps=self.config.fps,
            )
            stored = await assets.put(
                film.read_bytes(), mime="video/mp4", meta={"animatic_of": str(episode_id)}
            )
        await self.graph.made(node, stored.asset.id)
        await self.session.flush()
        log.info("animatic.made", episode_id=str(episode_id), seconds=start, shots=len(images))
        return stored.asset


def total_usd(wanted: Sequence[Wanted]) -> Decimal:
    return sum((w.priced.usd for w in wanted), Decimal(0))


__all__ = ["Card", "Sound", "Storyboard", "StoryboardService", "Wanted", "frame_size", "total_usd"]
