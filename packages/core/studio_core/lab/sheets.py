"""Character sheets (docs/plan.md 17.7 step 7, section 12; ticket L1-07).

A sheet starts from the concept chosen at step 6 (the draft's main image). Each cell of a set
(views, expressions, poses: `config/lab_presets.yaml`) is its own generation of one image
(ADR 0008): the base prompt, the concept as identity reference, the set's phrase, the cell's
phrase and the single-image rule. The cell gives its metadata to that image
(`generations.sheet`, ADR 0005), so a view arrives with its angle already filled in.
A set of clips (`media: video`, L2-08) shows how a character moves: the same cells, each a short
video from the concept and the approved views, that become `motion` references.
CharacterSheetWorkflow runs the generations one after the other. A person then keeps, replaces
or regenerates each cell (`sheet_choices`); a generation of several cells is an old sheet whose
images are never given a cell without a person.

Planning and pricing are pure reads; `create` writes the generations (status queued).
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.config import LabPresetsConfig, SheetSetPreset
from studio_core.db import models
from studio_core.errors import InvalidInput, InvalidStateTransition, NotFound
from studio_core.ir.base import EntityRef
from studio_core.ir.generation import ReferenceItem, RefRole
from studio_core.ir.lab import GenerationSpec, ReferenceAttrs, SpecReference
from studio_core.ir.prompt import MentionSegment, PromptDoc
from studio_core.lab.generations import GenerationService, Priced
from studio_core.lab.image_model import ImageModels
from studio_core.lab.model_choice import ModelChoice, kept_manner
from studio_core.lab.references import render_prompt
from studio_core.lab.video_model import VideoModels
from studio_core.providers.params import ParamSpec, check_params, framed_like

FREE_CELL_MAX = 40  # characters of a cell a person adds
# What an added cell asks for, by the set's free field.
_FREE_PROMPTS = {
    "expression": "{text} expression",
    "pose": "{text} pose",
    "element": "close-up of the {text}",
    "motion": "{text}",
    "setting": "in this set: {text}",
}
_STALE_TAG = re.compile(r"@(Image|Video|Audio)\d+")


class SheetSetRequest(BaseModel):
    """A set to produce, and the cells a person adds to it (an expression, a pose)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    set: str = Field(min_length=1, max_length=40)
    extra: list[str] = Field(default=[], max_length=6)
    only: list[str] = Field(
        default=[], max_length=10, description="Keys of the cells to make (default: all)"
    )


@dataclass(frozen=True)
class SheetCell:
    key: str
    label: str  # French, shown in the interface
    prompt: str  # English phrase for the model
    attrs: ReferenceAttrs

    def to_json(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "attrs": self.attrs.model_dump(mode="json", exclude_none=True, exclude={"ir_version"}),
        }


@dataclass(frozen=True)
class SheetSet:
    key: str
    label: str
    cells: list[SheetCell]


@dataclass(frozen=True)
class PlannedCell:
    cell: SheetCell
    priced: Priced


@dataclass(frozen=True)
class PlannedSet:
    sheet_set: SheetSet
    cells: list[PlannedCell]
    concept_id: UUID  # what its images start from

    @property
    def usd(self) -> Decimal:
        return sum((c.priced.usd for c in self.cells), Decimal(0))


@dataclass(frozen=True)
class SheetContext:
    """What every set of a sheet shares."""

    entity: models.Entity
    concept: models.Asset
    base: str  # the base prompt, rendered
    views: tuple[models.Asset, ...] = ()  # the entity's approved views, front first


def sheet_sets(presets: LabPresetsConfig, kind: str) -> dict[str, SheetSetPreset]:
    return presets.sheets.get(kind, {})


