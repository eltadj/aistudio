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

import math
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.assets import AssetService
from studio_core.buildgraph import (
    BuildGraph,
    Node,
    cache_key,
    episode_graph,
    last_frame_node,
    request_inputs,
    unit_node,
)
from studio_core.compiler.companions import Beside, beside, companions_of
from studio_core.compiler.contracts import derive_contract
from studio_core.compiler.dialects import UnitWords, render_prompt, sketch_label, view_label
from studio_core.compiler.emit import emit, tagged
from studio_core.compiler.references import (
    PLANNER_VERSION,
    RULES_1,
    UnitMember,
    UnitReferencePlan,
    opens_on_key_images,
    plan_references,
    tells_the_length,
)
from studio_core.compiler.units import fitted, group_units
from studio_core.config import LabReferencesConfig, LearningConfig, ProductionConfig
from studio_core.db import models
from studio_core.errors import ConfigError, InvalidInput, NotFound
from studio_core.ir.continuity import ContinuitySheet
from studio_core.ir.generation import GenerationUnitIR, ReferenceItem, RefRole
from studio_core.ir.lab import GenerationSpec, ReferenceOverride, SpecReference
from studio_core.ir.shot import ShotIR
from studio_core.ir.story import SceneIR, StoryIR
from studio_core.lab.backends import BackendPool
from studio_core.lab.image_model import ImageModels
from studio_core.lab.model_choice import Choices, ModelChoice, kept_manner
from studio_core.lab.references import (
    PERSON_KINDS,
    Limits,
    MentionedEntity,
    by_outfit,
    front_first,
    load_entities,
    scopes_of,
    several_people,
    style_references,
)
from studio_core.lab.style import style_guide
from studio_core.lab.video_model import VideoModels
from studio_core.learning.outcomes import people_among, unit_class
from studio_core.learning.references import ReferenceLearning, ReferencePolicy, settings_of
from studio_core.learning.router import Router, can_film, marks_of
from studio_core.ledger.projections import EntityState, Projector, WorldState
from studio_core.production.pictures import (
    LINE,
    STORYBOARD,
    key_images,
    marked,
    output_files,
)
from studio_core.production.state import BuildState
from studio_core.providers.base import ModelCapabilities
from studio_core.providers.params import framed_like
from studio_core.stages.model import Placed, Plate, StageContent
from studio_core.stages.service import StageService, content_of

LOOK_MAX_CHARS = 200
STILL = "still"  # the dialect of the storyboard (compiler/dialects/still.j2)


@dataclass(frozen=True)
class CompiledUnit:
    row: models.GenerationUnit
    unit: GenerationUnitIR
    plan: UnitReferencePlan
    spec: GenerationSpec
    node: Node
    by: ModelChoice  # what films it, and how

    @property
    def written(self) -> bool:
        """Its request is the one of its row, not what filming it again would send."""
        return self.row.cache_key == self.node.key


@dataclass(frozen=True)
class Still:
    """The key image of a shot, as an image model is asked for it."""

    row: models.Shot
    shot: ShotIR
    plan: UnitReferencePlan
    spec: GenerationSpec
    key: str  # what it is made from: another key, another image
    keys: frozenset[str]  # this one, and the same shot by each model it was drawn with
    names: Mapping[UUID, str] = field(default_factory=dict)  # of the canon, by entity
    after: tuple[str, ...] = ()  # the shots it is drawn after, when they are all drawn (ST-45)


def still_spec(
    choice: ModelChoice, unit: GenerationUnitIR, plan: UnitReferencePlan, words: UnitWords
) -> GenerationSpec:
    """The key image of a shot, asked of this model at the frame closest to the episode's."""
    specs = choice.model.params
    width, height = (int(n) for n in unit.aspect.split(":"))
    params: dict[str, Any] = dict(kept_manner(choice.model, choice.manner, "generate"))
    params |= framed_like(specs, width * 100, height * 100, "generate")
    if "n_outputs" in specs:
        params["n_outputs"] = 1
    return GenerationSpec(
        media="image",
        operator="generate",
        backend_id=choice.backend_id,
        prompt=render_prompt(STILL, unit, tagged(plan.references), words),
        references=plan.references,
        params=params,
        dialect=STILL,
        planner_version=RULES_1,
    )


def planner_of(row: models.GenerationUnit) -> str:
    """The way the images of a clip were chosen."""
    return str(row.reference_package.get("planner_version") or PLANNER_VERSION)


