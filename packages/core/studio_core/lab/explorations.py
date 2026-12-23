"""Explorations: where the Lab works (docs/plan.md, sections 7, 16 and 17.7, revision 2).

An exploration of a new character, location, prop or outfit creates its draft entity at
once (step 1 of the guided path); it can also work on an existing entity, or on nothing
(voice, scene, style, free). Its generations, their cost and their outputs hang off it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Select, and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.config import UiConfig
from studio_core.db import models
from studio_core.errors import InvalidInput, InvalidStateTransition, NotFound
from studio_core.ir.generation import ReferenceItem
from studio_core.ir.prompt import PromptDoc
from studio_core.lab.drafts import EntityDraftService

# Kinds whose exploration starts from a new draft entity (plan, section 16).
DRAFT_KINDS = frozenset({"character", "location", "prop", "outfit"})
JOURNEY_STEPS = 14  # the guided journey of docs/plan.md 17.7
UNSET: Any = object()


class Brief(BaseModel):
    """`explorations.brief`: what the person wrote (mentions included) and imported."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    prompt: PromptDoc = Field(default_factory=PromptDoc)
    asset_ids: list[UUID] = Field(default_factory=list, max_length=20)
    # A new outfit (L2-02): the character who wears it; its references join their capsule.
    wearer_id: UUID | None = None
    # A scene opened from a shot of an episode (M7-03): what it films can come back as a take.
    shot_id: UUID | None = None


# Kinds that can wear an outfit.
WEARERS = frozenset({"character", "creature"})


AutopilotStep = Literal["profile", "concepts", "sheet", "voices"]
AUTOPILOT_STEPS: tuple[AutopilotStep, ...] = ("profile", "concepts", "sheet", "voices")
StopCondition = Literal["concept", "doubt"]


