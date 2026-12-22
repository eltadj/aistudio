"""Projections: views computed by replaying the ledger (docs/plan.md, section 8).

Reducers are pure functions `reduce(state, event) -> state` over immutable models.
Replaying the same events in canonical order (story_pos, then seq) always yields the same
state; folding a prefix, serialising it (snapshot) and folding the rest yields the same
state as a full replay (property-tested).

`Projector` reads events through `EventStore`, applies retcons, and uses the snapshots
stored in `entity_state_snapshots` at the end of each published episode.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.db import models
from studio_core.ledger.events import (
    AnomalyRecorded,
    CapsuleVersionPublished,
    ConditionChanged,
    CoreAttributeSet,
    EmotionSet,
    EntityCreated,
    FactDeclared,
    KnowledgeGained,
    Moved,
    OutfitChanged,
    PropTransferred,
    PropTransformed,
    RelationshipChanged,
    Retcon,
    StoredEvent,
    SurfaceAttributeSet,
    ThreadOpened,
    ThreadPaidOff,
)
from studio_core.ledger.store import MAIN, EventStore

MAX_POS = (1 << 63) - 1


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Provenance(_Frozen):
    """Where an attribute's current value comes from (golden record)."""

    event_id: UUID
    seq: int
    story_pos: int
    source: dict[str, Any] = {}


class ActiveCondition(_Frozen):
    condition: str
    body_part: str = ""
    side: str = "none"
    visible: bool = True
    since_pos: int

    @property
    def key(self) -> str:
        return condition_key(self.condition, self.body_part, self.side)


class PropForm(_Frozen):
    slug: str
    description: str


class Emotion(_Frozen):
    label: str
    valence: float
    arousal: float


class EntityState(_Frozen):
    entity_id: UUID
    exists: bool = False
    kind: str | None = None
    slug: str | None = None
    name: str | None = None
    description_short: str = ""
    core: dict[str, Any] = {}
    surface: dict[str, Any] = {}
    outfit: str | None = None
    conditions: tuple[ActiveCondition, ...] = ()
    location_id: UUID | None = None
    mark: str | None = None
    holder_id: UUID | None = None  # props: character or location holding it
    form: PropForm | None = None  # props: current form after a transformation
    emotion: Emotion | None = None
    # Capsule version in force (revision 2): the references production may use at this time.
    capsule_version: int | None = None
    capsule_manifest_sha256: str | None = None
    provenance: dict[str, Provenance] = {}
    last_seq: int = 0
    story_pos: int = 0

    @property
    def visible_conditions(self) -> list[ActiveCondition]:
        return [c for c in self.conditions if c.visible]


def condition_key(condition: str, body_part: str, side: str) -> str:
    return f"{condition}.{body_part}.{side}"


def _prov(ev: StoredEvent) -> Provenance:
    return Provenance(event_id=ev.id, seq=ev.seq, story_pos=ev.story_pos, source=ev.source)


