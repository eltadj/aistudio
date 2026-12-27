"""What was asked of the publishing services, answered and decided (ADR 0025): only ever added to.

An adapter never puts a key, a signed address or a header in an `Exchange`; this module writes what
it gives, and reads back the last quota a service announced."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.db import models
from studio_core.distribution.base import Exchange, Publisher, Quota

STUDIO = "studio"  # who acts when nobody asked for anything


def exchanged(
    s: AsyncSession,
    publisher: Publisher,
    publication_id: UUID | None = None,
    *,
    actor: str = STUDIO,
) -> None:
    """Everything this task said to the service, and what it answered."""
    s.add_all(
        models.PublicationEvent(
            publication_id=publication_id,
            kind="exchange",
            provider=publisher.provider,
            actor=actor,
            data=_exchange(e),
        )
        for e in publisher.exchanges
    )
    publisher.exchanges.clear()


def _exchange(e: Exchange) -> dict[str, Any]:
    data: dict[str, Any] = {
        "asked": e.asked,
        "status": e.status,
        "request": dict(e.request),
        "answer": dict(e.answer),
    }
    if e.quota is not None:
        data["quota"] = e.quota.model_dump(mode="json")
    return data


def decided(s: AsyncSession, publication_id: UUID, actor: str, what: str, **more: Any) -> None:
    """A person did this."""
    s.add(
        models.PublicationEvent(
            publication_id=publication_id, kind="decision", actor=actor, data={"what": what, **more}
        )
    )


def became(
    s: AsyncSession,
    state: str,
    *,
    publication_id: UUID | None = None,
    provider: str | None = None,
    **more: Any,
) -> None:
    """A post, or what the studio knows of a service, changed."""
    s.add(
        models.PublicationEvent(
            publication_id=publication_id,
            kind="state",
            provider=provider,
            actor=STUDIO,
            data={"state": state, **more},
        )
    )


async def heard(
    s: AsyncSession, provider: str, message_id: str, data: Mapping[str, Any]
) -> int | None:
    """A message of a service, written once: None when it was there already."""
    e = models.PublicationEvent
    stmt = (
        insert(e)
        .values(
            kind="message", provider=provider, external_id=message_id, actor=provider, data=data
        )
        .on_conflict_do_nothing(index_elements=[e.provider, e.external_id])
        .returning(e.id)
    )
    written: int | None = await s.scalar(stmt)
    return written


async def quotas(s: AsyncSession, providers: Iterable[str]) -> dict[str, Quota]:
    """What each service last said it still takes."""
    e, found = models.PublicationEvent, {}
    for provider in providers:
        said = await s.scalar(
            select(e.data["quota"])
            .where(e.provider == provider, e.kind == "exchange", e.data.has_key("quota"))
            .order_by(e.id.desc())
            .limit(1)
        )
        if said is not None:
            found[provider] = Quota.model_validate(said)
    return found
