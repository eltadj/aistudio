"""What waits for a person, all kinds in one queue (docs/plan.md 16 and 17.5; ticket M7-01).

What holds the studio back comes first: the gate of an episode, an Autopilot that stopped, a post
that did not reach its network, then the clips to look at, the canon, and the references. Within a
kind, the oldest first. Read from the database, never stored: a decision taken on any screen
leaves the queue by itself.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, get_args
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.db import models
from studio_core.deps import StudioDeps
from studio_core.ledger.store import MAIN
from studio_core.production.situation import Wait, situation
from studio_core.production.state import Gate
from studio_core.production.take_state import UNDER_WAY

ReviewKind = Literal["gate", "autopilot", "publication", "take", "canon", "reference"]
KINDS: tuple[ReviewKind, ...] = get_args(ReviewKind)  # in the order they are asked

GATES: dict[str, Gate] = {
    "script_review": "script",
    "animatic_review": "animatic",
    "final_review": "final",
}
WAITS: dict[Gate, tuple[Wait, ...]] = {
    "script": ("script_gate",),
    # Images that contradict each other are answered first, on the same panel.
    "animatic": ("animatic_gate", "contradictions", "board_check"),
    "final": ("final_gate", "film_check", "film_notes"),
}
FILMING = ("generating", "final_review")


@dataclass(frozen=True)
class Waiting:
    kind: ReviewKind
    # the episode of a gate, the run, the post, the take, the change set, the capsule item
    id: UUID
    since: datetime


def shown_take(takes: Sequence[models.Take]) -> models.Take | None:
    """The take a person looks at, of a clip's takes, the last first: none while another one is
    being made or repaired."""
    if not takes or takes[0].status in (*UNDER_WAY, "provider_failed"):
        return None
    return next((t for t in takes if t.status == "needs_review"), None)


class ReviewQueue:
    def __init__(self, session: AsyncSession, deps: StudioDeps) -> None:
        self.session = session
        self.deps = deps

    async def find(self, universe_id: UUID | None = None) -> list[Waiting]:
        """Everything that waits, in the order to decide it."""
        found = [
            *await self._gates(universe_id),
            *await self._stops(universe_id),
            *await self._posts(universe_id),
            *await self._takes(universe_id),
            *await self._proposals(universe_id),
            *await self._references(universe_id),
        ]
        return sorted(found, key=lambda w: (KINDS.index(w.kind), w.since, w.id))

    async def _gates(self, universe_id: UUID | None) -> list[Waiting]:
        ep, se, c = models.Episode, models.Series, models.CostLedgerEntry
        # Whatever is asked for an episode writes its price: the last one opened the gate.
        asked = select(func.max(c.created_at)).where(c.episode_id == ep.id).scalar_subquery()
        stmt = (
            select(ep, func.coalesce(asked, ep.created_at))
            .join(se, se.id == ep.series_id)
            .where(ep.status.in_(GATES))
        )
        if universe_id is not None:
            stmt = stmt.where(se.universe_id == universe_id)
        found = []
        for episode, since in (await self.session.execute(stmt)).all():
            now = await situation(self.deps, self.session, episode)
            gate = GATES.get(episode.status)  # read again: the studio may have gone on since
            if gate is not None and now.waits in WAITS[gate]:
                found.append(Waiting("gate", episode.id, since))
        return found

    async def _stops(self, universe_id: UUID | None) -> list[Waiting]:
        r = models.AutopilotRun
        stmt = select(r.id, r.updated_at).where(r.status == "stopped")
        if universe_id is not None:
            stmt = stmt.where(r.universe_id == universe_id)
        rows = (await self.session.execute(stmt)).all()
        return [Waiting("autopilot", run_id, since) for run_id, since in rows]

    async def _posts(self, universe_id: UUID | None) -> list[Waiting]:
        """The studio does not know whether it is online, or it did not leave (ADR 0025)."""
        p = models.Publication
        stmt = select(p.id, p.updated_at).where(p.state.in_(("attention", "failed")))
        if universe_id is not None:
            stmt = stmt.where(p.universe_id == universe_id)
        rows = (await self.session.execute(stmt)).all()
        return [Waiting("publication", post, since) for post, since in rows]

    async def _takes(self, universe_id: UUID | None) -> list[Waiting]:
        """One per clip: the take to look at."""
        t, u, ep, se = models.Take, models.GenerationUnit, models.Episode, models.Series
        stmt = (
            select(u.id)
            .join(ep, ep.id == u.episode_id)
            .join(se, se.id == ep.series_id)
            .where(
                ep.status.in_(FILMING),
                u.status != "approved",
                u.id.in_(select(t.unit_id).where(t.status == "needs_review")),
            )
        )
        if universe_id is not None:
            stmt = stmt.where(se.universe_id == universe_id)
        units = list(await self.session.scalars(stmt))
        if not units:
            return []
        known = await self.deps.takes(self.session).of_units(units)
        shown = [take for i in units if (take := shown_take(known[i])) is not None]
        return [Waiting("take", take.id, take.created_at) for take in shown]

    async def _proposals(self, universe_id: UUID | None) -> list[Waiting]:
        """What a script changes on its episode's branch is decided with the script (gate 1)."""
        cs = models.ChangeSet
        stmt = select(cs.id, cs.created_at).where(
            cs.status == "awaiting_approval", cs.branch == MAIN
        )
        if universe_id is not None:
            stmt = stmt.where(cs.universe_id == universe_id)
        rows = (await self.session.execute(stmt)).all()
        return [Waiting("canon", change_set, since) for change_set, since in rows]

    async def _references(self, universe_id: UUID | None) -> list[Waiting]:
        ci, e = models.CapsuleItem, models.Entity
        stmt = (
            select(ci.id, ci.created_at)
            .join(e, e.id == ci.entity_id)
            .where(ci.status == "candidate", e.lifecycle != "archived")
        )
        if universe_id is not None:
            stmt = stmt.where(e.universe_id == universe_id)
        rows = (await self.session.execute(stmt)).all()
        return [Waiting("reference", item, since) for item, since in rows]


def count(found: Sequence[Waiting]) -> dict[ReviewKind, int]:
    seen = Counter(w.kind for w in found)
    return {kind: seen[kind] for kind in KINDS}


__all__ = ["GATES", "KINDS", "ReviewKind", "ReviewQueue", "Waiting", "count", "shown_take"]
