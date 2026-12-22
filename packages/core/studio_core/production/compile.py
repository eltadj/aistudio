"""From the shots of an episode to the clips its provider is asked for (docs/plan.md 11).

`EpisodeCompiler` runs the passes of the compiler on what the database holds: the canon read
at the time of each shot gives its contract, the shots are grouped into units, each unit gets
its references (a person's changes applied last) and its request. It writes `shots`,
`generation_units` and the build graph; it calls no provider and spends nothing.

It can run again at any time. A unit is the same one while it holds the same shots: it keeps
its row, its takes and the person's reference changes. Its `cache_key` says whether what it
would send has changed.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.assets import AssetService
from studio_core.buildgraph import BuildGraph, Node, episode_graph, last_frame_node, unit_node
from studio_core.compiler.contracts import derive_contract
from studio_core.compiler.dialects import UnitWords
from studio_core.compiler.emit import emit
from studio_core.compiler.references import (
    PLANNER_VERSION,
    UnitMember,
    UnitReferencePlan,
    plan_references,
)
from studio_core.compiler.units import group_units
from studio_core.config import LabReferencesConfig, ProductionConfig
from studio_core.db import models
from studio_core.errors import ConfigError, InvalidInput, NotFound
from studio_core.ir.generation import GenerationUnitIR, ReferenceItem, RefRole
from studio_core.ir.lab import GenerationSpec, ReferenceOverride, SpecReference
from studio_core.ir.shot import ShotIR
from studio_core.ir.story import SceneIR, StoryIR
from studio_core.lab.backends import BackendPool
from studio_core.lab.references import (
    PERSON_KINDS,
    Limits,
    load_entities,
    scopes_of,
    several_people,
    style_references,
)
from studio_core.lab.style import style_guide
from studio_core.ledger.projections import EntityState, Projector, WorldState
from studio_core.providers.base import ModelCapabilities

LOOK_MAX_CHARS = 200


@dataclass(frozen=True)
class CompiledUnit:
    row: models.GenerationUnit
    unit: GenerationUnitIR
    plan: UnitReferencePlan
    spec: GenerationSpec
    node: Node


@dataclass(frozen=True)
class _Episode:
    """What the passes read of an episode."""

    row: models.Episode
    universe: models.Universe
    shots: list[models.Shot]  # in order
    worlds: Mapping[int, WorldState]  # by story_pos
    scenes: Sequence[SceneIR] = ()
    style: list[SpecReference] = field(default_factory=list)

    @property
    def aspect(self) -> str:
        return StoryIR.model_validate(self.row.story_ir).aspect if self.row.story_ir else "9:16"

    def scene_of(self, unit: GenerationUnitIR) -> SceneIR | None:
        number = unit.shots[0].time.scene
        return self.scenes[number - 1] if 0 < number <= len(self.scenes) else None


def look_words(state: EntityState) -> str:
    """What somebody looks like in one line, for a model that has no image of them."""
    if state.description_short:
        return state.description_short[:LOOK_MAX_CHARS]
    facts = [
        str(v) for v in [*state.core.values(), *state.surface.values()] if isinstance(v, str) and v
    ]
    return ", ".join(facts)[:LOOK_MAX_CHARS]


class EpisodeCompiler:
    def __init__(
        self,
        session: AsyncSession,
        *,
        assets: AssetService,
        backends: BackendPool,
        lab: LabReferencesConfig,
        production: ProductionConfig,
    ) -> None:
        self.session = session
        self.assets = assets
        self.backends = backends
        self.lab = lab
        self.production = production
        self.graph = BuildGraph(session)

    # ------------------------------------------------------------------ the model
    def route(self) -> ModelCapabilities:
        """`route`: the first video model available that can film an episode, in the order of
        config/capabilities.yaml (the choice by shot class comes with M9)."""
        for model in self.backends.usable("video"):
            if model.prompt_dialect is not None:
                return model
        raise ConfigError(
            "Aucun modèle de vidéo n’est configuré : ajoutez sa clé dans les réglages"
        )

    # ------------------------------------------------------------------ reading
    async def _episode(self, episode_id: UUID, *, lock: bool = False) -> _Episode:
        ep = models.Episode
        stmt = select(ep).where(ep.id == episode_id)
        if lock:
            # The budget writes `episodes` in its own transactions: never block a reader of its key.
            stmt = stmt.with_for_update(key_share=True)
        episode = await self.session.scalar(stmt)
        if episode is None:
            raise NotFound(f"episode {episode_id} not found")
        series = await self.session.get_one(models.Series, episode.series_id)
        universe = await self.session.get_one(models.Universe, series.universe_id)
        shots = list(
            await self.session.scalars(
                select(models.Shot)
                .where(models.Shot.episode_id == episode_id)
                .order_by(models.Shot.ordinal)
            )
        )
        positions = {ShotIR.model_validate(s.shot_ir).time.pos for s in shots}
        worlds = await Projector(self.session).worlds(universe.id, positions, branch=episode.branch)
        return _Episode(
            row=episode,
            universe=universe,
            shots=shots,
            worlds=worlds,
            scenes=StoryIR.model_validate(episode.story_ir).scenes if episode.story_ir else (),
            style=style_references(universe, self.lab.style_images),
        )

    async def _units(self, episode_id: UUID) -> list[models.GenerationUnit]:
        u = models.GenerationUnit
        found = await self.session.scalars(select(u).where(u.episode_id == episode_id))
        return sorted(found, key=lambda row: (len(row.key), row.key))

    async def unit(self, unit_id: UUID) -> models.GenerationUnit:
        found = await self.session.get(models.GenerationUnit, unit_id)
        if found is None:
            raise NotFound(f"generation unit {unit_id} not found")
        return found

    # ------------------------------------------------------------------ the passes
    async def compile(self, episode_id: UUID) -> list[CompiledUnit]:
        """The units of the whole episode, written to the database."""
        episode = await self._episode(episode_id, lock=True)
        shots = self._contracts(episode)
        known = await self._units(episode_id)
        keys = {s.id: s.key for s in episode.shots}
        model = self.route()
        if model.duration_s is None:  # pragma: no cover - checked when the registry loads
            raise ConfigError(f"{model.backend_id} has no durations")
        units = group_units(
            shots,
            model.duration_s,
            self.production.units,
            aspect=episode.aspect,  # type: ignore[arg-type]
            keep=[[keys[i] for i in row.shot_ids if i in keys] for row in known],
        )
        rows = await self._rows(episode, units, known, model)
        compiled: list[CompiledUnit] = []
        for unit, row in zip(units, rows, strict=True):
            compiled.append(await self._compile(episode, unit, row, model, rows))
        await self.graph.record(episode_graph([(c.node, c.unit.shots) for c in compiled]))
        await self.session.flush()
        return compiled

    async def compile_unit(self, unit_id: UUID) -> CompiledUnit:
        """One unit again, on the canon and the shots as they are now. The groups stay."""
        row = await self.unit(unit_id)
        episode = await self._episode(row.episode_id, lock=True)
        shots = {s.shot_id: s for s in self._contracts(episode)}
        rows = await self._units(row.episode_id)
        before = GenerationUnitIR.model_validate(row.unit_ir)
        members = [shots[i] for i in before.shot_ids if i in shots]
        if len(members) != len(before.shot_ids):
            raise InvalidInput("Les plans de ce clip ont changé : recompilez l’épisode")
        unit = before.model_copy(update={"shots": members})
        done = await self._compile(episode, unit, row, self.route(), rows)
        await self.graph.record(episode_graph([(done.node, done.unit.shots)]))
        await self.session.flush()
        return done

    async def set_overrides(
        self, unit_id: UUID, overrides: Sequence[ReferenceOverride]
    ) -> CompiledUnit:
        """A person's changes to the references of a unit, which alone is compiled again."""
        row = await self.unit(unit_id)
        await self._check_assets([o.item for o in overrides if o.item is not None])
        row.reference_overrides = [o.model_dump(mode="json") for o in overrides]
        return await self.compile_unit(unit_id)

    # ------------------------------------------------------------------ helpers
    def _contracts(self, episode: _Episode) -> list[ShotIR]:
        out = []
        for row in episode.shots:
            shot = ShotIR.model_validate(row.shot_ir)
            shot = shot.model_copy(
                update={"contract": derive_contract(shot, episode.worlds[shot.time.pos])}
            )
            row.shot_ir = shot.model_dump(mode="json")
            out.append(shot)
        return out

    async def _rows(
        self,
        episode: _Episode,
        units: Sequence[GenerationUnitIR],
        known: Sequence[models.GenerationUnit],
        model: ModelCapabilities,
    ) -> list[models.GenerationUnit]:
        """A row per unit: the one that holds the same shots, else the one that held its
        first shot (the person's reference changes follow), else a new one."""
        ids = {s.key: s.id for s in episode.shots}
        free = {row.id: row for row in known}
        wanted = [[ids[k] for k in u.shot_ids] for u in units]
        found: list[models.GenerationUnit | None] = []
        for shots in wanted:
            same = next((r for r in free.values() if list(r.shot_ids) == shots), None)
            found.append(None if same is None else free.pop(same.id))
        for n, shots in enumerate(wanted):
            if found[n] is None:
                near = next((r for r in free.values() if shots[0] in r.shot_ids), None)
                found[n] = None if near is None else free.pop(near.id)
        for gone in free.values():  # its clips stay in the gallery, through their generations
            await self.session.delete(gone)
        # Keys are given again in the order of the episode: out of each other's way first.
        for held in found:
            if held is not None:
                held.key = f"~{held.id}"
        await self.session.flush()
        rows: list[models.GenerationUnit] = []
        for unit, shots, row in zip(units, wanted, found, strict=True):
            if row is None:
                row = models.GenerationUnit(
                    id=uuid.uuid4(),
                    episode_id=episode.row.id,
                    backend_id=model.backend_id,
                    status="pending",
                    reference_overrides=[],
                    reference_package={},
                    cache_key="",
                )
                self.session.add(row)
            row.key, row.shot_ids = unit.unit_id, shots
            row.unit_ir = unit.model_dump(mode="json")
            rows.append(row)
        return rows

    async def _compile(
        self,
        episode: _Episode,
        unit: GenerationUnitIR,
        row: models.GenerationUnit,
        model: ModelCapabilities,
        rows: Sequence[models.GenerationUnit],
    ) -> CompiledUnit:
        first = unit.shots[0]
        world = episode.worlds[first.time.pos]
        placed = [p.entity.entity_id for s in unit.shots for p in s.placements]
        heard = [line.speaker.entity_id for s in unit.shots for line in s.dialogue]
        entities = await load_entities(
            self.session,
            episode.universe.id,
            [*placed, *heard, first.location.entity_id],
            assets=self.assets,
            story_pos=first.time.pos,
            branch=episode.row.branch,
        )
        members = {
            e.ref.entity_id: UnitMember(
                e,
                outfit=world.entity(e.ref.entity_id).outfit,
                conditions=tuple(world.entity(e.ref.entity_id).visible_conditions),
            )
            for e in entities
        }
        overrides = [ReferenceOverride.model_validate(o) for o in row.reference_overrides]
        scene = episode.scene_of(unit)
        plan = plan_references(
            unit,
            members,
            time_of_day="day" if scene is None else scene.time_of_day,
            limits=Limits(
                images=model.max_ref_images,
                videos=model.max_ref_videos if model.supports.reference_videos else 0,
                audios=model.max_ref_audios,
            ),
            config=self.lab,
            rules=self.production.references,
            style=episode.style,
            previous=await self._last_frame(unit, rows),
            overrides=overrides,
            scopes=await scopes_of(
                self.session, [o.item.asset_id for o in overrides if o.item is not None]
            ),
        )
        shown = {r.item.entity.entity_id for r in plan.references if r.item.entity}
        people = [e.name for e in entities if e.kind in PERSON_KINDS and e.ref.entity_id in placed]
        spec = emit(
            unit,
            plan.references,
            model,
            planner_version=PLANNER_VERSION,
            words=UnitWords(
                names={e.ref.entity_id: e.name for e in entities},
                looks={
                    i: words
                    for i in {*placed, first.location.entity_id} - shown
                    if (words := look_words(world.entity(i)))
                },
                things={s.slug: s.name for s in world.entities.values() if s.slug and s.name}
                | await self._outfit_names(episode.universe.id, world),
                light="" if scene is None else scene.time_of_day,
                weather="" if scene is None else scene.weather,
                style=" ".join(style_guide(episode.universe.style).split()),
                several=several_people(people, self.lab) if len(people) > 1 else "",
            ),
        )
        lines = [line for s in unit.shots for line in s.dialogue]
        node = unit_node(spec, model.model or model.backend_id, lines)
        row.unit_ir = unit.model_dump(mode="json")
        row.reference_package = plan.package.model_dump(mode="json")
        row.backend_id = model.backend_id
        if row.cache_key != node.key:
            row.cache_key = node.key
            made = await self.graph.lookup([node.key])
            row.status = "approved" if node.key in made else "pending"
        return CompiledUnit(row=row, unit=unit, plan=plan, spec=spec, node=node)

    async def _outfit_names(self, universe_id: UUID, world: WorldState) -> dict[str, str]:
        worn = {s.outfit for s in world.entities.values() if s.outfit}
        if not worn:
            return {}
        e = models.Entity
        rows = await self.session.execute(
            select(e.slug, e.name).where(
                e.universe_id == universe_id, e.kind == "outfit", e.slug.in_(worn)
            )
        )
        return {slug: name for slug, name in rows}

    async def _last_frame(
        self, unit: GenerationUnitIR, rows: Sequence[models.GenerationUnit]
    ) -> SpecReference | None:
        """The last image of the clip this one carries on from, once that clip is approved."""
        before = next((r for r in rows if r.key == unit.previous_unit_id), None)
        if before is None or not before.cache_key:
            return None
        clip = (await self.graph.lookup([before.cache_key])).get(before.cache_key)
        if clip is None:
            return None
        video = await self.session.get_one(models.Asset, clip)
        key = last_frame_node(video.sha256).key
        frame = (await self.graph.lookup([key])).get(key)
        if frame is None:
            return None
        image = await self.session.get_one(models.Asset, frame)
        return SpecReference(
            item=ReferenceItem(
                asset_id=image.id,
                sha256=image.sha256,
                media="image",
                role=RefRole.CONTINUITY,
                label=f"dernière image de {before.key}",
                reason="le clip continue le précédent",
            ),
            source="auto",
            scope="temporary",
        )

    async def _check_assets(self, items: Sequence[ReferenceItem]) -> None:
        a = models.Asset
        rows = {
            row.id: row
            for row in await self.session.scalars(
                select(a).where(a.id.in_([i.asset_id for i in items]))
            )
        }
        for item in items:
            asset = rows.get(item.asset_id)
            if asset is None:
                raise NotFound(f"asset {item.asset_id} not found")
            if asset.sha256 != item.sha256 or asset.kind != item.media:
                raise InvalidInput(
                    f"reference {item.asset_id}: sha256 or media differs from the asset",
                    field="overrides",
                )


__all__ = ["CompiledUnit", "EpisodeCompiler", "look_words"]