def reduce_entity(state: EntityState, ev: StoredEvent) -> EntityState:
    """Apply one event whose subject is `state.entity_id`. Other events leave it unchanged."""
    if ev.subject_id != state.entity_id:
        return state
    e = ev.event
    p = _prov(ev)
    upd: dict[str, Any] = {"last_seq": max(state.last_seq, ev.seq), "story_pos": ev.story_pos}
    prov = dict(state.provenance)
    match e:
        case EntityCreated():
            upd |= {
                "exists": True,
                "kind": e.kind,
                "slug": e.slug,
                "name": e.name,
                "description_short": e.description_short,
                "core": dict(e.core),
            }
            prov["created"] = p
            for attr in e.core:
                prov[f"core.{attr}"] = p
        case CoreAttributeSet():
            upd["core"] = {**state.core, e.attr: e.value}
            prov[f"core.{e.attr}"] = p
        case SurfaceAttributeSet():
            upd["surface"] = {**state.surface, e.attr: e.value}
            prov[f"surface.{e.attr}"] = p
        case OutfitChanged():
            upd["outfit"] = e.outfit_slug
            prov["outfit"] = p
        case ConditionChanged():
            key = condition_key(e.condition, e.body_part, e.side)
            kept = tuple(c for c in state.conditions if c.key != key)
            if e.active:
                kept += (
                    ActiveCondition(
                        condition=e.condition,
                        body_part=e.body_part,
                        side=e.side,
                        visible=e.visible,
                        since_pos=ev.story_pos,
                    ),
                )
                prov[f"condition.{key}"] = p
            else:
                prov.pop(f"condition.{key}", None)
            upd["conditions"] = tuple(sorted(kept, key=lambda c: c.key))
        case Moved():
            upd |= {"location_id": e.location_id, "mark": e.mark}
            prov["location"] = p
            if state.kind == "prop":
                upd["holder_id"] = e.location_id
                prov["holder"] = p
        case PropTransferred():
            upd["holder_id"] = e.to_ref
            prov["holder"] = p
        case PropTransformed():
            upd["form"] = PropForm(slug=e.into_slug, description=e.description)
            prov["form"] = p
        case EmotionSet():
            upd["emotion"] = Emotion(label=e.label, valence=e.valence, arousal=e.arousal)
            prov["emotion"] = p
        case CapsuleVersionPublished():
            upd |= {"capsule_version": e.version, "capsule_manifest_sha256": e.manifest_sha256}
            prov["capsule_version"] = p
        case _:
            pass  # KnowledgeGained, RelationshipChanged…: world-level projections
    upd["provenance"] = prov
    return state.model_copy(update=upd)


def canonical_order(events: Iterable[StoredEvent]) -> list[StoredEvent]:
    return sorted(events, key=lambda ev: (ev.story_pos, ev.seq))


def superseded_ids(events: Iterable[StoredEvent]) -> frozenset[UUID]:
    return frozenset(ev.event.supersedes for ev in events if isinstance(ev.event, Retcon))


def fold_entity(
    entity_id: UUID,
    events: Iterable[StoredEvent],
    initial: EntityState | None = None,
    superseded: frozenset[UUID] = frozenset(),
) -> EntityState:
    state = initial or EntityState(entity_id=entity_id)
    for ev in events:
        if ev.id not in superseded:
            state = reduce_entity(state, ev)
    return state


# ---------------------------------------------------------------- world-level projections
class Fact(_Frozen):
    fact_id: str
    statement: str
    truth: bool
    declared_pos: int


class Relationship(_Frozen):
    a: UUID
    b: UUID
    kind: str
    value: float
    since_pos: int


class OpenThread(_Frozen):
    thread_id: str
    setup: str
    opened_pos: int

    @property
    def opened_episode(self) -> int:
        return self.opened_pos >> 48


class Anomaly(_Frozen):
    rule_id: str
    description: str
    recorded_pos: int


class WorldState(_Frozen):
    """Every projection at one story time: entities, props, knowledge, relations, threads."""

    entities: dict[UUID, EntityState] = {}
    facts: dict[str, Fact] = {}
    beliefs: dict[str, bool] = {}  # "<character_id>|<fact_id>" -> belief
    relationships: dict[str, Relationship] = {}  # "<a>|<b>|<kind>" -> edge (directed)
    threads: dict[str, OpenThread] = {}  # open threads only
    anomalies: tuple[Anomaly, ...] = ()
    last_seq: int = 0

    # ---- views
    def entity(self, entity_id: UUID) -> EntityState:
        return self.entities.get(entity_id) or EntityState(entity_id=entity_id)

    def by_slug(self, slug: str) -> EntityState | None:
        return next((s for s in self.entities.values() if s.slug == slug), None)

    def prop_locations(self) -> dict[UUID, UUID | None]:
        """PropLocations: prop -> holder (character or location)."""
        return {eid: s.holder_id for eid, s in self.entities.items() if s.kind == "prop"}

    def props_at(self, location_id: UUID) -> list[EntityState]:
        """Props lying in a location or held by someone who is there."""
        out = []
        for s in self.entities.values():
            if s.kind != "prop" or s.holder_id is None:
                continue
            holder = self.entities.get(s.holder_id)
            if s.holder_id == location_id or (holder and holder.location_id == location_id):
                out.append(s)
        return sorted(out, key=lambda s: s.slug or "")

    def who_knows(self, fact_id: str) -> dict[UUID, bool]:
        """KnowledgeView: characters who hold a belief about the fact, and the belief."""
        out: dict[UUID, bool] = {}
        for key, belief in self.beliefs.items():
            character, fact = key.split("|", 1)
            if fact == fact_id:
                out[UUID(character)] = belief
        return out

    def relationships_among(self, ids: Iterable[UUID]) -> list[Relationship]:
        wanted = set(ids)
        return [r for r in self.relationships.values() if r.a in wanted and r.b in wanted]

    def open_threads(self, before_episode: int | None = None) -> list[OpenThread]:
        threads = sorted(self.threads.values(), key=lambda t: t.opened_pos)
        if before_episode is None:
            return threads
        return [t for t in threads if t.opened_episode < before_episode]

    def anomalies_for(self, rule_id: str) -> list[Anomaly]:
        return [a for a in self.anomalies if a.rule_id == rule_id]