def expand_set(presets: LabPresetsConfig, kind: str, request: SheetSetRequest) -> SheetSet:
    """The cells of a set, with their metadata known by construction."""
    preset = sheet_sets(presets, kind).get(request.set)
    if preset is None:
        raise InvalidInput(
            f"no sheet set {request.set!r} for a {kind}",
            field="sets",
            allowed=sorted(sheet_sets(presets, kind)),
        )
    cells: list[SheetCell] = []
    for cell in preset.cells:
        if cell.camera is not None:
            camera = presets.camera[cell.camera]
            key = cell.key or cell.camera
            cells.append(
                SheetCell(
                    key=key,
                    label=cell.label or camera.label,
                    prompt=cell.prompt or camera.prompt,
                    attrs=ReferenceAttrs(
                        view_yaw=camera.yaw,
                        expression=cell.expression,
                        pose=cell.pose,
                        lighting=cell.lighting,
                        framing=preset.framing,
                        preset=f"{request.set}.{key}",
                    ),
                )
            )
        else:
            assert cell.key and cell.label and cell.prompt  # checked when the config loads
            cells.append(
                SheetCell(
                    key=cell.key,
                    label=cell.label,
                    prompt=cell.prompt,
                    attrs=ReferenceAttrs(
                        expression=cell.expression,
                        pose=cell.pose,
                        lighting=cell.lighting,
                        framing=preset.framing,
                        preset=f"{request.set}.{cell.key}",
                    ),
                )
            )
    if request.only:
        known = {c.key for c in cells}
        if unknown := sorted(set(request.only) - known):
            raise InvalidInput(
                f"no cell {', '.join(unknown)} in the set {request.set!r}",
                field="sets",
                allowed=sorted(known),
            )
        cells = [c for c in cells if c.key in request.only]
    if request.extra and preset.free is None:
        raise InvalidInput(f"the set {request.set!r} takes no added cell", field="sets")
    taken = {c.label.casefold() for c in cells}
    for raw in request.extra:
        text = " ".join(raw.split())
        if not text or text.casefold() in taken:
            continue
        if len(text) > FREE_CELL_MAX:
            raise InvalidInput(f"an added cell has at most {FREE_CELL_MAX} characters")
        taken.add(text.casefold())
        field = preset.free
        cells.append(
            SheetCell(
                key=f"free_{len(cells) + 1}",
                label=text,
                prompt=_FREE_PROMPTS[field or ""].format(text=text),
                attrs=ReferenceAttrs(
                    expression=text if field == "expression" else None,
                    pose=text if field in ("pose", "motion") else None,
                    framing=preset.framing,
                    preset=f"{request.set}.free",
                ),
            )
        )
    return SheetSet(key=request.set, label=preset.label, cells=cells)


def cell_prompt(
    base: str, name: str, preset_prompt: str, cell: SheetCell, single: str, *, images: int = 1
) -> str:
    """The provider text of one cell: who (@Image1 is the concept, the next ones the approved
    views), the set, this cell only."""
    who = ", ".join(f"@Image{n}" for n in range(1, images + 1))
    parts = [base, f"{name} as in {who}.", f"{preset_prompt}.", f"{cell.prompt}.", single]
    return " ".join(" ".join(p for p in parts if p).split())


def framing_params(preset: SheetSetPreset, params: Mapping[str, ParamSpec]) -> dict[str, Any]:
    """The model's frame closest to the set's ratio, as a ratio or as a size (ST-23); nothing
    when the set asks for none or the model lets nobody choose."""
    if preset.ratio is None:
        return {}
    width, height = (int(side) for side in preset.ratio.split(":"))
    return dict(framed_like(params, width, height, "generate"))


