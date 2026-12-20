"""EventStore: append-only event log with branches (docs/plan.md, section 8).

Visibility: `main` sees its own events; `ep-<n>` sees the events of `main` up to its
`base_seq`, plus its own. Every append locks the branch row (`SELECT … FOR NO KEY UPDATE`) so
that writes to one branch are serialised and `seq` grows in commit order on that branch.

Only `ChangeSetService.apply()` and the publication merge call `append()`: nothing else
writes canon.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import ColumnElement, Select, and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.db import models
from studio_core.db.models import NOT_IN_CANON
from studio_core.errors import InvalidInput, InvalidStateTransition, NotFound
from studio_core.ids import uuid7
from studio_core.ledger.events import (
    EntityCreated,
    EventOp,
    Retcon,
    StoredEvent,
    parse_event,
    payload_json,
)

MAIN = "main"


def episode_branch(number: int) -> str:
    return f"ep-{number}"


def to_stored(row: models.Event) -> StoredEvent:
    return StoredEvent(
        id=row.id,
        seq=row.seq,
        universe_id=row.universe_id,
        branch=row.branch,
        type=row.type,
        subject_id=row.subject_id,
        story_pos=row.story_pos,
        event=parse_event(row.type, row.payload),
        source=row.source,
        change_set_id=row.change_set_id,
        decided_at=row.decided_at,
        superseded_by=row.superseded_by,
    )


class EventStore:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # ------------------------------------------------------------ branches
    async def get_branch(self, universe_id: UUID, name: str) -> models.Branch:
        branch = await self.session.get(models.Branch, (universe_id, name))
        if branch is None:
            raise NotFound(f"branch '{name}' does not exist", universe_id=str(universe_id))
        return branch

    async def lock_branch(self, universe_id: UUID, name: str) -> models.Branch:
        stmt = (
            select(models.Branch)
            .where(models.Branch.universe_id == universe_id, models.Branch.name == name)
            # FOR NO KEY UPDATE: writers to a branch queue up, but inserts that reference the
            # branch (change_sets, events: FOR KEY SHARE through their foreign key) do not
            # conflict with it. FOR UPDATE would deadlock two concurrent proposals.
            .with_for_update(key_share=True)
            .execution_options(populate_existing=True)
        )
        branch = (await self.session.execute(stmt)).scalar_one_or_none()
        if branch is None:
            raise NotFound(f"branch '{name}' does not exist", universe_id=str(universe_id))
        return branch

    async def create_main(self, universe_id: UUID) -> models.Branch:
        branch = models.Branch(universe_id=universe_id, name=MAIN, base_seq=0, status="open")
        self.session.add(branch)
        await self.session.flush()
        return branch

    async def create_branch(self, universe_id: UUID, name: str) -> models.Branch:
        """Fork `name` from the current head of `main` (base_seq = last seq of main)."""
        if name == MAIN:
            raise InvalidInput("main is created with the universe")
        existing = await self.session.get(models.Branch, (universe_id, name))
        if existing is not None:
            raise InvalidInput(f"branch '{name}' already exists")
        # Lock main so that no write to main is in flight while we read its head.
        await self.lock_branch(universe_id, MAIN)
        base = await self.head_seq(universe_id, MAIN)
        branch = models.Branch(universe_id=universe_id, name=name, base_seq=base, status="open")
        self.session.add(branch)
        await self.session.flush()
        return branch

    async def set_branch_status(
        self, universe_id: UUID, name: str, status: Literal["open", "merged", "abandoned"]
    ) -> None:
        branch = await self.lock_branch(universe_id, name)
        branch.status = status
        await self.session.flush()

    def _visible(self, universe_id: UUID, branch: models.Branch) -> ColumnElement[bool]:
        own = and_(models.Event.universe_id == universe_id, models.Event.branch == branch.name)
        if branch.name == MAIN:
            return own
        inherited = and_(
            models.Event.universe_id == universe_id,
            models.Event.branch == MAIN,
            models.Event.seq <= branch.base_seq,
        )
        return or_(own, inherited)

    async def visible_entities_subquery(
        self, universe_id: UUID, branch_name: str
    ) -> Select[UUID | None]:
        """Ids of the entities whose creation is visible on the branch (for IN clauses)."""
        branch = await self.get_branch(universe_id, branch_name)
        return select(models.Event.subject_id).where(
            self._visible(universe_id, branch), models.Event.type == "EntityCreated"
        )

    async def head_seq(self, universe_id: UUID, branch_name: str) -> int:
        """Highest seq visible on the branch (its base_seq when it has no events yet)."""
        branch = await self.get_branch(universe_id, branch_name)
        stmt = select(func.max(models.Event.seq)).where(self._visible(universe_id, branch))
        head = (await self.session.execute(stmt)).scalar_one_or_none()
        return max(int(head or 0), branch.base_seq)

    # ------------------------------------------------------------ reads
    async def read(
        self,
        universe_id: UUID,
        branch_name: str = MAIN,
        *,
        subject_id: UUID | None = None,
        subject_ids: Iterable[UUID] | None = None,
        types: Iterable[str] | None = None,
        from_pos: int | None = None,
        to_pos: int | None = None,
        after_seq: int | None = None,
        max_seq: int | None = None,
        own_only: bool = False,
        order: Literal["story", "seq", "seq_desc"] = "story",
        limit: int | None = None,
    ) -> list[StoredEvent]:
        """Visible events, in story order (story_pos, then seq) unless asked otherwise."""
        branch = await self.get_branch(universe_id, branch_name)
        conds: list[ColumnElement[bool]] = [
            and_(models.Event.universe_id == universe_id, models.Event.branch == branch.name)
            if own_only
            else self._visible(universe_id, branch)
        ]
        if subject_id is not None:
            conds.append(models.Event.subject_id == subject_id)
        if subject_ids is not None:
            conds.append(models.Event.subject_id.in_(list(subject_ids)))
        if types is not None:
            conds.append(models.Event.type.in_(list(types)))
        if from_pos is not None:
            conds.append(models.Event.story_pos >= from_pos)
        if to_pos is not None:
            conds.append(models.Event.story_pos <= to_pos)
        if after_seq is not None:
            conds.append(models.Event.seq > after_seq)
        if max_seq is not None:
            conds.append(models.Event.seq <= max_seq)
        stmt = select(models.Event).where(*conds)
        if order == "story":
            stmt = stmt.order_by(models.Event.story_pos, models.Event.seq)
        elif order == "seq":
            stmt = stmt.order_by(models.Event.seq)
        else:
            stmt = stmt.order_by(models.Event.seq.desc())
        if limit is not None:
            stmt = stmt.limit(limit)
        rows = (await self.session.execute(stmt)).scalars().all()
        return [to_stored(r) for r in rows]

    async def get_event(self, event_id: UUID) -> StoredEvent:
        row = await self.session.get(models.Event, event_id)
        if row is None:
            raise NotFound(f"event {event_id} does not exist")
        return to_stored(row)

    async def entity_visible(self, universe_id: UUID, branch_name: str, entity_id: UUID) -> bool:
        return entity_id in await self.visible_entity_ids(universe_id, branch_name, [entity_id])

    async def visible_entity_ids(
        self, universe_id: UUID, branch_name: str, entity_ids: Iterable[UUID]
    ) -> set[UUID]:
        """The subset of `entity_ids` created by an event visible on the branch."""
        wanted = list(set(entity_ids))
        if not wanted:
            return set()
        branch = await self.get_branch(universe_id, branch_name)
        stmt = select(models.Event.subject_id).where(
            self._visible(universe_id, branch),
            models.Event.type == "EntityCreated",
            models.Event.subject_id.in_(wanted),
        )
        return {r for r in (await self.session.execute(stmt)).scalars() if r is not None}

    async def visible_event(
        self, universe_id: UUID, branch_name: str, event_id: UUID
    ) -> StoredEvent | None:
        branch = await self.get_branch(universe_id, branch_name)
        stmt = select(models.Event).where(
            self._visible(universe_id, branch), models.Event.id == event_id
        )
        row = (await self.session.execute(stmt)).scalar_one_or_none()
        return to_stored(row) if row is not None else None

    # ------------------------------------------------------------ writes
    async def append(
        self,
        universe_id: UUID,
        branch_name: str,
        ops: Sequence[EventOp],
        *,
        source: dict[str, Any],
        change_set_id: UUID | None = None,
        decided_at: datetime | None = None,
    ) -> list[StoredEvent]:
        """Insert events in the caller's transaction. The branch row stays locked until commit.

        `EntityCreated` also registers the entity in `entities` (its id is the op's subject).
        A `Retcon` on `main` marks the superseded event (`superseded_by`); on other branches
        projections apply it dynamically until the branch is merged.
        """
        branch = await self.lock_branch(universe_id, branch_name)
        if branch.status != "open":
            raise InvalidStateTransition(f"branch '{branch_name}' is {branch.status}")
        when = decided_at or datetime.now(UTC)
        rows: list[models.Event] = []
        for op in ops:
            event = op.event
            if isinstance(event, EntityCreated):
                assert op.subject_id is not None
                await self._register_entity(universe_id, branch_name, op.subject_id, event)
            op_source = dict(source)
            if op.source_ref:
                op_source["op_ref"] = op.source_ref
            row = models.Event(
                id=uuid7(),
                universe_id=universe_id,
                branch=branch_name,
                type=event.type,
                subject_id=op.subject_id,
                story_pos=op.pos,
                payload=payload_json(event),
                source=op_source,
                change_set_id=change_set_id,
                decided_at=when,
            )
            self.session.add(row)
            rows.append(row)
            await self.session.flush()  # assigns seq in order
            if isinstance(event, Retcon) and branch_name == MAIN:
                await self.session.execute(
                    update(models.Event)
                    .where(
                        models.Event.id == event.supersedes,
                        models.Event.universe_id == universe_id,
                        models.Event.branch == MAIN,
                    )
                    .values(superseded_by=row.id)
                )
        for row in rows:
            await self.session.refresh(row)
        return [to_stored(r) for r in rows]

    async def copy_to_main(
        self, universe_id: UUID, events: Sequence[StoredEvent], *, merged_from: str
    ) -> list[StoredEvent]:
        """Copy branch events onto `main` in order (publication merge; main must be locked).

        Copies get new ids and seqs; decision time, source and change set are kept, and the
        source records the branch and the original id. A retcon whose target is copied in the
        same merge is pointed at the copy.
        """
        copies: dict[UUID, UUID] = {}
        rows: list[models.Event] = []
        for ev in events:
            payload = payload_json(ev.event)
            if isinstance(ev.event, Retcon) and ev.event.supersedes in copies:
                payload["supersedes"] = str(copies[ev.event.supersedes])
            row = models.Event(
                id=uuid7(),
                universe_id=universe_id,
                branch=MAIN,
                type=ev.type,
                subject_id=ev.subject_id,
                story_pos=ev.story_pos,
                payload=payload,
                source={**ev.source, "merged_from": merged_from, "branch_event_id": str(ev.id)},
                change_set_id=ev.change_set_id,
                decided_at=ev.decided_at,
            )
            self.session.add(row)
            rows.append(row)
            await self.session.flush()
            copies[ev.id] = row.id
            if isinstance(ev.event, Retcon):
                await self.session.execute(
                    update(models.Event)
                    .where(
                        models.Event.id == UUID(payload["supersedes"]),
                        models.Event.universe_id == universe_id,
                        models.Event.branch == MAIN,
                    )
                    .values(superseded_by=row.id)
                )
        for row in rows:
            await self.session.refresh(row)
        return [to_stored(r) for r in rows]

    async def _register_entity(
        self, universe_id: UUID, branch_name: str, entity_id: UUID, ev: EntityCreated
    ) -> None:
        """The entity row of an `EntityCreated`: a new one, or the draft it promotes.

        It enters the canon as `canonical` on main, `approved` on an episode branch (it
        becomes canonical when the branch is published). Only change sets reach this.
        """
        lifecycle = "canonical" if branch_name == MAIN else "approved"
        existing = await self.session.get(models.Entity, entity_id)
        if existing is not None and (
            existing.universe_id != universe_id or existing.lifecycle not in NOT_IN_CANON
        ):
            raise InvalidInput(f"entity {entity_id} already exists")
        clash = (
            await self.session.execute(
                select(models.Entity.id).where(
                    models.Entity.universe_id == universe_id,
                    models.Entity.slug == ev.slug,
                    models.Entity.lifecycle != "archived",
                    models.Entity.id != entity_id,
                )
            )
        ).first()
        if clash is not None:
            raise InvalidInput(f"an entity with slug '{ev.slug}' already exists")
        if existing is not None:
            if existing.kind != ev.kind:
                raise InvalidInput(f"entity {entity_id} is a {existing.kind}, not a {ev.kind}")
            existing.slug, existing.name = ev.slug, ev.name
            existing.description_short = ev.description_short
            existing.lifecycle = lifecycle
        else:
            self.session.add(
                models.Entity(
                    id=entity_id,
                    universe_id=universe_id,
                    kind=ev.kind,
                    slug=ev.slug,
                    name=ev.name,
                    description_short=ev.description_short,
                    lifecycle=lifecycle,
                )
            )
        await self.session.flush()


async def create_universe(
    session: AsyncSession,
    *,
    slug: str,
    name: str,
    bible_md: str = "",
    style: dict[str, Any] | None = None,
    config: dict[str, Any] | None = None,
) -> models.Universe:
    """A universe always comes with its `main` branch."""
    clash = (
        await session.execute(select(models.Universe.id).where(models.Universe.slug == slug))
    ).first()
    if clash is not None:
        raise InvalidInput(f"a universe with slug '{slug}' already exists", field="slug")
    universe = models.Universe(
        slug=slug, name=name, bible_md=bible_md, style=style or {}, config=config or {}
    )
    session.add(universe)
    await session.flush()
    await EventStore(session).create_main(universe.id)
    return universe
