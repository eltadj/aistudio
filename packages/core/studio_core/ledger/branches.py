"""Publication merge of an episode branch into `main` (docs/plan.md, section 8).

In one transaction: lock `main`, then the branch; compare every branch event with the events
`main` received after the branch's `base_seq`. Two events conflict when they write the same
(subject, attribute) pair (`conflict_keys`). Any conflict stops the merge with
`BranchConflict`, listing the pairs so a human can resolve them (retcon on the branch, or
abandon it); nothing is written. Without conflict the branch events are copied onto `main`,
`EpisodePublished` is emitted at the end of the episode, the branch is marked `merged`, and
entity snapshots are stored for the end of the episode.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from uuid import UUID

from pydantic import BaseModel, ConfigDict
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.db import models
from studio_core.errors import BranchConflict, InvalidInput, InvalidStateTransition
from studio_core.ir.base import end_of_episode
from studio_core.ledger.events import EpisodePublished, EventOp, StoredEvent, conflict_keys
from studio_core.ledger.projections import Projector
from studio_core.ledger.store import MAIN, EventStore
from studio_core.logging import get_logger

log = get_logger(__name__)
_EPISODE_BRANCH = re.compile(r"^ep-(\d+)$")


class MergeConflict(BaseModel):
    model_config = ConfigDict(frozen=True)

    subject: str
    attribute: str
    branch_event_id: UUID
    branch_type: str
    main_event_id: UUID
    main_seq: int
    main_type: str


class MergeResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    branch: str
    copied: int
    published_event_id: UUID
    snapshot_pos: int
    snapshots: int


def episode_number(branch: str) -> int | None:
    m = _EPISODE_BRANCH.match(branch)
    return int(m.group(1)) if m else None


def find_merge_conflicts(
    branch_events: Sequence[StoredEvent], main_events: Sequence[StoredEvent]
) -> list[MergeConflict]:
    taken: dict[tuple[str, str], StoredEvent] = {}
    for ev in main_events:
        for key in conflict_keys(ev.subject_id, ev.event):
            taken.setdefault(key, ev)
    conflicts: list[MergeConflict] = []
    for ev in branch_events:
        for key in sorted(conflict_keys(ev.subject_id, ev.event)):
            if key in taken:
                other = taken[key]
                conflicts.append(
                    MergeConflict(
                        subject=key[0],
                        attribute=key[1],
                        branch_event_id=ev.id,
                        branch_type=ev.type,
                        main_event_id=other.id,
                        main_seq=other.seq,
                        main_type=other.type,
                    )
                )
    return conflicts


class BranchService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.store = EventStore(session)

    async def preview_merge(self, universe_id: UUID, branch: str) -> list[MergeConflict]:
        """Conflicts a publication would hit now (read-only, no lock)."""
        b = await self.store.get_branch(universe_id, branch)
        own = await self.store.read(universe_id, branch, own_only=True, order="seq")
        later = await self.store.read(universe_id, MAIN, after_seq=b.base_seq, order="seq")
        return find_merge_conflicts(own, later)

    async def behind(self, universe_id: UUID, branch: str) -> int:
        """How many events `main` received since the branch last read it."""
        b = await self.store.get_branch(universe_id, branch)
        return len(await self.store.read(universe_id, MAIN, after_seq=b.base_seq, order="seq"))

    async def catch_up(self, universe_id: UUID, branch: str) -> list[MergeConflict]:
        """The branch reads `main` as it is now: a character made since is there to play. Only
        when nothing it says contradicts what `main` received; the conflicts otherwise, and the
        branch stays as it was."""
        b = await self.store.get_branch(universe_id, branch)
        later = await self.store.read(universe_id, MAIN, after_seq=b.base_seq, order="seq")
        if branch == MAIN or b.status != "open" or not later:
            return []
        b = await self.store.lock_branch(universe_id, branch)
        own = await self.store.read(universe_id, branch, own_only=True, order="seq")
        if conflicts := find_merge_conflicts(own, later):
            return conflicts
        b.base_seq = later[-1].seq
        await self.session.flush()
        log.info("branch.caught_up", branch=branch, events=len(later))
        return []

    async def publish(
        self,
        universe_id: UUID,
        branch: str,
        *,
        author: str,
        episode_id: UUID | None = None,
    ) -> MergeResult:
        if branch == MAIN:
            raise InvalidInput("main cannot be published into itself")
        await self.store.lock_branch(universe_id, MAIN)
        b = await self.store.lock_branch(universe_id, branch)
        if b.status != "open":
            raise InvalidStateTransition(f"branch '{branch}' is {b.status}")
        own = await self.store.read(universe_id, branch, own_only=True, order="seq")
        later = await self.store.read(universe_id, MAIN, after_seq=b.base_seq, order="seq")
        conflicts = find_merge_conflicts(own, later)
        if conflicts:
            log.info("branch.merge_conflicted", branch=branch, conflicts=len(conflicts))
            raise BranchConflict(
                f"branch '{branch}' conflicts with main on {len(conflicts)} attribute(s)",
                branch=branch,
                conflicts=[c.model_dump(mode="json") for c in conflicts],
            )

        copies = await self.store.copy_to_main(universe_id, own, merged_from=branch)
        number = episode_number(branch)
        if number is not None:
            pos = end_of_episode(number)
        else:
            pos = max((ev.story_pos for ev in own), default=0)
        (published,) = await self.store.append(
            universe_id,
            MAIN,
            [EventOp(story_pos=pos, event=EpisodePublished(episode_id=episode_id, branch=branch))],
            source={"kind": "human", "ref": author},
        )
        b.status = "merged"
        await self._set_lifecycle(own, "approved", "canonical")
        await self.session.flush()
        snapshots = await Projector(self.session).save_snapshots(universe_id, pos)
        log.info("branch.merged", branch=branch, copied=len(copies), snapshots=snapshots)
        return MergeResult(
            branch=branch,
            copied=len(copies),
            published_event_id=published.id,
            snapshot_pos=pos,
            snapshots=snapshots,
        )

    async def _set_lifecycle(self, events: Sequence[StoredEvent], before: str, after: str) -> None:
        """Entities created on the branch: canonical once it is published (revision 2)."""
        ids = [ev.subject_id for ev in events if ev.type == "EntityCreated" and ev.subject_id]
        if ids:
            await self.session.execute(
                update(models.Entity)
                .where(models.Entity.id.in_(ids), models.Entity.lifecycle == before)
                .values(lifecycle=after)
            )

    async def abandon(self, universe_id: UUID, branch: str) -> None:
        if branch == MAIN:
            raise InvalidInput("main cannot be abandoned")
        b = await self.store.lock_branch(universe_id, branch)
        if b.status != "open":
            raise InvalidStateTransition(f"branch '{branch}' is {b.status}")
        b.status = "abandoned"
        # Entities that entered the canon on this branch only go back to the Lab.
        await self._set_lifecycle(
            await self.store.read(universe_id, branch, own_only=True, types=["EntityCreated"]),
            "approved",
            "draft",
        )
        await self.session.flush()
