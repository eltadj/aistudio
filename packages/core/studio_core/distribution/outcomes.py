"""What became of a post, written on its row (D-04, D-06): the same way whether the studio asked or
the service told, and only forwards."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.db import models
from studio_core.distribution import journal
from studio_core.distribution.base import Outcome
from studio_core.realtime import StreamEvent, publish

# Where a post may still learn something. A failure too: the service may have tried again.
OPEN = ("sending", "sent", "attention", "failed")


async def moved(s: AsyncSession, row: models.Publication, state: str, **more: str | None) -> None:
    """The row changes state, the journal says so and the screens read it again."""
    row.state = state
    row.updated_at = datetime.now(UTC)
    journal.became(s, state, publication_id=row.id, provider=None, **more)
    account = await s.get_one(models.DistributionAccount, row.account_id)
    await publish(
        s,
        StreamEvent(
            type="publication.updated",
            universe_id=row.universe_id,
            data={
                "id": str(row.id),
                "episode_id": str(row.episode_id),
                "network": account.network,
                "state": state,
            },
        ),
    )


async def settle(s: AsyncSession, row: models.Publication, outcome: Outcome) -> bool:
    """False when it changes nothing: said twice, or too late to matter."""
    if row.state not in OPEN:
        return False
    now = datetime.now(UTC)
    if outcome.state == "published":
        row.url = outcome.url or row.url
        row.published_at = outcome.at or now
        row.problem = None
        await moved(s, row, "published", url=row.url, ref=row.external_ref)
        return True
    if outcome.over:  # failed, or taken back at the service without the studio
        if row.state == "failed":
            return False
        error = "withdrawn" if outcome.state == "cancelled" else outcome.error or "unknown"
        row.problem = {"error": error, **({"said": outcome.said} if outcome.said else {})}
        if error == "access":  # its next posts would fail the same way
            a = models.DistributionAccount
            await s.execute(
                update(a)
                .where(a.id == row.account_id, a.state != "gone")
                .values(state="reconnect", checked_at=now)
            )
        await moved(s, row, "failed", error=error, ref=row.external_ref)
        return True
    if row.state in ("sending", "attention"):  # it is there, and the network works on it
        row.problem = None
        await moved(s, row, "sent", ref=row.external_ref)
        return True
    return False