def reduce_world(world: WorldState, ev: StoredEvent) -> WorldState:
    e = ev.event
    upd: dict[str, Any] = {"last_seq": max(world.last_seq, ev.seq)}
    if ev.subject_id is not None:
        current = world.entity(ev.subject_id)
        nxt = reduce_entity(current, ev)
        if nxt is not current:
            upd["entities"] = {**world.entities, ev.subject_id: nxt}
    match e:
        case FactDeclared():
            fact = Fact(
                fact_id=e.fact_id, statement=e.statement, truth=e.truth, declared_pos=ev.story_pos
            )
            upd["facts"] = {**world.facts, e.fact_id: fact}
        case KnowledgeGained():
            upd["beliefs"] = {**world.beliefs, f"{e.character_id}|{e.fact_id}": e.belief}
        case RelationshipChanged():
            rel = Relationship(a=e.a, b=e.b, kind=e.kind, value=e.value, since_pos=ev.story_pos)
            upd["relationships"] = {**world.relationships, f"{e.a}|{e.b}|{e.kind}": rel}
        case ThreadOpened():
            thread = OpenThread(thread_id=e.thread_id, setup=e.setup, opened_pos=ev.story_pos)
            upd["threads"] = {**world.threads, e.thread_id: thread}
        case ThreadPaidOff():
            upd["threads"] = {k: v for k, v in world.threads.items() if k != e.thread_id}
        case AnomalyRecorded():
            anomaly = Anomaly(
                rule_id=e.rule_id, description=e.description, recorded_pos=ev.story_pos
            )
            upd["anomalies"] = (*world.anomalies, anomaly)
        case _:
            pass
    return world.model_copy(update=upd)


def fold_world(
    events: Iterable[StoredEvent],
    initial: WorldState | None = None,
    superseded: frozenset[UUID] = frozenset(),
) -> WorldState:
    world = initial or WorldState()
    for ev in events:
        if ev.id not in superseded:
            world = reduce_world(world, ev)
    return world


