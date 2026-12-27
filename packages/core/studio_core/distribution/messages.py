"""What a publishing service tells the studio by itself (D-04, ADR 0025).

The door is public, so nothing is read before the signature, nothing is done twice, and a message
never makes anything leave: it says what became of a post the studio sent, or that an account must
be looked at."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.db import models
from studio_core.distribution import journal, signed, zernio
from studio_core.distribution.accounts import Accounts
from studio_core.distribution.base import Message
from studio_core.distribution.outcomes import settle
from studio_core.errors import BadSignature, NotFound, StudioError
from studio_core.logging import get_logger

if TYPE_CHECKING:
    from studio_core.deps import StudioDeps
    from studio_core.settings import Settings

log = get_logger("distribution.messages")


@dataclass(frozen=True)
class Heard:
    """What the message moved: whoever waits for this post is woken."""

    publication_id: UUID | None = None
    new: bool = True


class Messages:
    def __init__(self, deps: StudioDeps, settings: Settings) -> None:
        self.accounts = Accounts(deps)
        self.deps = deps
        self.max_age_s = self.accounts.config.delivery.message_age_s
        self.secret = settings.zernio_webhook_secret

    async def zernio(self, headers: Mapping[str, str], body: bytes) -> Heard:
        if self.secret is None:
            raise NotFound("no message is expected here")
        now = datetime.now(UTC)
        message_id = signed.verify(headers, body, self.secret, now=now, max_age_s=self.max_age_s)
        message = _read(body)
        async with self.deps.db.session() as s:
            row = await self._post_of(s, message)
            data = {
                "kind": message.kind,
                "ref": message.ref,
                "outcome": message.outcome.model_dump(mode="json") if message.outcome else None,
                "publication_id": str(row.id) if row else None,
            }
            if await journal.heard(s, zernio.PROVIDER, message_id, data) is None:
                return Heard(new=False)
            if row is not None and message.outcome is not None:
                if row.external_ref is None:  # the answer to the sending was lost
                    row.external_ref = message.ref
                await settle(s, row, message.outcome)
        if message.accounts:
            await self._accounts()
        log.info("distribution.message", kind=message.kind, publication_id=data["publication_id"])
        return Heard(publication_id=row.id if row else None)

    async def _post_of(self, s: AsyncSession, message: Message) -> models.Publication | None:
        p = models.Publication
        known = [p.key == message.key] if message.key else []
        known += [p.external_ref == message.ref] if message.ref else []
        if not known:
            return None
        found: models.Publication | None = await s.scalar(
            select(p).where(or_(*known)).with_for_update().limit(1)
        )
        return found

    async def _accounts(self) -> None:
        """An account was connected or lost: their list is read again, never the message's word."""
        try:
            await self.accounts.check(zernio.PROVIDER)
        except StudioError as exc:  # said on the page of the accounts, not to the service
            log.warning("distribution.accounts_unread", reason=exc.detail)


def _read(body: bytes) -> Message:
    try:
        found = json.loads(body)
    except ValueError as exc:
        raise BadSignature("The message cannot be read") from exc
    if not isinstance(found, dict):
        raise BadSignature("The message cannot be read")
    return zernio.message_of(found)
