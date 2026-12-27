"""From a confirmed post to what became of it (D-06, ADR 0025): the steps of `PublishWorkflow`.

The row says where everything is, so a worker may stop at any time and another go on. One question
rules it: may the post have left? `sent_at` is written right before the request that publishes. A
sending stopped earlier starts over; one stopped later is looked for first. A service that knows
our keys may then be asked again, the same key making one post; otherwise a person looks."""

from __future__ import annotations

import tempfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.db import models
from studio_core.distribution import journal
from studio_core.distribution.base import MediaSource, Outcome, Post, Publisher, Submission
from studio_core.distribution.outcomes import moved, settle
from studio_core.distribution.publications import Publications, due
from studio_core.errors import (
    AccessLost,
    DeliveryError,
    DeliveryRefused,
    DeliveryUnavailable,
    DeliveryUncertain,
    QuotaReached,
)
from studio_core.lab.orchestration import PublishStep
from studio_core.logging import get_logger

if TYPE_CHECKING:
    from studio_core.deps import StudioDeps

log = get_logger("distribution.sending")
END = PublishStep(do="end")


class _TakenBack(Exception):
    """The post was cancelled, or another worker sent it, while the file was going up."""


@dataclass(frozen=True)
class _Going:
    """What leaves, read once and carried without a session."""

    id: UUID
    provider: str
    key: str
    post: Post
    video: str  # storage keys
    thumbnail: str | None
    name: str
    left_at: datetime | None  # an earlier try may have sent it