class CharacterSheetService:
    def __init__(
        self,
        session: AsyncSession,
        generations: GenerationService,
        presets: LabPresetsConfig,
    ) -> None:
        self.session = session
        self.generations = generations
        self.presets = presets

    async def context(self, exploration: models.Exploration) -> SheetContext:
        """The draft, its chosen concept and the base prompt every set starts from."""
        if exploration.status != "active":
            raise InvalidStateTransition(f"exploration {exploration.id} is archived")
        if exploration.entity_id is None or not sheet_sets(self.presets, exploration.kind):
            raise InvalidInput(f"a {exploration.kind} exploration has no sheet", field="sets")
        entity = await self.session.get(models.Entity, exploration.entity_id)
        if entity is None:
            raise NotFound(f"entity {exploration.entity_id} not found")
        if entity.thumbnail_asset_id is None:
            raise InvalidStateTransition("choose a concept first: the sheet starts from it")
        concept = await self.session.get(models.Asset, entity.thumbnail_asset_id)
        if concept is None or concept.kind != "image":
            raise InvalidStateTransition("the draft's main image is not an image")
        return SheetContext(
            entity=entity,
            concept=concept,
            base=await self._base(exploration),
            views=await self._views(entity.id, concept.id),
        )

    async def _views(self, entity_id: UUID, concept_id: UUID) -> tuple[models.Asset, ...]:
        """The approved views in the usual look, the closest to the front first."""
        ci, a = models.CapsuleItem, models.Asset
        rows = await self.session.scalars(
            select(a)
            .join(ci, ci.asset_id == a.id)
            .where(
                ci.entity_id == entity_id,
                ci.status == "approved",
                ci.role.in_(("anchor", "view")),
                ci.outfit_slug.is_(None),
                a.kind == "image",
                a.id != concept_id,
            )
            .order_by(func.abs(ci.view_yaw).nulls_last(), ci.created_at, ci.id)
        )
        return tuple(dict.fromkeys(rows))

    def makes(self, preset: SheetSetPreset) -> bool:
        """A model that makes this set's media can run here."""
        return bool(self.generations.backends.usable(preset.media))

    async def _base(self, exploration: models.Exploration) -> str:
        """The prompt that made the concept, else the profile's generation prompt."""
        assert exploration.entity_id is not None
        entity = await self.session.get(models.Entity, exploration.entity_id)
        assert entity is not None
        g, o = models.Generation, models.GenerationOutput
        made = await self.session.scalar(
            select(g)
            .join(o, o.generation_id == g.id)
            .where(g.exploration_id == exploration.id, o.asset_id == entity.thumbnail_asset_id)
            .order_by(g.created_at.desc())
            .limit(1)
        )
        doc: PromptDoc | None = None
        while made is not None and doc is None:
            if made.prompt_doc and PromptDoc.model_validate(made.prompt_doc).segments:
                doc = PromptDoc.model_validate(made.prompt_doc)
            elif (text := _STALE_TAG.sub("", str(made.spec.get("prompt") or ""))).strip():
                return " ".join(text.split())
            elif made.parent_generation_id is not None:  # a variation: its parent's words
                made = await self.session.get(g, made.parent_generation_id)
            else:
                made = None
        if doc is None:
            profile = await self.session.scalar(
                select(models.EntityProfile)
                .where(models.EntityProfile.entity_id == entity.id)
                .order_by(models.EntityProfile.revision.desc())
                .limit(1)
            )
            prompt = (profile.profile or {}).get("generation_prompt") if profile else None
            doc = PromptDoc.model_validate(prompt) if prompt else None
        if doc is None:
            return ""
        mentioned = [s.entity.entity_id for s in doc.segments if isinstance(s, MentionSegment)]
        names = (
            {
                row.id: row.name
                for row in await self.session.execute(
                    select(models.Entity.id, models.Entity.name).where(
                        models.Entity.id.in_(mentioned)
                    )
                )
            }
            if mentioned
            else {}
        )
        return render_prompt(doc, [], names)

    def spec(
        self,
        context: SheetContext,
        sheet_set: SheetSet,
        cell: SheetCell,
        backend_id: str,
        manner: Mapping[str, Any] | None = None,
    ) -> GenerationSpec:
        """One image (or clip) for one cell, framed like the concept when the model takes a
        ratio. `manner`: how an image model works (its quality…). A set may send the approved
        views along (a turn shows every side)."""
        caps = self.generations.backends.capabilities(backend_id)
        preset = sheet_sets(self.presets, context.entity.kind)[sheet_set.key]
        if caps.kind != preset.media:
            raise InvalidInput(
                f"{backend_id} does not make {preset.media}s",
                field="backend_id" if preset.media == "image" else "video_backend_id",
            )
        asked = {
            **kept_manner(caps, manner or {}, "generate"),
            **framing_params(preset, caps.params),
        }
        if preset.duration_s is not None:
            shortest = caps.duration_s.min if caps.duration_s else preset.duration_s
            asked["duration"] = max(preset.duration_s, shortest)
        params = check_params(caps.params, asked, "generate").params
        views = context.views[: min(preset.references, caps.max_ref_images) - 1]
        references = [
            SpecReference(
                item=ReferenceItem(
                    asset_id=asset.id,
                    sha256=asset.sha256,
                    media="image",
                    role=RefRole.IDENTITY,
                    entity=EntityRef(entity_id=context.entity.id, slug=context.entity.slug),
                    label=f"{context.entity.name}, {label}",
                    reason=reason,
                ),
                source="pinned",
                scope="temporary",  # rescoped by the server when priced
            )
            for asset, label, reason in [
                (
                    context.concept,
                    "concept",
                    "sheet: the chosen concept is the identity reference",
                ),
                *((v, "view", "sheet: an approved view") for v in views),
            ]
        ]
        text = cell_prompt(
            context.base,
            context.entity.name,
            preset.prompt,
            cell,
            self.presets.single_image(context.entity.kind)
            if preset.media == "image"
            else self.presets.sheet_single_clip,
            images=len(references),
        )
        return GenerationSpec(
            media=preset.media,
            operator="generate",
            backend_id=backend_id,
            prompt=text,
            references=references,
            params=params,
            n_outputs=1,
            dialect=f"sheet.{sheet_set.key}",
        )

    async def _films(self, video_backend_id: str | None) -> ModelChoice:
        """What makes the sets of clips: the video model asked, else the one of the studio, as a
        person last set it (ST-51)."""
        videos = VideoModels(self.session, self.generations.backends)
        if video_backend_id is not None:
            return await videos.of(video_backend_id)
        found = (await videos.choices()).current
        if found is None:
            raise InvalidInput("no video model can run here", field="sets")
        return found

    async def plan(
        self,
        exploration: models.Exploration,
        requests: Sequence[SheetSetRequest],
        backend_id: str,
        *,
        video_backend_id: str | None = None,
        manner: Mapping[str, Any] | None = None,
    ) -> list[PlannedSet]:
        """Each cell of each set built into its exact request and priced (nothing written).
        `manner`: how the image model works; None: as a person last set it."""
        if not requests:
            raise InvalidInput("choose at least one set", field="sets")
        keys = [r.set for r in requests]
        if len(keys) != len(set(keys)):
            raise InvalidInput("a set is asked twice", field="sets")
        context = await self.context(exploration)
        draws = await ImageModels(self.session, self.generations.backends).of(backend_id, manner)
        films: ModelChoice | None = None
        planned = []
        for request in requests:
            sheet_set = expand_set(self.presets, exploration.kind, request)
            preset = sheet_sets(self.presets, exploration.kind)[request.set]
            by = draws
            if preset.media == "video":
                by = films = films or await self._films(video_backend_id)
            cells = [
                PlannedCell(
                    cell=cell,
                    priced=await self.generations.price(
                        self.spec(context, sheet_set, cell, by.backend_id, by.manner)
                    ),
                )
                for cell in sheet_set.cells
            ]
            planned.append(
                PlannedSet(sheet_set=sheet_set, cells=cells, concept_id=context.concept.id)
            )
        return planned

    async def create(
        self,
        exploration: models.Exploration,
        planned: Sequence[PlannedSet],
        *,
        created_by: str,
    ) -> tuple[UUID, list[models.Generation]]:
        """The sheet's generations (queued), one per cell; the workflow takes them on."""
        sheet_id = uuid.uuid4()
        rows: list[models.Generation] = []
        for item in planned:
            for planned_cell in item.cells:
                rows.append(
                    await self.generations.create(
                        exploration,
                        planned_cell.priced,
                        created_by=created_by,
                        sheet={
                            "sheet_id": str(sheet_id),
                            # The concept it starts from: choosing another makes it dated.
                            "concept_asset_id": str(item.concept_id),
                            "set": item.sheet_set.key,
                            "label": item.sheet_set.label,
                            "cells": [planned_cell.cell.to_json()],
                            # Rows of one launch share created_at: this keeps their order.
                            "rank": len(rows),
                        },
                    )
                )
        return sheet_id, rows


def total_usd(planned: Sequence[PlannedSet]) -> Decimal:
    return sum((p.usd for p in planned), Decimal(0))
