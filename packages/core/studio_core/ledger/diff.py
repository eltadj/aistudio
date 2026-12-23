"""What a change set changes in the canon (docs/plan.md 17.5 S16; ticket M7-04): every event it
proposes, beside the event that set the same thing until now. Both are events, so one sentence
says either of them, and the one before tells since when it was true.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.db import models
from studio_core.ledger.events import (
    AnyEvent,
    CoreAttributeSet,
    EntityCreated,
    EventOp,
    FactDeclared,
    KnowledgeGained,
    Retcon,
    StoredEvent,
    ThreadPaidOff,
    conflict_keys,
    referenced_entities,
)
from studio_core.ledger.projections import canonical_order, superseded_ids
from studio_core.ledger.store import EventStore


@dataclass(frozen=True, slots=True)
class CanonChange:
    pos: int  # story time from which it is true
    subject_id: UUID | None
    event: AnyEvent
    before: AnyEvent | None = None  # what was true until then (None: nothing was said)
    since: int | None = None  # story time from which that was true


def _said(ev: StoredEvent, op: EventOp) -> AnyEvent | None:
    """What a stored event says of the thing `op` writes, in the words of `op`; None if it is
    about something else."""
    if isinstance(op.event, CoreAttributeSet) and isinstance(ev.event, EntityCreated):
        # The profile an entity enters the canon with is written in its creation.
        if ev.subject_id != op.subject_id or op.event.attr not in ev.event.core:
            return None
        return CoreAttributeSet(attr=op.event.attr, value=ev.event.core[op.event.attr])
    if conflict_keys(ev.subject_id, ev.event) & conflict_keys(op.subject_id, op.event):
        return ev.event
    return None


def diff(ops: Sequence[EventOp], events: Iterable[StoredEvent]) -> list[CanonChange]:
    """The changes of `ops`, in story order, against the events of the canon they enter (with
    its retcons: what one replaced is no longer true)."""
    by_id = {e.id: e for e in events}
    replaced_ids = superseded_ids(by_id.values())
    known = canonical_order(e for e in by_id.values() if e.id not in replaced_ids)
    changes: list[CanonChange] = []
    for op in sorted(ops, key=lambda o: o.pos):
        before: tuple[AnyEvent, int] | None = None
        if isinstance(op.event, Retcon):
            replaced = by_id.get(op.event.supersedes)
            before = (replaced.event, replaced.story_pos) if replaced else None
        elif not isinstance(op.event, EntityCreated):
            for ev in known:
                if ev.story_pos > op.pos:
                    break
                if (said := _said(ev, op)) is not None:
                    before = (said, ev.story_pos)
        changes.append(
            CanonChange(
                pos=op.pos,
                subject_id=op.subject_id,
                event=op.event,
                before=before[0] if before else None,
                since=before[1] if before else None,
            )
        )
    return changes


@dataclass(frozen=True, slots=True)
class CanonDiff:
    changes: list[CanonChange]
    facts: dict[str, str]  # what each fact they name says

    @property
    def entities(self) -> set[UUID]:
        """Everyone and everything the changes speak of."""
        ids = {c.subject_id for c in self.changes if c.subject_id is not None}
        for change in self.changes:
            for event in (change.event, change.before):
                ids |= referenced_entities(event) if event is not None else set()
        return ids


async def changes_of(session: AsyncSession, change_set: models.ChangeSet) -> CanonDiff:
    """What a change set changes, or changed: once applied, it is compared with the canon as it
    was before it."""
    ops = [EventOp.model_validate(op) for op in change_set.ops]
    types = {op.event.type for op in ops} | {"Retcon"}
    if any(isinstance(op.event, CoreAttributeSet) for op in ops):
        types.add("EntityCreated")
    if any(isinstance(op.event, ThreadPaidOff) for op in ops):
        types.add("ThreadOpened")
    if any(isinstance(op.event, KnowledgeGained) for op in ops):
        types.add("FactDeclared")
    retconned = [op.event.supersedes for op in ops if isinstance(op.event, Retcon)]
    e = models.Event
    first = await session.scalar(select(func.min(e.seq)).where(e.change_set_id == change_set.id))
    store = EventStore(session)
    events = await store.read(
        change_set.universe_id,
        change_set.branch,
        types=types,
        max_seq=first - 1 if first is not None else None,
    )
    for event_id in retconned:
        found = await store.visible_event(change_set.universe_id, change_set.branch, event_id)
        if found is not None:
            events.append(found)
    said = [*(e.event for e in events), *(op.event for op in ops)]
    return CanonDiff(
        changes=diff(ops, events),
        facts={e.fact_id: e.statement for e in said if isinstance(e, FactDeclared)},
    )