class Sending:
    def __init__(self, deps: StudioDeps) -> None:
        self.deps = deps
        self.publications = Publications(deps)
        self.accounts = self.publications.accounts
        self.config = self.publications.config
        self.delivery = self.config.delivery

    # ------------------------------------------------------------ what now

    async def next(self, publication_id: UUID) -> PublishStep:
        async with self.deps.db.session() as s:
            row = await s.get(models.Publication, publication_id)
        if row is None:
            return END
        now = datetime.now(UTC)
        if row.state in ("scheduled", "sending"):
            at = _again_at(row) or (due(row) if row.state == "scheduled" else now)
            return PublishStep(do="send", wait_s=max((at - now).total_seconds(), 0))
        if row.state == "sent" and row.external_ref and row.sent_at:
            # As long again as it has been waiting: 20 s, 40 s, 80 s… then every half hour.
            since = (now - row.sent_at).total_seconds()
            wait = min(max(since, self.delivery.first_look_s), self.delivery.slowest_look_s)
            return PublishStep(do="look", wait_s=wait)
        return END

    # ------------------------------------------------------------ sending

    async def send(self, publication_id: UUID) -> None:
        """One try. Whatever happens is written on the row, and `next` reads it."""
        going = await self._begin(publication_id)
        if going is None:
            return
        publisher = self.accounts.publishers.open(going.provider)
        try:
            submission = await self._sent(going, publisher)
        except _TakenBack:
            log.info("distribution.taken_back", publication_id=str(going.id))
        except DeliveryError as exc:
            await self._missed(going, exc)
        else:
            await self._arrived(going, submission)
        finally:
            async with self.deps.db.session() as s:
                journal.exchanged(s, publisher, going.id)

    async def _begin(self, publication_id: UUID) -> _Going | None:
        """The row, checked once more and marked as leaving; None when nothing is to be sent."""
        async with self.deps.db.session() as s:
            row = await self.publications.locked(s, publication_id)
            now = datetime.now(UTC)
            if row.state == "scheduled":
                if now < (_again_at(row) or due(row)):
                    return None
                if row.problem is None and now - due(row) > timedelta(hours=self.delivery.late_h):
                    await self._failed(s, row, "late")
                    return None
            elif row.state != "sending":
                return None
            card = await self.publications.card(s, row)
            if card.fingerprint != row.confirmed_hash or card.file.sha256 != row.file_sha256:
                await self._failed(s, row, "changed")
                return None
            if not self.accounts.publishers.ready(card.account.provider):
                await self._failed(s, row, "key")
                return None
            if row.state == "scheduled":
                row.sent_at = None
                await moved(s, row, "sending")
            name = card.file.meta.get("filename") or f"{row.episode_id.hex}-{row.file_key}.mp4"
            return _Going(
                id=row.id,
                provider=card.account.provider,
                key=row.key,
                post=card.post,
                video=card.file.storage_key,
                thumbnail=card.thumbnail.storage_key if card.thumbnail else None,
                name=str(name),
                left_at=row.sent_at,
            )

    async def _sent(self, going: _Going, publisher: Publisher) -> Submission:
        if going.left_at is None:
            await self._accepted(going, publisher)
        else:
            since = going.left_at - timedelta(seconds=self.delivery.look_back_s)
            async with self.deps.db.session() as s:
                row = await s.get_one(models.Publication, going.id)
                known = await self.publications.known_refs(s, row)
            found = await publisher.find(going.key, going.post, since, known)
            if found is not None:
                return found
            if not publisher.keyed:
                raise DeliveryUncertain("The post is not among the latest of the account")
        async with self._files(going) as media:
            return await publisher.submit(going.post, media, going.key, self._leaving(going))

    async def _accepted(self, going: _Going, publisher: Publisher) -> None:
        """The account is still there, and still takes this post: read now, not last week."""
        found = await publisher.accounts()
        async with self.deps.db.session() as s:
            await self.accounts.keep(s, going.provider, found)
        account = next((a for a in found if a.external_id == going.post.account), None)
        if account is None or account.state == "reconnect":
            raise AccessLost((account and account.said) or "", whose="account")
        refused = publisher.check(going.post, account)
        if refused:
            raise DeliveryRefused(refused[0].message, reason="check", said=False)

    def _leaving(self, going: _Going) -> Any:
        async def leaving() -> None:
            """The last moment to take it back, and the first from which it may be online."""
            async with self.deps.db.session() as s:
                row = await self.publications.locked(s, going.id)
                if (
                    row.state != "sending"
                    or row.key != going.key
                    or row.sent_at != going.left_at  # another worker went on with it
                ):
                    raise _TakenBack
                row.sent_at = row.sent_at or datetime.now(UTC)

        return leaving

    @asynccontextmanager
    async def _files(self, going: _Going) -> AsyncIterator[MediaSource]:
        with tempfile.TemporaryDirectory(prefix="publish-") as tmp:
            video = Path(tmp) / "video.mp4"
            await self.deps.store.download(going.video, video)
            thumbnail = None
            if going.thumbnail is not None:
                thumbnail = Path(tmp) / "thumbnail.jpg"
                await self.deps.store.download(going.thumbnail, thumbnail)
            yield MediaSource(video, going.name, thumbnail)

    async def _arrived(self, going: _Going, submission: Submission) -> None:
        async with self.deps.db.session() as s:
            row = await self.publications.locked(s, going.id)
            if row.key != going.key or row.state not in ("sending", "sent"):
                return  # a message of the service said more meanwhile
            row.external_ref = submission.ref
            row.url = submission.url or row.url
            row.sent_at = row.sent_at or datetime.now(UTC)
            if row.state == "sending":
                row.problem = None
                await moved(s, row, "sent", ref=submission.ref)

    async def _missed(self, going: _Going, exc: DeliveryError) -> None:
        """Why it did not go, and what follows: another try later, or a person."""
        async with self.deps.db.session() as s:
            if isinstance(exc, AccessLost):
                await self._access(s, going, exc)
            row = await self.publications.locked(s, going.id)
            if row.key != going.key or row.state != "sending":
                return
            tries = int((row.problem or {}).get("tries", 0)) + 1
            wait = self.delivery.retry_s * 2 ** (tries - 1)
            asked = float(exc.extra.get("retry_after_s") or 0)
            wait, last = max(wait, asked), tries >= self.delivery.tries
            said = {"said": exc.detail} if exc.extra.get("said", True) else {}
            log.info("distribution.missed", publication_id=str(row.id), code=exc.code, tries=tries)
            if isinstance(exc, DeliveryUncertain) or going.left_at is not None:
                # Refused the second time, it may be because the first one went through.
                over = last or isinstance(exc, (DeliveryRefused, AccessLost))
                row.problem = {"error": "uncertain", "tries": tries, **said}
                if over:
                    await moved(s, row, "attention", error="uncertain")
                else:
                    row.problem["again_at"] = _iso(wait)
                    await moved(s, row, "sending", error="uncertain")
                return
            row.sent_at = None
            later = isinstance(exc, DeliveryUnavailable) or (
                isinstance(exc, QuotaReached) and 0 < asked <= self.delivery.late_h * 3600
            )
            error = _error(exc)
            if later and not last:
                row.problem = {"error": error, "tries": tries, "again_at": _iso(wait), **said}
                await moved(s, row, "scheduled", error=error)
            else:
                await self._failed(s, row, error, **said, **_reason(exc))

    async def _access(self, s: AsyncSession, going: _Going, exc: AccessLost) -> None:
        if exc.extra.get("whose") == "key":
            journal.became(s, "key", provider=going.provider, said=exc.detail)
        else:
            await self.accounts.lost(s, going.provider, going.post.account, exc.detail)

    async def _failed(
        self, s: AsyncSession, row: models.Publication, error: str, **more: Any
    ) -> None:
        row.problem = {"error": error, **more}
        await moved(s, row, "failed", error=error)

    # ------------------------------------------------------------ after

    async def look(self, publication_id: UUID) -> None:
        """What became of it. A service that does not answer is asked again the next time."""
        async with self.deps.db.session() as s:
            row = await s.get(models.Publication, publication_id)
            if row is None or row.state != "sent" or row.external_ref is None:
                return
            ref = row.external_ref
            account = await s.get_one(models.DistributionAccount, row.account_id)
        publisher = self.accounts.publishers.open(account.provider)
        outcome: Outcome | None = None
        said, lost = None, False
        try:
            outcome = await publisher.status(ref)
        except DeliveryError as exc:
            said, lost = exc.detail, exc.extra.get("whose") == "key"
        async with self.deps.db.session() as s:
            journal.exchanged(s, publisher, publication_id)
            if lost:
                journal.became(s, "key", provider=account.provider, said=said)
            row = await self.publications.locked(s, publication_id)
            if row.state != "sent" or row.external_ref != ref:
                return
            if outcome is not None and await settle(s, row, outcome):
                return
            assert row.sent_at is not None  # it left
            if datetime.now(UTC) - row.sent_at > timedelta(hours=self.delivery.give_up_h):
                said = said or (outcome.said if outcome else None)
                row.problem = {"error": "silent", **({"said": said} if said else {})}
                await moved(s, row, "attention", error="silent")

    async def stop(self, publication_id: UUID, code: str) -> None:
        """Something nobody expected, again and again: never leave a post half-way without a
        word."""
        async with self.deps.db.session() as s:
            row = await self.publications.locked(s, publication_id)
            if row.state == "sending" and row.sent_at is not None:
                row.problem = {"error": "uncertain", "said": code}
                await moved(s, row, "attention", error="uncertain")
            elif row.state in ("scheduled", "sending"):
                await self._failed(s, row, "studio", said=code)


def _again_at(row: models.Publication) -> datetime | None:
    at = (row.problem or {}).get("again_at")
    return datetime.fromisoformat(at) if at else None


def _iso(wait_s: float) -> str:
    return (datetime.now(UTC) + timedelta(seconds=wait_s)).isoformat()


def _error(exc: DeliveryError) -> str:
    match exc:
        case AccessLost():
            return "key" if exc.extra.get("whose") == "key" else "access"
        case QuotaReached():
            return "quota"
        case DeliveryUnavailable():
            return "down"
        case DeliveryRefused() if exc.extra.get("reason") == "check":
            return "check"
        case DeliveryRefused() if exc.extra.get("reason") == "duplicate":
            return "duplicate"
        case DeliveryRefused():
            return "refused"
        case _:
            return "unknown"


def _reason(exc: DeliveryError) -> dict[str, str]:
    """A refusal of the studio's own rules is written for the creator, not by a service."""
    return {"message": exc.detail} if _error(exc) == "check" else {}
