"""The voice studio (docs/plan.md, screen S10; ticket L2-07, ADR 0010).

Two kinds of voice, one way to name them (`VoiceRef`):

- a ready voice, from the library of a tts model (config/voices.yaml): the model and its name;
- a sound of ours (`asset_id`): a designed voice, or the voice a character was given. A sound
  made by a ready voice speaks again with that voice; any other is read from its own clip by a
  model that takes one. Nothing depends on what a provider keeps.

`VoiceStudio.spec` turns a voice and a line into a GenerationSpec; the animatic, the redub and
post-production speak through it too. Lines launched together (the same line by several voices,
or a dialogue) are one generation each, so a line is priced, heard and redone alone. They share
`generations.sheet` (ADR 0005): set `audition` or `dialogue`, one cell per line, and a
`group_id` a redone line keeps.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.config import ReadyVoice, VoicesConfig
from studio_core.db import models
from studio_core.errors import InvalidInput, NotFound
from studio_core.ir.generation import ReferenceItem, RefRole
from studio_core.ir.lab import GenerationSpec, SpecReference
from studio_core.lab.generations import GenerationService, Priced
from studio_core.providers.base import ModelCapabilities

LinesKind = Literal["audition", "dialogue"]
LINE_SETS: dict[LinesKind, str] = {"audition": "Comparaison de voix", "dialogue": "Dialogue"}


class VoiceRef(BaseModel):
    """A voice, as a person names it: a sound of ours, or a ready voice of a model."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    asset_id: UUID | None = None
    backend_id: str | None = None
    voice_id: str | None = Field(default=None, min_length=1, max_length=100)

    @model_validator(mode="after")
    def _one(self) -> VoiceRef:
        ready = self.backend_id is not None and self.voice_id is not None
        partial = (self.backend_id is None) != (self.voice_id is None)
        if partial or ready == (self.asset_id is not None):
            raise ValueError("name a voice by asset_id, or by backend_id and voice_id")
        return self


@dataclass(frozen=True)
class LibraryVoice:
    backend_id: str
    library: str  # its label
    voice: ReadyVoice


@dataclass(frozen=True)
class UniverseVoice:
    """The voice of an entity of the universe: its approved reference of role `voice`."""

    entity: models.Entity
    item: models.CapsuleItem
    asset: models.Asset
    speaks: bool  # some model here can speak with it


@dataclass(frozen=True)
class Line:
    voice: VoiceRef
    text: str
    speaker: str  # shown on the line: the character, or the ready voice's name
    index: int  # its place, from 0


@dataclass(frozen=True)
class PlannedLine:
    line: Line
    priced: Priced


