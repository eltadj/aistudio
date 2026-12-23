"""The life of a take (docs/plan.md 13; ticket M5-02).

A take is the production view of a generation: its provider job lives in `generations`, its
own state says what the studio made of the clip. `move` is the only way to change it: a
transition that is not listed raises. A repair never changes a take, it makes a child.

A person may come back on a decision: a refused or replaced take can be accepted again.
"""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.db import models
from studio_core.errors import InvalidStateTransition
from studio_core.logging import get_logger
from studio_core.realtime import StreamEvent, publish

TakeStatus = Literal[
    "queued",
    "submitted",
    "budget_blocked",
    "running",
    "provider_failed",
    "abandoned",
    "stored",
    "perceiving",
    "failed_qc",
    "needs_review",
    "accepted",
    "repairing",
    "rejected",
    "superseded",
]

TRANSITIONS: dict[str, frozenset[str]] = {
    # stored at once: a voice said again comes with the answer, without a job to follow
    "queued": frozenset({"submitted", "stored", "budget_blocked", "provider_failed", "abandoned"}),
    "budget_blocked": frozenset({"queued", "abandoned"}),
    "submitted": frozenset({"running", "stored", "provider_failed", "abandoned"}),
    "running": frozenset({"stored", "provider_failed", "abandoned"}),
    "provider_failed": frozenset({"queued", "abandoned"}),  # the same take, tried again
    "stored": frozenset({"perceiving", "superseded"}),
    "perceiving": frozenset({"failed_qc", "needs_review", "accepted", "stored"}),
    "failed_qc": frozenset({"repairing", "needs_review"}),
    "needs_review": frozenset({"accepted", "rejected", "repairing", "superseded"}),
    "repairing": frozenset({"superseded", "needs_review"}),
    "accepted": frozenset({"superseded", "rejected", "repairing"}),
    "rejected": frozenset({"accepted", "repairing"}),
    "superseded": frozenset({"accepted", "rejected"}),
    "abandoned": frozenset(),
}

# States in which a take still moves by itself.
UNDER_WAY = ("queued", "submitted", "running", "stored", "perceiving", "failed_qc", "repairing")
# A clip exists: it can be watched, chosen, assembled.
WATCHABLE = (
    "stored",
    "perceiving",
    "failed_qc",
    "needs_review",
    "accepted",
    "repairing",
    "rejected",
    "superseded",
)

log = get_logger("production.takes")

# What the job of a take says about the take (`generations.status`).
_OF_JOB: dict[str, TakeStatus] = {
    "submitted": "submitted",
    "running": "running",
    "completed": "stored",
    "failed": "provider_failed",
    "budget_blocked": "budget_blocked",
    "cancelled": "abandoned",
}


async def move(
    session: AsyncSession, take: models.Take, to: TakeStatus, *, universe_id: UUID, episode_id: UUID
) -> None:
    if to not in TRANSITIONS[take.status]:
        raise InvalidStateTransition(
            f"take {take.id} is {take.status}; it cannot become {to}",
            take_id=str(take.id),
            status=take.status,
        )
    before, take.status = take.status, to
    await session.flush()
    await told(session, take, universe_id=universe_id, episode_id=episode_id)
    log.info("take.moved", take_id=str(take.id), before=before, status=to)


async def told(
    session: AsyncSession, take: models.Take, *, universe_id: UUID, episode_id: UUID
) -> None:
    """The console reads this take again, once the session commits."""
    await publish(
        session,
        StreamEvent(
            type="take.updated",
            universe_id=universe_id,
            data={
                "take_id": str(take.id),
                "unit_id": str(take.unit_id),
                "episode_id": str(episode_id),
                "status": take.status,
            },
        ),
    )


async def follow_job(session: AsyncSession, generation: models.Generation) -> None:
    """The take of a generation goes where its provider job goes."""
    if generation.episode_id is None:
        return
    to = _OF_JOB.get(generation.status)
    if to is None:
        return
    take = await session.scalar(
        select(models.Take).where(models.Take.generation_id == generation.id).with_for_update()
    )
    if take is None or to not in TRANSITIONS[take.status]:
        return  # a key image, a voice; or the take has gone further
    await move(
        session,
        take,
        to,
        universe_id=generation.universe_id,
        episode_id=generation.episode_id,
    )


__all__ = ["TRANSITIONS", "UNDER_WAY", "WATCHABLE", "TakeStatus", "follow_job", "move", "told"]
