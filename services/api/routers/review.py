"""« À valider » (S16, docs/plan.md 16 and 17.5; ticket M7-01): everything that waits for a
person, of every kind, in the order to decide it. Each item carries what is needed to judge it;
the decisions keep their own routes (a reference, a change set, a take, a gate, a run)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from services.api.deps import SessionDep, require_user
from services.api.distribution_schemas import PublicationOut
from services.api.production_schemas import EpisodeOut, TakeOut
from services.api.routers.autopilot import AutopilotDep, run_out
from services.api.routers.capsules import references_out
from services.api.routers.episodes import episode_out
from services.api.routers.publications import publication_out
from services.api.routers.takes import takes_out
from services.api.schemas import AssetOut, AutopilotRunOut, ChangeSetOut, InboxReferenceOut
from services.api.studio import StudioDep
from studio_core.db import models
from studio_core.deps import StudioDeps
from studio_core.ir.shot import ShotIR
from studio_core.ir.story import DialogueLine
from studio_core.lab.autopilot import AutopilotService
from studio_core.library import entity_summaries
from studio_core.production.montage import OPENINGS
from studio_core.production.pictures import key_images
from studio_core.production.script import episode_row, story_of, target_of
from studio_core.production.state import Gate
from studio_core.review import GATES, ReviewKind, ReviewQueue, Waiting, count

router = APIRouter(tags=["review"], dependencies=[Depends(require_user)])


class ReviewCountsOut(BaseModel):
    """How many decisions wait, by kind."""

    gate: int
    autopilot: int
    publication: int
    take: int
    canon: int
    reference: int


class _Item(BaseModel):
    id: UUID
    universe_id: UUID
    since: datetime
    thumbnail_asset_id: UUID | None


class ReferenceReviewOut(_Item):
    """A candidate reference and what it is judged against."""

    kind: Literal["reference"] = "reference"
    reference: InboxReferenceOut


class CanonReviewOut(_Item):
    """A change of the canon."""

    kind: Literal["canon"] = "canon"
    change_set: ChangeSetOut


class ReviewEpisodeOut(BaseModel):
    id: UUID
    number: int
    title: str


class ReviewShotOut(BaseModel):
    """A shot of the clip, as the storyboard draws it."""

    key: str
    description: str
    image: AssetOut | None


class TakeReviewOut(_Item):
    """A clip to look at: its last take, beside what was drawn."""

    kind: Literal["take"] = "take"
    episode: ReviewEpisodeOut
    unit_key: str
    aspect: str
    shots: list[ReviewShotOut]
    lines: list[DialogueLine]
    take: TakeOut
    number: int = Field(description="Which take of the clip this is")
    total: int


class GateReviewOut(_Item):
    """A gate of an episode: its script, its animatic, or its film."""

    kind: Literal["gate"] = "gate"
    gate: Gate
    episode: EpisodeOut
    film: AssetOut | None = Field(description="The animatic, or the montage; none for a script")


class AutopilotReviewOut(_Item):
    """A journey the Autopilot stopped in."""

    kind: Literal["autopilot"] = "autopilot"
    run: AutopilotRunOut


class PublicationReviewOut(_Item):
    """A post that did not leave, or that may be online without the studio knowing it."""

    kind: Literal["publication"] = "publication"
    episode: ReviewEpisodeOut
    publication: PublicationOut


ReviewItemOut = Annotated[
    GateReviewOut
    | AutopilotReviewOut
    | PublicationReviewOut
    | TakeReviewOut
    | CanonReviewOut
    | ReferenceReviewOut,
    Field(discriminator="kind"),
]


class ReviewQueueOut(BaseModel):
    items: list[ReviewItemOut] = Field(description="In the order to decide them")
    counts: ReviewCountsOut = Field(description="Of the whole queue, whatever `kind` asks")
    more: bool = Field(description="Others follow, shown once these are decided")


UniverseQuery = Annotated[UUID | None, Query(description="Of this universe only")]


@router.get("/review-queue/counts", response_model=ReviewCountsOut)
async def review_counts(
    session: SessionDep, deps: StudioDep, universe_id: UniverseQuery = None
) -> ReviewCountsOut:
    return ReviewCountsOut(**count(await ReviewQueue(session, deps).find(universe_id)))


@router.get("/review-queue", response_model=ReviewQueueOut)
async def review_queue(
    request: Request,
    session: SessionDep,
    deps: StudioDep,
    autopilot: AutopilotDep,
    universe_id: UniverseQuery = None,
    kind: Annotated[ReviewKind | None, Query(description="Of this kind only")] = None,
    item: Annotated[UUID | None, Query(description="This one first, if it still waits")] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 30,
) -> ReviewQueueOut:
    """What holds the studio back first (gates, Autopilot stops, posts), then the clips, the
    canon and the references; the oldest first within a kind."""
    found = await ReviewQueue(session, deps).find(universe_id)
    wanted = [w for w in found if kind is None or w.kind == kind]
    wanted.sort(key=lambda w: w.id != item)  # stable: the others keep their order
    shown = wanted[:limit]
    items = await _Queue(session, deps, autopilot, request).of(shown)
    gone = {w.id for w in shown} - {i.id for i in items}
    return ReviewQueueOut(
        items=items,
        counts=ReviewCountsOut(**count([w for w in found if w.id not in gone])),
        more=len(wanted) > limit,
    )


class _Queue:
    """The items as the screen shows them."""

    def __init__(
        self,
        session: AsyncSession,
        deps: StudioDeps,
        autopilot: AutopilotService,
        request: Request,
    ) -> None:
        self.session = session
        self.deps = deps
        self.autopilot = autopilot
        self.request = request

    async def of(self, waiting: list[Waiting]) -> list[ReviewItemOut]:
        """Without those decided since the queue was read: a studio at work goes on meanwhile."""
        references = await self._references([w for w in waiting if w.kind == "reference"])
        make: dict[ReviewKind, Callable[[Waiting], Awaitable[ReviewItemOut | None]]] = {
            "gate": self._gate,
            "autopilot": self._run,
            "publication": self._post,
            "take": self._take,
            "canon": self._canon,
        }
        made = [
            references.get(w.id) if w.kind == "reference" else await make[w.kind](w)
            for w in waiting
        ]
        return [item for item in made if item is not None]

    async def _references(self, waiting: list[Waiting]) -> dict[UUID, ReferenceReviewOut]:
        ci, a, e = models.CapsuleItem, models.Asset, models.Entity
        rows = await self.session.execute(
            select(ci, a, e)
            .join(a, a.id == ci.asset_id)
            .join(e, e.id == ci.entity_id)
            .where(ci.id.in_([w.id for w in waiting]))
        )
        found = await references_out(self.session, self.request, [(r[0], r[1], r[2]) for r in rows])
        since = {w.id: w.since for w in waiting}
        return {
            r.item.id: ReferenceReviewOut(
                id=r.item.id,
                universe_id=r.entity.universe_id,
                since=since[r.item.id],
                thumbnail_asset_id=r.item.asset.thumbnail_asset_id or r.item.asset.id,
                reference=r,
            )
            for r in found
        }

    async def _canon(self, w: Waiting) -> CanonReviewOut:
        change = await self.session.get_one(models.ChangeSet, w.id)
        subject = next(
            (UUID(str(i)) for op in change.ops if (i := op.get("subject_id")) is not None), None
        )
        return CanonReviewOut(
            id=w.id,
            universe_id=change.universe_id,
            since=w.since,
            thumbnail_asset_id=await self._image_of(subject),
            change_set=ChangeSetOut.of(change),
        )

    async def _run(self, w: Waiting) -> AutopilotReviewOut:
        run = await self.autopilot.get(w.id)
        exploration = await self.session.get_one(models.Exploration, run.exploration_id)
        return AutopilotReviewOut(
            id=w.id,
            universe_id=run.universe_id,
            since=w.since,
            thumbnail_asset_id=await self._image_of(exploration.entity_id),
            run=await run_out(self.autopilot, run),
        )

    async def _image_of(self, entity_id: UUID | None) -> UUID | None:
        """The image an entity's card shows in the library."""
        entity = await self.session.get(models.Entity, entity_id) if entity_id else None
        if entity is None:
            return None
        return (await entity_summaries(self.session, [entity]))[entity.id].thumbnail_asset_id

    async def _gate(self, w: Waiting) -> GateReviewOut | None:
        episode = await episode_out(self.session, self.deps, w.id)
        gate = GATES.get(episode.status)
        if gate is None:
            return None
        film: models.Asset | None = None
        if gate == "animatic":
            film = await self.deps.storyboards(self.session).last_animatic(w.id)
        elif gate == "final":
            previews = (await self.deps.montage().view(self.session, w.id)).previews
            film = await self.session.get(models.Asset, previews[OPENINGS[0]])
        return GateReviewOut(
            id=w.id,
            universe_id=episode.universe_id,
            since=w.since,
            thumbnail_asset_id=episode.thumbnail_asset_id,
            gate=gate,
            episode=episode,
            film=None if film is None else AssetOut.of(film),
        )

    async def _post(self, w: Waiting) -> PublicationReviewOut | None:
        out = await publication_out(self.session, self.deps, w.id)
        if out.state not in ("attention", "failed"):
            return None
        row = await episode_row(self.session, out.episode_id)
        shown = out.thumbnail or out.file
        return PublicationReviewOut(
            id=w.id,
            universe_id=row.universe.id,
            since=w.since,
            thumbnail_asset_id=shown.thumbnail_asset_id or (out.thumbnail and out.thumbnail.id),
            episode=ReviewEpisodeOut(
                id=row.episode.id, number=row.episode.number, title=row.episode.title
            ),
            publication=out,
        )

    async def _take(self, w: Waiting) -> TakeReviewOut:
        takes = self.deps.takes(self.session)
        take = await takes.get(w.id)
        unit = await self.deps.compiler(self.session).unit(take.unit_id)
        row = await episode_row(self.session, unit.episode_id)
        made = [t for t in (await takes.of_units([unit.id]))[unit.id] if t.status != "abandoned"]
        s = models.Shot
        by_id = {
            x.id: x for x in await self.session.scalars(select(s).where(s.id.in_(unit.shot_ids)))
        }
        shots = [by_id[i] for i in unit.shot_ids if i in by_id]
        drawn = await key_images(self.session, row.episode, {x.id: "" for x in shots})
        story = story_of(row.episode)
        irs = [ShotIR.model_validate(x.shot_ir) for x in shots]
        [out] = await takes_out(self.session, self.deps, unit, [take])
        return TakeReviewOut(
            id=w.id,
            universe_id=row.universe.id,
            since=w.since,
            thumbnail_asset_id=out.clip.thumbnail_asset_id if out.clip else None,
            episode=ReviewEpisodeOut(
                id=row.episode.id, number=row.episode.number, title=row.episode.title
            ),
            unit_key=unit.key,
            aspect=story.aspect if story else target_of(row.series)[1],
            shots=[
                ReviewShotOut(
                    key=x.key,
                    description=ir.description,
                    image=AssetOut.of(drawn[x.id].asset) if x.id in drawn else None,
                )
                for x, ir in zip(shots, irs, strict=True)
            ],
            lines=[line for ir in irs for line in ir.dialogue],
            take=out,
            number=len(made) - next(i for i, t in enumerate(made) if t.id == take.id),
            total=len(made),
        )


__all__ = ["router"]