# ---------------------------------------------------------------- database-backed projector
class Projector:
    """Computes projections from the ledger of one universe."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.store = EventStore(session)

    async def _superseded(self, universe_id: UUID, branch: str) -> frozenset[UUID]:
        # Retcons apply whatever their story time: they are corrections of the record.
        retcons = await self.store.read(universe_id, branch, types=["Retcon"])
        return superseded_ids(retcons)

    async def entity_state(
        self,
        universe_id: UUID,
        entity_id: UUID,
        *,
        at: int | None = None,
        branch: str = MAIN,
        use_snapshots: bool = True,
    ) -> EntityState:
        """EntityState as of story time `at` (inclusive; default: the latest)."""
        at = MAX_POS if at is None else at
        superseded = await self._superseded(universe_id, branch)
        snapshot = (
            await self._usable_snapshot(universe_id, entity_id, at, branch)
            if use_snapshots
            else None
        )
        if snapshot is not None:
            initial = EntityState.model_validate(snapshot.state)
            tail = await self.store.read(
                universe_id,
                branch,
                subject_id=entity_id,
                from_pos=snapshot.story_pos + 1,
                to_pos=at,
            )
            return fold_entity(entity_id, tail, initial, superseded)
        events = await self.store.read(universe_id, branch, subject_id=entity_id, to_pos=at)
        return fold_entity(entity_id, events, None, superseded)

    async def world(
        self, universe_id: UUID, *, at: int | None = None, branch: str = MAIN
    ) -> WorldState:
        superseded = await self._superseded(universe_id, branch)
        events = await self.store.read(universe_id, branch, to_pos=MAX_POS if at is None else at)
        return fold_world(events, None, superseded)

    async def worlds(
        self, universe_id: UUID, positions: Iterable[int], *, branch: str = MAIN
    ) -> dict[int, WorldState]:
        """The world at several story times, in one reading of the ledger (the shots of an
        episode)."""
        wanted = sorted(set(positions))
        if not wanted:
            return {}
        superseded = await self._superseded(universe_id, branch)
        events = await self.store.read(universe_id, branch, to_pos=wanted[-1])
        out: dict[int, WorldState] = {}
        world, start = WorldState(), 0
        for pos in wanted:
            end = start
            while end < len(events) and events[end].story_pos <= pos:
                end += 1
            world = fold_world(events[start:end], world, superseded)
            out[pos], start = world, end
        return out

    async def _usable_snapshot(
        self, universe_id: UUID, entity_id: UUID, at: int, branch: str
    ) -> models.EntityStateSnapshot | None:
        """Latest main snapshot at or before `at` that is still exact for this read.

        A snapshot is exact when every event it folded is visible on the branch, no
        visible event of the subject was added afterwards with an earlier story time, and
        no retcon was recorded after it.
        """
        b = await self.store.get_branch(universe_id, branch)
        stmt = (
            select(models.EntityStateSnapshot)
            .where(
                models.EntityStateSnapshot.universe_id == universe_id,
                models.EntityStateSnapshot.branch == MAIN,
                models.EntityStateSnapshot.entity_id == entity_id,
                models.EntityStateSnapshot.story_pos <= at,
            )
            .order_by(models.EntityStateSnapshot.story_pos.desc())
        )
        if branch != MAIN:
            stmt = stmt.where(models.EntityStateSnapshot.last_seq <= b.base_seq)
        snap = (await self.session.execute(stmt.limit(1))).scalar_one_or_none()
        if snap is None:
            return None
        late = await self.store.read(
            universe_id,
            branch,
            subject_id=entity_id,
            to_pos=snap.story_pos,
            after_seq=snap.last_seq,
            limit=1,
        )
        late_retcon = await self.store.read(
            universe_id, branch, types=["Retcon"], after_seq=snap.last_seq, limit=1
        )
        return None if (late or late_retcon) else snap

    async def save_snapshots(
        self, universe_id: UUID, at: int, entity_ids: Sequence[UUID] | None = None
    ) -> int:
        """Store EntityState of every (or the given) entity on main as of `at`."""
        superseded = await self._superseded(universe_id, MAIN)
        events = await self.store.read(universe_id, MAIN, to_pos=at)
        world = fold_world(events, None, superseded)
        targets = entity_ids if entity_ids is not None else list(world.entities)
        count = 0
        for entity_id in targets:
            state = world.entity(entity_id)
            if not state.exists:
                continue
            await self.session.execute(
                delete(models.EntityStateSnapshot).where(
                    models.EntityStateSnapshot.universe_id == universe_id,
                    models.EntityStateSnapshot.branch == MAIN,
                    models.EntityStateSnapshot.entity_id == entity_id,
                    models.EntityStateSnapshot.story_pos == at,
                )
            )
            self.session.add(
                models.EntityStateSnapshot(
                    universe_id=universe_id,
                    branch=MAIN,
                    entity_id=entity_id,
                    story_pos=at,
                    last_seq=world.last_seq,
                    state=state.model_dump(mode="json"),
                )
            )
            count += 1
        await self.session.flush()
        return count