class VoiceStudio:
    def __init__(
        self, session: AsyncSession, generations: GenerationService, config: VoicesConfig
    ) -> None:
        self.session = session
        self.generations = generations
        self.config = config

    # ------------------------------------------------------------------ the voices
    def _speakers(self) -> list[ModelCapabilities]:
        """The models that can speak here, in the catalogue's order."""
        return [m for m in self.generations.backends.usable("voice") if m.supports.tts]

    def library(self) -> list[LibraryVoice]:
        """The ready voices of this studio. A library two models share is listed once, for the
        first of them."""
        found: list[LibraryVoice] = []
        seen: set[str] = set()
        for caps in self._speakers():
            if caps.voices is None or caps.voices in seen:
                continue
            seen.add(caps.voices)
            library = self.config.libraries[caps.voices]
            found += [LibraryVoice(caps.backend_id, library.label, v) for v in library.voices]
        return found

    def _voice_of(self, asset: models.Asset) -> tuple[ModelCapabilities, dict[str, Any]] | None:
        """The model and parameters that speak with this sound's voice; `voice_text` in the
        parameters means the sound itself goes with the request."""
        voice = dict((asset.meta or {}).get("voice") or {})
        speakers = self._speakers()
        voice_id = voice.get("voice_id")
        if isinstance(voice_id, str):
            made_by = (asset.meta.get("provider_output") or {}).get("backend_id")
            for caps in sorted(speakers, key=lambda m: m.backend_id != made_by):
                library = self.config.libraries.get(caps.voices or "")
                ready = library is not None and library.has(voice_id)
                if caps.backend_id == made_by or ready:
                    return caps, {"voice_id": voice_id}
        clip = next((m for m in speakers if m.supports.voice_clip), None)
        if clip is None:
            return None
        text = voice.get("text")
        return clip, {"voice_text": text if isinstance(text, str) else ""}

    async def spec(self, voice: VoiceRef, text: str) -> GenerationSpec:
        """One line said by this voice."""
        params: dict[str, Any]
        references: list[SpecReference] = []
        if voice.asset_id is None:
            assert voice.backend_id is not None and voice.voice_id is not None
            caps = self.generations.backends.capabilities(voice.backend_id)
            library = self.config.libraries.get(caps.voices or "")
            if library is None or not library.has(voice.voice_id):
                raise InvalidInput(
                    f"{voice.voice_id} is not a voice of {voice.backend_id}", field="voice_id"
                )
            params = {"voice_id": voice.voice_id}
        else:
            asset = await self.session.get(models.Asset, voice.asset_id)
            if asset is None:
                raise NotFound(f"asset {voice.asset_id} not found")
            if asset.kind != "audio":
                raise InvalidInput("a voice is a sound", field="asset_id")
            found = self._voice_of(asset)
            if found is None:
                raise InvalidInput("no model here can speak with this voice", field="asset_id")
            caps, params = found
            if "voice_text" in params:
                references.append(
                    SpecReference(
                        item=ReferenceItem(
                            asset_id=asset.id,
                            sha256=asset.sha256,
                            media="audio",
                            role=RefRole.VOICE,
                            label="voix",
                            reason="the voice is its own clip (ADR 0010)",
                        ),
                        source="pinned",
                        scope="temporary",  # rescoped by the server when priced
                    )
                )
        return GenerationSpec(
            media="audio",
            operator="tts",
            backend_id=caps.backend_id,
            prompt=text.strip(),
            references=references,
            params={k: v for k, v in params.items() if v != ""},
        )

    async def of_universe(self, universe_id: UUID) -> list[UniverseVoice]:
        """The entities that have a voice, by name."""
        e, ci, a = models.Entity, models.CapsuleItem, models.Asset
        rows = await self.session.execute(
            select(e, ci, a)
            .join(ci, ci.entity_id == e.id)
            .join(a, a.id == ci.asset_id)
            .where(
                e.universe_id == universe_id,
                e.lifecycle != "archived",
                ci.role == "voice",
                ci.status == "approved",
            )
            .order_by(e.name, ci.approved_at.desc())
        )
        found: dict[UUID, UniverseVoice] = {}
        for row in rows:
            entity, item, asset = row[0], row[1], row[2]
            if entity.id not in found:
                found[entity.id] = UniverseVoice(
                    entity=entity, item=item, asset=asset, speaks=self._voice_of(asset) is not None
                )
        return list(found.values())

    # ------------------------------------------------------------------ lines
    async def plan(self, kind: LinesKind, lines: Sequence[Line]) -> list[PlannedLine]:
        """Each line built into its exact request and priced (nothing written)."""
        limit = self.config.max_voices if kind == "audition" else self.config.max_lines
        if not 1 <= len(lines) <= limit:
            raise InvalidInput(f"between 1 and {limit} lines", field="lines")
        if len({line.index for line in lines}) != len(lines):
            raise InvalidInput("two lines have the same place", field="lines")
        planned = []
        for n, line in enumerate(lines):
            text = line.text.strip()
            if not text or len(text) > self.config.max_line_chars:
                raise InvalidInput(
                    f"a line has 1 to {self.config.max_line_chars} characters",
                    field=f"lines.{n}.text",
                )
            priced = await self.generations.price(await self.spec(line.voice, text))
            planned.append(PlannedLine(line=line, priced=priced))
        return planned

    async def create(
        self,
        exploration: models.Exploration,
        kind: LinesKind,
        planned: Sequence[PlannedLine],
        *,
        created_by: str,
        group_id: UUID | None = None,
    ) -> tuple[UUID, UUID, list[models.Generation]]:
        """The launch's id, the group's, and one queued generation per line. `group_id` is an
        earlier dialogue of the exploration one of whose lines is said again."""
        if group_id is not None and not await self._has_group(exploration, group_id):
            raise NotFound(f"no lines {group_id} in this exploration")
        launch_id = uuid.uuid4()
        group_id = group_id or launch_id
        rows = [
            await self.generations.create(
                exploration,
                item.priced,
                created_by=created_by,
                sheet={
                    "sheet_id": str(launch_id),
                    "group_id": str(group_id),
                    "set": kind,
                    "label": LINE_SETS[kind],
                    "cells": [
                        {"key": f"{item.line.index:03d}", "label": item.line.speaker, "attrs": {}}
                    ],
                    "rank": item.line.index,
                    "voice": item.line.voice.model_dump(mode="json"),
                },
            )
            for item in planned
        ]
        return launch_id, group_id, rows

    async def _has_group(self, exploration: models.Exploration, group_id: UUID) -> bool:
        g = models.Generation
        found = await self.session.scalar(
            select(g.id)
            .where(g.exploration_id == exploration.id, g.sheet["group_id"].astext == str(group_id))
            .limit(1)
        )
        return found is not None


def lines_usd(planned: Sequence[PlannedLine]) -> Decimal:
    return sum((p.priced.usd for p in planned), Decimal(0))