@dataclass(frozen=True)
class Member:
    """Somebody or something a clip shows, as the canon has it then."""

    entity_id: UUID
    slug: str
    name: str
    kind: str
    look: str
    reference: UUID | None  # the official image that shows them best, in their outfit
    anchors: tuple[UUID, ...] = ()
    pictured: bool = True  # that image shows what they wear here


@dataclass(frozen=True)
class Surroundings:
    """What a clip must follow: the sheet of its episode, and the images of its neighbours."""

    sheet: ContinuitySheet | None = None
    beside: tuple[tuple[Beside, UUID, bool], ...] = ()  # an image; whether that shot ends on it


@dataclass(frozen=True)
class _Episode:
    """What the passes read of an episode."""

    row: models.Episode
    universe: models.Universe
    shots: list[models.Shot]  # in order
    worlds: Mapping[int, WorldState]  # by story_pos
    scenes: Sequence[SceneIR] = ()
    style: list[SpecReference] = field(default_factory=list)
    stages: Mapping[UUID, StageContent] = field(default_factory=dict)  # by place
    sheet: ContinuitySheet | None = None  # what stays the same from shot to shot (ST-44)

    def view_of(self, shot: ShotIR) -> Plate | None:
        """The view of the stage a person gave to this shot (M9-02)."""
        content = self.stages.get(shot.location.entity_id)
        camera = content.camera(shot.camera.stage_camera_id) if content else None
        return camera.plate if camera else None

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


def _lines(shots: Iterable[ShotIR]) -> dict[UUID, list[str]]:
    """What each speaker says, the longest first."""
    found: dict[UUID, list[str]] = {}
    for shot in shots:
        for line in shot.dialogue:
            found.setdefault(line.speaker.entity_id, []).append(line.text.strip())
    return {who: sorted(texts, key=len, reverse=True) for who, texts in found.items()}


def _speaker(line: models.Generation) -> str | None:
    """Who says a line of the storyboard, by name."""
    cells = (line.sheet or {}).get("cells") or [{}]
    said_by: str | None = cells[0].get("label")
    return said_by


def _voice(entity: MentionedEntity, sound: models.Asset) -> SpecReference:
    return SpecReference(
        item=ReferenceItem(
            asset_id=sound.id,
            sha256=sound.sha256,
            media="audio",
            role=RefRole.VOICE,
            entity=entity.ref,
            label=f"{entity.name}, voice",
            reason="voix du storyboard",
        ),
        source="auto",
        scope="temporary",
    )


