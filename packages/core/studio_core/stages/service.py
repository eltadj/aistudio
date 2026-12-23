"""The stage of a place, read and saved (docs/plan.md 16 and 17.12; ADR 0018).

A stage is a working plan, not a fact of the story: it writes marks and cameras, never an event
of the canon. One stage per place is edited in place; its shots read it when they are compiled.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.config import StageConfig
from studio_core.db import models
from studio_core.errors import InvalidInput, NotFound
from studio_core.ir.shot import ShotIR
from studio_core.ledger.lint.rules import AnyRule, ProportionRule, parse_rules
from studio_core.ledger.projections import Projector, WorldState
from studio_core.logging import get_logger
from studio_core.stages.model import Room, Scenery, StageContent

log = get_logger("stages")
LIVING = ("character", "creature")
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


@dataclass(frozen=True)
class Body:
    """What stands for somebody on the stage: a grey volume of their height and colour."""

    entity_id: UUID
    slug: str
    name: str
    kind: str
    height_m: float
    colour: str | None = None  # the first of their palette


@dataclass(frozen=True)
class StageShot:
    """A shot filmed in the place, and who it shows."""

    row: models.Shot
    shot: ShotIR
    episode: models.Episode
    aspect: str


def content_of(row: models.Stage) -> StageContent:
    return StageContent.model_validate(
        {"scenery": row.scenery, "marks": row.marks, "cameras": row.cameras}
    )


def height_of(core: Mapping[str, object], kind: str, config: StageConfig) -> float | None:
    """The height the canon gives somebody (`height_cm` in what never changes)."""
    value = core.get("height_cm")
    try:
        metres = float(str(value)) / 100
    except ValueError:
        return None
    return metres if 0.05 <= metres <= 30 else None


def bodies_of(
    entities: Sequence[models.Entity],
    world: WorldState,
    rules: Sequence[AnyRule],
    config: StageConfig,
) -> dict[UUID, Body]:
    """The height of everybody: what the canon says, then its proportions between two of them
    (Gus is 0.6 times Mira), then the usual height of their kind."""
    known: dict[str, float] = {}
    by_ref = {f"{e.kind}:{e.slug}": e for e in entities}
    for ref, e in by_ref.items():
        if (told := height_of(world.entity(e.id).core, e.kind, config)) is not None:
            known[ref] = told
    ratios = [r for r in rules if isinstance(r, ProportionRule)]
    usual = {ref: config.heights_m.get(e.kind, 1.0) for ref, e in by_ref.items()}
    for _ in ratios:  # one may follow from another
        for rule in ratios:
            a, b = str(rule.a), str(rule.b)
            if a not in by_ref or b not in by_ref:
                continue
            if a not in known:
                known[a] = known.get(b, usual[b]) * rule.ratio
            elif b not in known:
                known[b] = known[a] / rule.ratio
    out = {}
    for ref, e in by_ref.items():
        palette = world.entity(e.id).core.get("palette")
        first = palette[0] if isinstance(palette, list) and palette else None
        out[e.id] = Body(
            entity_id=e.id,
            slug=e.slug,
            name=e.name,
            kind=e.kind,
            height_m=round(known.get(ref, usual[ref]), 3),
            colour=first if isinstance(first, str) and _HEX.match(first) else None,
        )
    return out


def renamed(before: StageContent, after: StageContent) -> dict[str, str]:
    """The marks that only changed name: whoever stands there stays there. A mark has no other
    identity than its name, but a list where nothing came nor went keeps its order."""
    if len(before.marks) != len(after.marks):
        return {}
    kept = {m.name for m in after.marks}
    return {
        old.name: new.name
        for old, new in zip(before.marks, after.marks, strict=True)
        if old.name not in kept
    }


class StageService:
    def __init__(self, session: AsyncSession, config: StageConfig) -> None:
        self.session = session
        self.config = config

    # ------------------------------------------------------------------ the stage
    async def place(self, entity_id: UUID) -> models.Entity:
        entity = await self.session.get(models.Entity, entity_id)
        if entity is None:
            raise NotFound(f"entity {entity_id} does not exist")
        if entity.kind != "location":
            raise InvalidInput("Seul un lieu a un plateau", field="entity_id")
        return entity

    async def of_place(self, entity_id: UUID) -> models.Stage | None:
        return (await self.of_places([entity_id])).get(entity_id)

    async def of_places(self, entity_ids: Sequence[UUID]) -> dict[UUID, models.Stage]:
        """The latest stage of each of these places that has one."""
        s = models.Stage
        rows = await self.session.scalars(
            select(s).where(s.location_entity_id.in_(entity_ids)).order_by(s.version)
        )
        return {row.location_entity_id: row for row in rows}

    async def get(self, stage_id: UUID, *, lock: bool = False) -> models.Stage:
        row = await self.session.get(
            models.Stage, stage_id, with_for_update={"key_share": True} if lock else None
        )
        if row is None:
            raise NotFound(f"stage {stage_id} does not exist")
        return row

    async def create(self, entity_id: UUID) -> models.Stage:
        """An empty room; the one the place already has if it has one."""
        place = await self.place(entity_id)
        if (found := await self.of_place(place.id)) is not None:
            return found
        await self.session.execute(
            insert(models.Stage)
            .values(
                location_entity_id=place.id,
                scenery=Scenery(room=Room(**self.config.room.model_dump())).model_dump(mode="json"),
            )
            .on_conflict_do_nothing()
        )
        made = await self.of_place(place.id)
        assert made is not None
        log.info("stage.created", stage_id=str(made.id), location=place.slug)
        return made

    async def save(self, stage_id: UUID, content: StageContent) -> models.Stage:
        """What a person edited. The plate of a camera is the server's to say: it is taken from
        what is stored, and goes with the view it shows."""
        row = await self.get(stage_id, lock=True)
        before = content_of(row)
        shots = {c.shot_id for c in content.cameras if c.shot_id is not None}
        if shots:
            known = {s.row.id for s in await self.shots_of(row.location_entity_id)}
            if unknown := shots - known:
                raise InvalidInput(
                    f"shot {next(iter(unknown))} is not filmed in this place", field="cameras"
                )
        names = renamed(before, content)
        cameras = []
        for camera in content.cameras:
            old = before.camera(camera.id)
            plate = old.plate if old else None
            if plate is not None and names:
                placed = [
                    p.model_copy(update={"mark": names.get(p.mark, p.mark)}) for p in plate.placed
                ]
                plate = plate.model_copy(update={"placed": placed})
            cameras.append(camera.model_copy(update={"plate": plate}))
        content = content.model_copy(update={"cameras": cameras})
        dumped = content.model_dump(mode="json")
        row.scenery, row.marks = dumped["scenery"], dumped["marks"]
        row.cameras = dumped["cameras"]
        await self.session.flush()
        return row

    # ------------------------------------------------------------------ who and what for
    async def bodies(self, universe_id: UUID, entity_ids: Sequence[UUID] = ()) -> dict[UUID, Body]:
        """Everybody who may stand on the stage, and the things placed in its shots."""
        e = models.Entity
        entities = list(
            await self.session.scalars(
                select(e)
                .where(
                    e.universe_id == universe_id,
                    e.lifecycle.not_in((*models.NOT_IN_CANON, "archived")),
                    or_(e.kind.in_(LIVING), e.id.in_(entity_ids)),
                )
                .order_by(e.created_at, e.slug)
            )
        )
        universe = await self.session.get_one(models.Universe, universe_id)
        world = await Projector(self.session).world(universe_id)
        return bodies_of(entities, world, parse_rules(universe.config), self.config)

    async def shots_of(self, entity_id: UUID) -> list[StageShot]:
        """The shots of the episodes being made that are filmed in this place, in order."""
        s, ep = models.Shot, models.Episode
        rows = await self.session.execute(
            select(s, ep)
            .join(ep, ep.id == s.episode_id)
            .where(
                s.shot_ir["location"]["entity_id"].astext == str(entity_id),
                ep.status.not_in(("publishing", "published", "abandoned")),
            )
            .order_by(ep.number, s.ordinal)
        )
        return [
            StageShot(
                row=shot,
                shot=ShotIR.model_validate(shot.shot_ir),
                episode=episode,
                aspect=str((episode.story_ir or {}).get("aspect", "9:16")),
            )
            for shot, episode in rows
        ]


__all__ = [
    "Body",
    "StageService",
    "StageShot",
    "bodies_of",
    "content_of",
    "height_of",
]