class Envelope(BaseModel):
    """Limits of an Autopilot run (docs/plan.md 17.10): the most it may spend, how many paid
    actions, the journey steps it may do, and when it stops besides the cases that always stop
    it: `concept` leaves the choice of the concept to the person, `doubt` stops on an image the
    checks suspect."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    budget_usd: Decimal = Field(gt=0, max_digits=10, decimal_places=4)
    max_steps: int = Field(default=20, ge=1, le=200)
    steps: list[AutopilotStep] = Field(default=list(AUTOPILOT_STEPS), min_length=1)
    stop_on: list[StopCondition] = Field(default=["doubt"])


Mode = Literal["director", "copilot", "autopilot"]


@dataclass(frozen=True)
class ExplorationSummary:
    """A card of the explorations grid (S3): how many generations, what they cost, a cover."""

    exploration: models.Exploration
    generations: int
    cost_usd: Decimal
    cover_asset_id: UUID | None
    concept_asset_id: UUID | None = None  # the entity's main image: the concept chosen in S5
    shot: models.Shot | None = None  # the shot of an episode it was opened from (M7-03)


def _poster(meta: Mapping[str, Any]) -> UUID | None:
    thumbnail = meta.get("thumbnail_asset_id")
    return UUID(str(thumbnail)) if thumbnail else None


class ExplorationService:
    def __init__(self, session: AsyncSession, ui: UiConfig) -> None:
        self.session = session
        self.ui = ui

    async def get(self, exploration_id: UUID, *, lock: bool = False) -> models.Exploration:
        stmt = select(models.Exploration).where(models.Exploration.id == exploration_id)
        found = await self.session.scalar(stmt.with_for_update() if lock else stmt)
        if found is None:
            raise NotFound(f"exploration {exploration_id} not found")
        return found

    async def _check_assets(self, ids: Sequence[UUID]) -> None:
        if not ids:
            return
        known = set(
            await self.session.scalars(select(models.Asset.id).where(models.Asset.id.in_(ids)))
        )
        missing = [str(i) for i in ids if i not in known]
        if missing:
            raise InvalidInput(f"unknown asset(s): {', '.join(missing)}", assets=missing)

    async def _check_brief(self, universe_id: UUID, kind: str, brief: Brief) -> None:
        await self._check_assets(brief.asset_ids)
        if brief.wearer_id is None:
            return
        if kind != "outfit":
            raise InvalidInput("only an outfit has a wearer", field="brief.wearer_id")
        wearer = await self.session.get(models.Entity, brief.wearer_id)
        if wearer is None or wearer.universe_id != universe_id or wearer.kind not in WEARERS:
            raise InvalidInput(
                "the wearer must be a character of this universe", field="brief.wearer_id"
            )

    async def create(
        self,
        universe_id: UUID,
        kind: str,
        *,
        created_by: str,
        title: str | None = None,
        entity_id: UUID | None = None,
        mode: Mode | None = None,
        brief: Brief | None = None,
    ) -> models.Exploration:
        """A new exploration; for a new character, location, prop or outfit, its draft too."""
        if kind not in models.EXPLORATION_KINDS:
            raise InvalidInput(f"unknown exploration kind '{kind}'", field="kind")
        if await self.session.get(models.Universe, universe_id) is None:
            raise NotFound(f"universe {universe_id} does not exist")
        name = " ".join((title or "").split()) or None
        if entity_id is not None:
            entity = await self.session.get(models.Entity, entity_id)
            if entity is None or entity.universe_id != universe_id:
                raise NotFound(f"entity {entity_id} does not exist in this universe")
            if entity.lifecycle == "archived":
                raise InvalidStateTransition(f"entity {entity_id} is archived")
            name = name or entity.name
        elif kind in DRAFT_KINDS:
            draft = await EntityDraftService(self.session).create(
                universe_id,
                kind,
                name or self.ui.drafts.default_name(kind),
                created_by=created_by,
            )
            entity_id, name = draft.entity.id, draft.entity.name
        brief = brief or Brief()
        await self._check_brief(universe_id, kind, brief)
        exploration = models.Exploration(
            universe_id=universe_id,
            kind=kind,
            title=name or self.ui.explorations.default_title(kind),
            entity_id=entity_id,
            brief=brief.model_dump(mode="json"),
            mode=mode or self.ui.default_mode,
        )
        self.session.add(exploration)
        await self.session.flush()
        await self.session.refresh(exploration)
        return exploration

    async def update(
        self,
        exploration_id: UUID,
        *,
        title: str | None = None,
        mode: Mode | None = None,
        brief: Brief | None = None,
        envelope: Envelope | None = UNSET,
        pinned_refs: Sequence[ReferenceItem] | None = None,
        status: Literal["active", "archived"] | None = None,
        step: int | None = None,
    ) -> models.Exploration:
        """Title, mode, brief, Autopilot envelope, pinned references, archiving, and the
        journey step to reopen (S5)."""
        exploration = await self.get(exploration_id, lock=True)
        if exploration.status == "archived" and status != "active":
            raise InvalidStateTransition(f"exploration {exploration_id} is archived")
        if title is not None:
            if not (clean := " ".join(title.split())):
                raise InvalidInput("a title cannot be empty", field="title")
            exploration.title = clean
        if mode is not None:
            exploration.mode = mode
        if brief is not None:
            await self._check_brief(exploration.universe_id, exploration.kind, brief)
            exploration.brief = brief.model_dump(mode="json")
        if envelope is not UNSET:
            exploration.envelope = None if envelope is None else envelope.model_dump(mode="json")
        if pinned_refs is not None:
            await self._check_assets([r.asset_id for r in pinned_refs])
            exploration.pinned_refs = [r.model_dump(mode="json") for r in pinned_refs]
        if status is not None:
            exploration.status = status
        if step is not None:
            if not 1 <= step <= JOURNEY_STEPS:
                raise InvalidInput(f"a journey step goes from 1 to {JOURNEY_STEPS}", field="step")
            exploration.step = step
        exploration.updated_at = func.now()
        await self.session.flush()
        await self.session.refresh(exploration)
        return exploration

    async def touch(self, exploration: models.Exploration) -> None:
        """A new generation puts the exploration back on top of the list."""
        exploration.updated_at = func.now()
        await self.session.flush()

    # ------------------------------------------------------------------ the grid (S3)
    def _listing(
        self,
        universe_id: UUID,
        *,
        kinds: Sequence[str] = (),
        status: str | None = "active",
        entity_id: UUID | None = None,
    ) -> Select[Any]:
        e = models.Exploration
        stmt = select(e).where(e.universe_id == universe_id)
        if kinds:
            stmt = stmt.where(e.kind.in_(kinds))
        if status is not None:
            stmt = stmt.where(e.status == status)
        if entity_id is not None:
            stmt = stmt.where(e.entity_id == entity_id)
        return stmt.order_by(e.updated_at.desc(), e.id.desc())

    async def browse(
        self,
        universe_id: UUID,
        *,
        kinds: Sequence[str] = (),
        status: str | None = "active",
        entity_id: UUID | None = None,
        after: tuple[datetime, UUID] | None = None,
        limit: int = 50,
    ) -> list[ExplorationSummary]:
        """Most recently worked on first; `limit + 1` rows tell whether a page follows."""
        if await self.session.get(models.Universe, universe_id) is None:
            raise NotFound(f"universe {universe_id} does not exist")
        e = models.Exploration
        stmt = self._listing(universe_id, kinds=kinds, status=status, entity_id=entity_id)
        if after is not None:
            stmt = stmt.where(
                or_(e.updated_at < after[0], and_(e.updated_at == after[0], e.id < after[1]))
            )
        rows = list(await self.session.scalars(stmt.limit(limit + 1)))
        return await self.summaries(rows)

    async def summaries(self, rows: Sequence[models.Exploration]) -> list[ExplorationSummary]:
        ids = [r.id for r in rows]
        if not ids:
            return []
        g, o = models.Generation, models.GenerationOutput
        totals = {
            row.exploration_id: (row.n, row.cost)
            for row in await self.session.execute(
                select(
                    g.exploration_id,
                    func.count().label("n"),
                    func.coalesce(func.sum(g.cost_usd), 0).label("cost"),
                )
                .where(g.exploration_id.in_(ids))
                .group_by(g.exploration_id)
            )
        }
        # Cover: the latest kept picture, else the latest not rejected. It is shown as an image:
        # a video gives its poster, a sound gives nothing (ST-24).
        a = models.Asset
        ranked = (
            select(
                g.exploration_id,
                a.id,
                a.kind,
                a.meta,
                func.row_number()
                .over(
                    partition_by=g.exploration_id,
                    order_by=[(o.state == "kept").desc(), o.created_at.desc(), o.index],
                )
                .label("rank"),
            )
            .join(o, o.generation_id == g.id)
            .join(a, a.id == o.asset_id)
            .where(g.exploration_id.in_(ids), o.state != "rejected", a.kind.in_(("image", "video")))
            .subquery()
        )
        covers = {
            row.exploration_id: row.id if row.kind == "image" else _poster(row.meta)
            for row in await self.session.execute(select(ranked).where(ranked.c.rank == 1))
        }
        entity_ids = {r.entity_id for r in rows if r.entity_id is not None}
        thumbnails = (
            {
                row.id: row.thumbnail_asset_id
                for row in await self.session.execute(
                    select(models.Entity.id, models.Entity.thumbnail_asset_id).where(
                        models.Entity.id.in_(entity_ids)
                    )
                )
            }
            if entity_ids
            else {}
        )
        opened = {r.id: UUID(str(r.brief["shot_id"])) for r in rows if r.brief.get("shot_id")}
        shots = (
            {
                s.id: s
                for s in await self.session.scalars(
                    select(models.Shot).where(models.Shot.id.in_(opened.values()))
                )
            }
            if opened
            else {}
        )
        return [
            ExplorationSummary(
                exploration=r,
                generations=int(totals.get(r.id, (0, 0))[0]),
                cost_usd=Decimal(totals.get(r.id, (0, 0))[1]),
                cover_asset_id=covers.get(r.id),
                concept_asset_id=thumbnails.get(r.entity_id) if r.entity_id else None,
                shot=shots.get(opened[r.id]) if r.id in opened else None,
            )
            for r in rows
        ]