class EpisodeCompiler:
    def __init__(
        self,
        session: AsyncSession,
        *,
        assets: AssetService,
        backends: BackendPool,
        lab: LabReferencesConfig,
        production: ProductionConfig,
        amendment: str = "{instruction}",
        learning: LearningConfig | None = None,
    ) -> None:
        self.session = session
        self.assets = assets
        self.backends = backends
        self.lab = lab
        self.production = production
        self.amendment = amendment
        self.graph = BuildGraph(session)
        self.learning = learning
        # Read once, for the clips that are new.
        self._policy: ReferencePolicy | None = None
        self._router: Router | None = None
        self._videos: Choices | None = None

    # ------------------------------------------------------------------ the model
    def route(self) -> ModelCapabilities:
        """The first video model available that can film an episode, in the order of
        config/capabilities.yaml: its limits group the shots into clips."""
        return self._filming()[0]

    def _filming(self) -> list[ModelCapabilities]:
        found = [m for m in self.backends.usable("video") if m.prompt_dialect is not None]
        if not found:
            raise ConfigError(
                "Aucun modèle de vidéo n’est configuré : ajoutez sa clé dans les réglages"
            )
        return found

    async def route_unit(
        self, unit: GenerationUnitIR, row: models.GenerationUnit, *, renew: bool = False
    ) -> ModelChoice:
        """`route`: the model that films this clip. A clip already filmed keeps its own, set as it
        was then, until it is filmed again (`renew`). Else the one a person chose for the whole
        studio (ST-51), when it can film this clip; else the most reliable for its kind of shot at
        a close price (M9-07)."""
        films = self._filming()
        if not renew and await self._filmed(row):
            for model in films:
                if model.backend_id == row.backend_id:
                    return ModelChoice(model, dict(row.manner))
        if self._videos is None:
            self._videos = await VideoModels(self.session, self.backends).choices()
        choices = {c.backend_id: c for c in self._videos.every}
        able = [m for m in films if m is films[0] or can_film(m, unit)]
        chosen = self._videos.chosen
        if chosen is not None and any(m.backend_id == chosen.backend_id for m in able):
            return chosen
        if self.learning is None or len(able) == 1:
            return choices[able[0].backend_id]
        if self._router is None:
            self._router = Router(self.learning.router, await marks_of(self.session))
        return choices[self._router.choose(able, await self._class_of(unit)).backend_id]

    def filmed_with(self, generation: models.Generation) -> ModelChoice | None:
        """The model of a video already made, set as it was then; none when it is no video, or by
        a model that cannot run here any more."""
        for model in self._filming():
            if model.backend_id == generation.backend_id:
                return ModelChoice(model, kept_manner(model, generation.spec.get("params") or {}))
        return None

    def editor(self, model: ModelCapabilities, seconds: float) -> ModelCapabilities | None:
        """What changes a clip this long made by this model: itself, else the first that can
        (its frame is cut to the one of the other, ADR 0024)."""
        for m in (model, *self.backends.usable("video")):
            lengths = m.duration_s
            if m.supports.edit and lengths and lengths.min <= seconds <= lengths.max + 0.5:
                return m
        return None

    async def _class_of(self, unit: GenerationUnitIR) -> str:
        placed = {p.entity.entity_id for s in unit.shots for p in s.placements}
        return unit_class(unit.shots, await people_among(self.session, placed))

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
        read = [ShotIR.model_validate(s.shot_ir) for s in shots]
        positions = {shot.time.pos for shot in read}
        worlds = await Projector(self.session).worlds(universe.id, positions, branch=episode.branch)
        return _Episode(
            row=episode,
            universe=universe,
            shots=shots,
            worlds=worlds,
            scenes=StoryIR.model_validate(episode.story_ir).scenes if episode.story_ir else (),
            style=style_references(universe, self.lab.style_images),
            stages=await self._stages(read),
            sheet=BuildState.read(episode).continuity.sheet,
        )

    async def _stages(self, shots: Sequence[ShotIR]) -> dict[UUID, StageContent]:
        """The stages of the places where a camera was put for one of these shots."""
        places = {s.location.entity_id for s in shots if s.camera.stage_camera_id is not None}
        if not places:
            return {}
        rows = await StageService(self.session, self.production.stage).of_places(sorted(places))
        return {place: content_of(row) for place, row in rows.items()}

    def asked(self, spec: GenerationSpec, instruction: str) -> GenerationSpec:
        """A person's words added to a request: they say how this one is made, and change
        nothing to what the shot is (its key stays)."""
        words = " ".join(instruction.split())
        if not words:
            return spec
        added = self.amendment.format(instruction=words)
        return spec.model_copy(update={"prompt": f"{spec.prompt}\n{added}"})

    async def units(self, episode_id: UUID) -> list[models.GenerationUnit]:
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
        known = await self.units(episode_id)
        keys = {s.id: s.key for s in episode.shots}
        model = self.route()
        if model.duration_s is None:  # pragma: no cover - checked when the registry loads
            raise ConfigError(f"{model.backend_id} has no durations")
        units = group_units(
            shots,
            model.duration_s,
            self.production.units,
            aspect=episode.aspect,  # type: ignore[arg-type]
            keep=[
                [keys[i] for i in row.shot_ids if i in keys]
                for row in known
                # Shots grouped before each had its own clip (ST-37), and filmed so: they stay.
                if len(row.shot_ids) <= self.production.units.max_shots or await self._filmed(row)
            ],
        )
        rows = await self._rows(episode, units, known, model)
        compiled: list[CompiledUnit] = []
        for unit, row in zip(units, rows, strict=True):
            filmed_by = await self.route_unit(unit, row)
            compiled.append(await self._compile(episode, unit, row, filmed_by, rows))
        await self.graph.record(episode_graph([(c.node, c.unit.shots) for c in compiled]))
        await self.session.flush()
        return compiled

    async def compile_unit(self, unit_id: UUID, *, renew: bool = False) -> CompiledUnit:
        """One unit again, on the canon and the shots as they are now. The groups stay. `renew`: it
        is about to be filmed again, so it is asked the way clips are asked for now (ST-37)."""
        row = await self.unit(unit_id)
        episode = await self._episode(row.episode_id, lock=True)
        shots = {s.shot_id: s for s in self._contracts(episode)}
        rows = await self.units(row.episode_id)
        before = GenerationUnitIR.model_validate(row.unit_ir)
        members = [shots[i] for i in before.shot_ids if i in shots]
        if len(members) != len(before.shot_ids):
            raise InvalidInput("Les plans de ce clip ont changé : recompilez l’épisode")
        unit = before.model_copy(update={"shots": members})
        filmed_by = await self.route_unit(unit, row, renew=renew)
        done = await self._compile(episode, unit, row, filmed_by, rows, renew=renew)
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

    async def drawing_model(self) -> ModelChoice:
        """What draws the storyboard: the image model a person works with, as they set it."""
        return await ImageModels(self.session, self.backends).current()

    async def stills(
        self, episode_id: UUID, drawn_with: Mapping[UUID, Sequence[ModelChoice]] | None = None
    ) -> list[Still]:
        """The key image of each shot: same references as its clip, a person's changes to them
        included, one frame instead of a movement (ticket M5-07). `drawn_with`: the models each
        shot was already drawn with, so that choosing another one ages no image."""
        episode = await self._episode(episode_id)
        rows = await self.units(episode_id)
        chosen = await self.drawing_model()
        shots = self._contracts(episode)
        out = []
        for row, shot in zip(episode.shots, shots, strict=True):
            unit = GenerationUnitIR(
                unit_id=shot.shot_id,
                shot_ids=[shot.shot_id],
                duration_s=max(4, min(30, math.ceil(shot.duration_s))),
                aspect=episode.aspect,
                shots=[shot],
            )
            clip = next((u for u in rows if row.id in u.shot_ids), None)
            overrides = [
                o
                for o in map(
                    ReferenceOverride.model_validate, clip.reference_overrides if clip else ()
                )
                if o.item is None or o.item.media == "image"
            ]
            views = await self._views(episode, unit)
            after = self._after(episode.sheet, shot, shots)
            plans: dict[int, tuple[UnitReferencePlan, UnitWords]] = {}
            asked: list[tuple[GenerationSpec, str]] = []
            for choice in (chosen, *(drawn_with or {}).get(row.id, ())):
                room = max(1, choice.model.max_ref_images - len(after))
                if room not in plans:
                    plans[room] = await self._plan(
                        episode,
                        unit,
                        Limits(images=room, videos=0, audios=0),
                        planner=RULES_1,
                        overrides=overrides,
                        views=views,
                        drawing=True,
                    )
                spec = still_spec(choice, unit, *plans[room])
                made_by = choice.model.model or choice.backend_id
                asked.append((spec, cache_key("keyframe", request_inputs(spec, made_by))))
            spec, key = asked[0]
            plan, words = plans[max(1, chosen.model.max_ref_images - len(after))]
            out.append(
                Still(
                    row=row,
                    shot=shot,
                    plan=plan,
                    spec=spec,
                    key=key,
                    keys=frozenset(k for _, k in asked),
                    names=words.names,
                    after=after,
                )
            )
        return out

    def _after(
        self, sheet: ContinuitySheet | None, shot: ShotIR, shots: Sequence[ShotIR]
    ) -> tuple[str, ...]:
        """The shots a drawing is made after. Room is kept for them among its references: which
        ones really go is known when its turn comes, and changes nothing to its key."""
        if sheet is None:
            return ()
        most = self.production.continuity.companions
        return tuple(c.shot_id for c in companions_of(shot.shot_id, sheet, shots, most))

    async def seen(self, episode_id: UUID, unit: GenerationUnitIR) -> dict[str, list[Placed]]:
        """Where the view given to each shot shows everybody (M9-03), by shot."""
        episode = await self._episode(episode_id)
        views = {shot.shot_id: episode.view_of(shot) for shot in unit.shots}
        return {shot_id: view.placed for shot_id, view in views.items() if view is not None}

    async def members(self, episode_id: UUID, unit: GenerationUnitIR) -> list[Member]:
        """Who and what a clip shows, its place first: what a check compares it with."""
        episode = await self._episode(episode_id)
        first = unit.shots[0]
        world = (
            await Projector(self.session).worlds(
                episode.universe.id, {first.time.pos}, branch=episode.row.branch
            )
        )[first.time.pos]
        named = {p.value for s in unit.shots for p in s.contract.invariants if p.value}
        sheet = episode.sheet
        worn = {} if sheet is None else {k.entity.entity_id: k for k in sheet.worn(first.shot_id)}
        placed = [first.location.entity_id]
        placed += [p.entity.entity_id for s in unit.shots for p in s.placements]
        e = models.Entity
        things = await self.session.scalars(
            select(e.id).where(
                e.universe_id == episode.universe.id,
                e.kind.in_(("outfit", "prop")),
                e.slug.in_(named),
            )
        )
        entities = await load_entities(
            self.session,
            episode.universe.id,
            [*placed, *things],
            assets=self.assets,
            story_pos=first.time.pos,
            branch=episode.row.branch,
        )
        found = []
        for entity in entities:
            state = world.entity(entity.ref.entity_id)
            look = worn.get(entity.ref.entity_id)
            images = [
                i
                for i in by_outfit(entity.items, look.outfit if look else state.outfit)
                if i.media == "image" and i.capsule_role in ("anchor", "view", "outfit", "plate")
            ]
            best = sorted(front_first(images), key=lambda i: not i.is_anchor)
            found.append(
                Member(
                    entity_id=entity.ref.entity_id,
                    slug=entity.ref.slug,
                    name=entity.name,
                    kind=entity.kind,
                    look=look_words(state),
                    reference=best[0].asset_id if best else None,
                    anchors=tuple(i.asset_id for i in images if i.is_anchor),
                    pictured=look is None or look.pictured,
                )
            )
        return found

    async def surroundings(self, episode_id: UUID, unit: GenerationUnitIR) -> Surroundings:
        """What a clip is compared with besides the canon (ST-47): the shot before as its kept
        clip ends, else as it opens, and the image the shot after opens on."""
        episode = await self._episode(episode_id)
        rows = {row.key: row for row in episode.shots}
        if not set(unit.shot_ids) <= set(rows):
            return Surroundings(episode.sheet)  # the shot list changed since
        shots = [ShotIR.model_validate(row.shot_ir) for row in episode.shots]
        near = beside(unit.shot_ids, shots, episode.sheet)
        drawn = await key_images(self.session, episode.row, {rows[b.shot_id].id: "" for b in near})
        found = []
        for b in near:
            row = rows[b.shot_id]
            if b.when == "before" and (last := await self._ends_on(row)) is not None:
                found.append((b, last, True))
            elif (image := drawn.get(row.id)) is not None:
                found.append((b, image.asset.id, False))
        return Surroundings(episode.sheet, tuple(found))

    async def _ends_on(self, shot: models.Shot) -> UUID | None:
        """The last image of the clip kept for this shot."""
        if shot.approved_take_id is None:
            return None
        take = await self.session.get(models.Take, shot.approved_take_id)
        video = None if take is None else await self._kept(take.unit_id)
        if video is None:
            return None
        key = last_frame_node(video.sha256).key
        return (await self.graph.lookup([key])).get(key)

    async def style_of(self, episode_id: UUID) -> tuple[str, UUID | None]:
        """The art direction of the universe in words, and its official image."""
        episode = await self._episode(episode_id)
        words = " ".join(style_guide(episode.universe.style).split())
        return words, episode.style[0].item.asset_id if episode.style else None

    async def alone(
        self,
        unit_id: UUID,
        shot_ids: Sequence[str],
        seconds: float,
        *,
        by: ModelChoice,
        tail: bool = False,
    ) -> tuple[GenerationUnitIR, UnitReferencePlan, GenerationSpec]:
        """Some shots of a clip made by themselves, on the same references and by its model: a
        shot to redo, or what is left of a clip to carry on (`tail`), which is drawn like its key
        image without going back to it. Nothing is written."""
        row = await self.unit(unit_id)
        episode = await self._episode(row.episode_id)
        whole = GenerationUnitIR.model_validate(row.unit_ir)
        shots = [s for s in whole.shots if s.shot_id in shot_ids]
        if not shots:
            raise NotFound(f"no shot {', '.join(shot_ids)} in this clip")
        model = by.model
        assert model.duration_s is not None
        length = max(model.duration_s.min, min(model.duration_s.max, math.ceil(seconds - 1e-6)))
        unit = whole.model_copy(
            update={
                "shots": shots,
                "shot_ids": [s.shot_id for s in shots],
                "duration_s": length,
                "previous_unit_id": None,
            }
        )
        planner = planner_of(row)
        if not tells_the_length(planner):
            planner = PLANNER_VERSION  # made now, so asked the way clips are asked for now
        sketches, fits = await self._sketches(episode, unit)
        plan, words = await self._plan(
            episode,
            unit,
            Limits(images=model.max_ref_images, videos=0, audios=model.max_ref_audios),
            planner=planner,
            overrides=[ReferenceOverride.model_validate(o) for o in row.reference_overrides],
            sketches=sketches,
            framed=fits,
            drawn_from=await self._drawn_from(episode, unit, row),
            said=await self._said(episode, unit, planner) if sketches else None,
            views=[] if tail else await self._views(episode, unit, drawn=sketches),
        )
        words = replace(words, carries_on=tail)
        return unit, plan, self._emit(unit, plan, by, words)

    # ------------------------------------------------------------------ helpers
    def _contracts(self, episode: _Episode) -> list[ShotIR]:
        out = []
        for row in episode.shots:
            shot = ShotIR.model_validate(row.shot_ir)
            view = episode.view_of(shot)
            contract = derive_contract(
                shot,
                episode.worlds[shot.time.pos],
                view.placed if view else (),
                apart=self.production.stage.apart,
            )
            shot = shot.model_copy(update={"contract": contract})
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
                    manner={},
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
        by: ModelChoice,
        rows: Sequence[models.GenerationUnit],
        *,
        renew: bool = False,
    ) -> CompiledUnit:
        planner = row.reference_package.get("planner_version")
        if planner is None or (
            not tells_the_length(planner) and (renew or not await self._filmed(row))
        ):
            planner = await self._planner(unit, row.id)
        done = await self._ask(episode, unit, row, by, rows, planner)
        node = done.node
        row.unit_ir = done.unit.model_dump(mode="json")
        row.reference_package = done.plan.package.model_dump(mode="json")
        row.backend_id, row.manner = by.backend_id, dict(by.manner)
        if row.cache_key != node.key:
            row.cache_key = node.key
            # Its own clip, made for this very request and kept by a person. The same request
            # in another episode is no choice of this one.
            made = (await self.graph.lookup([node.key])).get(node.key)
            kept = await self._kept(row.id) if made else None
            row.status = "approved" if kept is not None and kept.id == made else "pending"
        return done

    async def _ask(
        self,
        episode: _Episode,
        unit: GenerationUnitIR,
        row: models.GenerationUnit,
        by: ModelChoice,
        rows: Sequence[models.GenerationUnit],
        planner: str,
    ) -> CompiledUnit:
        """The request of a clip to this model, as long as it can be, its references chosen this
        way. Nothing is written."""
        model = by.model
        unit = fitted(unit, model.duration_s)
        sketches, fits = await self._sketches(episode, unit)
        plan, words = await self._plan(
            episode,
            unit,
            Limits(
                images=model.max_ref_images,
                videos=model.max_ref_videos if model.supports.reference_videos else 0,
                audios=model.max_ref_audios,
            ),
            planner=planner,
            overrides=[ReferenceOverride.model_validate(o) for o in row.reference_overrides],
            previous=await self._last_frame(unit, rows),
            sketches=sketches,
            framed=fits,
            drawn_from=await self._drawn_from(episode, unit, row),
            said=await self._said(episode, unit, planner) if sketches else None,
            views=await self._views(episode, unit, drawn=sketches),
        )
        spec = self._emit(unit, plan, by, words)
        lines = [line for s in unit.shots for line in s.dialogue]
        node = unit_node(spec, model.model or model.backend_id, lines)
        return CompiledUnit(row=row, unit=unit, plan=plan, spec=spec, node=node, by=by)

    @staticmethod
    def _emit(
        unit: GenerationUnitIR, plan: UnitReferencePlan, by: ModelChoice, words: UnitWords
    ) -> GenerationSpec:
        return emit(
            unit,
            plan.references,
            by.model,
            planner_version=plan.planner_version,
            words=words,
            manner=kept_manner(by.model, by.manner, "generate"),
        )

    async def renewed(self, compiled: Sequence[CompiledUnit]) -> list[CompiledUnit]:
        """The same clips of an episode, asked for the way clips are now, of the model in force:
        what making them again sends. Nothing is written: the clip there is keeps its request."""
        found: list[CompiledUnit] = []
        read: tuple[_Episode, list[models.GenerationUnit]] | None = None
        for clip in compiled:
            row, planner = clip.row, planner_of(clip.row)
            by = await self.route_unit(clip.unit, row, renew=True)
            if tells_the_length(planner):
                if by == clip.by:
                    found.append(clip)
                    continue
            else:
                planner = PLANNER_VERSION
            if read is None:
                read = await self._episode(row.episode_id), await self.units(row.episode_id)
            found.append(await self._ask(read[0], clip.unit, row, by, read[1], planner))
        return found

    async def _filmed(self, row: models.GenerationUnit) -> bool:
        """A clip a person launched, or has a version of to look at or to keep: what they have
        answers the request it was made for, which stays."""
        if row.launched_key or row.status == "approved":
            return True
        t = models.Take
        stmt = select(t.id).where(
            t.unit_id == row.id, t.status.not_in(("rejected", "abandoned", "superseded"))
        )
        return await self.session.scalar(stmt.limit(1)) is not None

    async def _planner(self, unit: GenerationUnitIR, unit_id: UUID) -> str:
        """The way the images of a new clip are chosen, kept for good with it (M9-06)."""
        if self.learning is None:
            return PLANNER_VERSION
        if self._policy is None:
            learned = ReferenceLearning(self.session, self.learning.references)
            self._policy = await learned.policy()
        return self._policy.choose(unit_id, await self._class_of(unit))

    async def _plan(
        self,
        episode: _Episode,
        unit: GenerationUnitIR,
        limits: Limits,
        *,
        planner: str = PLANNER_VERSION,
        overrides: Sequence[ReferenceOverride] = (),
        previous: SpecReference | None = None,
        sketches: Sequence[SpecReference] = (),
        framed: bool = True,
        drawn_from: frozenset[UUID] = frozenset(),
        said: Mapping[UUID, models.Asset] | None = None,
        views: Sequence[SpecReference] = (),
        drawing: bool = False,
    ) -> tuple[UnitReferencePlan, UnitWords]:
        """What goes with a request, and what it says of the canon at that time. `drawing`: a
        key image, not a clip."""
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
        opens = opens_on_key_images(planner)
        # A clip filmed the old way was never told the sheet: its request does not change.
        sheet = episode.sheet if drawing or opens else None
        worn = {} if sheet is None else {k.entity.entity_id: k for k in sheet.worn(first.shot_id)}

        def outfit_of(entity_id: UUID) -> str | None:
            """What they wear in this shot; none: their usual clothes, or only words say it."""
            look = worn.get(entity_id)
            return world.entity(entity_id).outfit if look is None else look.outfit

        members = {
            e.ref.entity_id: UnitMember(
                e,
                outfit=outfit_of(e.ref.entity_id),
                conditions=tuple(world.entity(e.ref.entity_id).visible_conditions),
            )
            for e in entities
        }
        scene = episode.scene_of(unit)
        plan = plan_references(
            unit,
            members,
            time_of_day="day" if scene is None else scene.time_of_day,
            limits=limits,
            config=settings_of(
                planner, self.learning.references if self.learning else None, self.lab
            ),
            planner_version=planner,
            rules=self.production.references,
            style=episode.style,
            previous=previous,
            sketches=sketches,
            framed=framed,
            drawn_from=drawn_from,
            said=None
            if said is None
            else {
                e.ref.entity_id: _voice(e, said[e.ref.entity_id])
                for e in entities
                if e.ref.entity_id in said
            },
            stage_views=views,
            overrides=overrides,
            scopes=await scopes_of(
                self.session, [o.item.asset_id for o in overrides if o.item is not None]
            ),
        )
        shown = {r.item.entity.entity_id for r in plan.references if r.item.entity}
        people = [
            e.name
            for e in entities
            if e.kind in PERSON_KINDS
            and e.ref.entity_id in placed
            and (e.ref.entity_id in shown or not opens)  # else no image of theirs to tell apart
        ]
        words = UnitWords(
            names={e.ref.entity_id: e.name for e in entities},
            looks={
                i: look
                for i in {*placed, first.location.entity_id} - shown
                if (look := look_words(world.entity(i)))
            },
            things={s.slug: s.name for s in world.entities.values() if s.slug and s.name}
            | await self._outfit_names(episode.universe.id, world),
            light="" if scene is None else scene.time_of_day,
            weather="" if scene is None else scene.weather,
            style=" ".join(style_guide(episode.universe.style).split()),
            several=several_people(people, self.lab) if len(people) > 1 else "",
            people=frozenset(e.ref.entity_id for e in entities if e.kind in PERSON_KINDS),
            opens=opens,
            one_drawing=self.lab.one_drawing,
            sharp_set=self.lab.sharp_set,
            sheet=sheet,
            settle_s=self.production.units.settle_s if tells_the_length(planner) else None,
        )
        return plan, words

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

    async def _kept(self, unit_id: UUID) -> models.Asset | None:
        """The clip a person kept for this unit."""
        t, o, a = models.Take, models.GenerationOutput, models.Asset
        found: models.Asset | None = await self.session.scalar(
            select(a)
            .select_from(t)
            .join(o, o.generation_id == t.generation_id)
            .join(a, a.id == func.coalesce(t.clip_asset_id, o.asset_id))
            .where(t.unit_id == unit_id, t.status == "accepted")
            .order_by(t.created_at.desc(), o.index)
            .limit(1)
        )
        return found

    async def _last_frame(
        self, unit: GenerationUnitIR, rows: Sequence[models.GenerationUnit]
    ) -> SpecReference | None:
        """The last image of the clip this one carries on from, once that clip is approved."""
        before = next((r for r in rows if r.key == unit.previous_unit_id), None)
        if before is None or before.status != "approved":
            return None
        if (video := await self._kept(before.id)) is None:
            return None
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

    async def _sketches(
        self, episode: _Episode, unit: GenerationUnitIR
    ) -> tuple[list[SpecReference], bool]:
        """The key images of its shots, once the animatic is approved: what the person said yes
        to is what the clip opens on. And whether they have the frame of the episode: a clip that
        starts from an image alone takes the frame of that image."""
        if episode.row.status in ("draft", "planning", "script_review", "blocking"):
            return [], False
        rows = {s.key: s for s in episode.shots}
        images = await key_images(
            self.session, episode.row, {rows[i].id: "" for i in unit.shot_ids if i in rows}
        )
        found = [
            SpecReference(
                item=ReferenceItem(
                    asset_id=image.asset.id,
                    sha256=image.asset.sha256,
                    media="image",
                    role=RefRole.KEYFRAME,
                    label=sketch_label(shot_id),
                    reason="image clé du storyboard",
                ),
                source="auto",
                scope="temporary",
            )
            for shot_id in unit.shot_ids
            if shot_id in rows and (image := images.get(rows[shot_id].id)) is not None
        ]
        width, height = (int(n) for n in unit.aspect.split(":"))
        gap = self.production.takes.max_ratio_gap
        fits = all(
            image.asset.width
            and image.asset.height
            and abs(image.asset.width * height / (image.asset.height * width) - 1) <= gap
            for image in images.values()
        )
        return found, fits

    async def _said(
        self, episode: _Episode, unit: GenerationUnitIR, planner: str
    ) -> dict[UUID, models.Asset]:
        """How the storyboard says the longest line of each speaker, as last made for it. A line
        written since has no voice yet: another one of theirs in the episode is as good. The clips
        filmed before (`rules-1`) were not sent it: their request does not change."""
        here = _lines(unit.shots)
        if not here or not opens_on_key_images(planner):
            return {}
        elsewhere = _lines(ShotIR.model_validate(s.shot_ir) for s in episode.shots)
        e = models.Entity
        names = {r.id: r.name for r in await self.session.scalars(select(e).where(e.id.in_(here)))}
        done = await marked(self.session, episode.row.id, LINE, statuses=("completed",))
        files = await output_files(self.session, [g.id for g in done])
        said: dict[tuple[str | None, str], models.Asset] = {}
        for g in done:  # newest first
            if g.id in files:
                said.setdefault((_speaker(g), g.spec["prompt"]), files[g.id])
        found = {}
        for who, texts in here.items():
            made = (said.get((names.get(who), t)) for t in [*texts, *elsewhere.get(who, ())])
            if (sound := next((m for m in made if m is not None), None)) is not None:
                found[who] = sound
        return found

    async def _drawn_from(
        self, episode: _Episode, unit: GenerationUnitIR, row: models.GenerationUnit
    ) -> frozenset[UUID]:
        """The images a person had chosen for the drawings of these shots: they are in them
        already, the clip needs no second look. One the studio had chosen, which a person adds
        since, is something they want sent."""
        if not any(o.get("item") for o in row.reference_overrides):
            return frozenset()
        shots = {s.id for s in episode.shots if s.key in unit.shot_ids}
        done = await marked(self.session, episode.row.id, STORYBOARD, statuses=("completed",))
        drawn = (
            SpecReference.model_validate(r)
            for g in done
            if g.shot_id in shots
            for r in g.spec.get("references", [])
        )
        return frozenset(r.item.asset_id for r in drawn if r.source != "auto")

    async def _views(
        self, episode: _Episode, unit: GenerationUnitIR, *, drawn: Sequence[SpecReference] = ()
    ) -> list[SpecReference]:
        """What the camera of the stage sees, for the shots that were given a view and have no
        key image yet: that image is this very view, drawn."""
        done = {r.item.label for r in drawn}
        plates = {
            shot.shot_id: plate
            for shot in unit.shots
            if sketch_label(shot.shot_id) not in done and (plate := episode.view_of(shot))
        }
        if not plates:
            return []
        a = models.Asset
        wanted = [plate.asset_id for plate in plates.values()]
        assets = {
            row.id: row for row in await self.session.scalars(select(a).where(a.id.in_(wanted)))
        }
        return [
            SpecReference(
                item=ReferenceItem(
                    asset_id=plate.asset_id,
                    sha256=assets[plate.asset_id].sha256,
                    media="image",
                    role=RefRole.LOCATION_PLATE,
                    label=view_label(shot_id),
                    reason="vue du plateau donnée au plan",
                ),
                source="auto",
                scope="temporary",
            )
            for shot_id, plate in plates.items()
            if plate.asset_id in assets
        ]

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


__all__ = ["CompiledUnit", "EpisodeCompiler", "Member", "Still", "look_words"]
