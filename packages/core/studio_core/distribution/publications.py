"""What goes to each account (D-06, ADR 0025): one row per exact file and account, prepared and
changed freely, then confirmed by a person.

The confirmation is of an exact thing: the account, the file, the thumbnail, the words, the
visibility and the hour (`fingerprint`). Any change asks for it again, and the worker compares it
once more before anything leaves. A post that failed starts again under a new key; one that may be
online never does before a person has looked."""

from __future__ import annotations

import hashlib
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, cast
from uuid import UUID, uuid4

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.db import models
from studio_core.distribution import journal
from studio_core.distribution.accounts import Accounts, of_row
from studio_core.distribution.base import Network, Post, Refusal, Visibility
from studio_core.distribution.files import facts
from studio_core.distribution.outcomes import moved
from studio_core.distribution.rules import format_of, refusals, units
from studio_core.errors import (
    AlreadyExists,
    InvalidInput,
    InvalidStateTransition,
    NotFound,
    StudioError,
)
from studio_core.production.script import episode_row, story_of
from studio_core.providers.base import canonical_json

if TYPE_CHECKING:
    from studio_core.deps import StudioDeps

# States where the post is, or may be, on its network: the same file goes there again only if a
# person says so.
THERE = ("sending", "sent", "published", "attention")
WAITING = ("scheduled", "sending", "sent")  # the worker has something to do


class PostSettings(BaseModel):
    """What a network is told beside the words. In `publications.settings`."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    tags: tuple[str, ...] = ()
    visibility: Visibility = "public"
    ai_generated: bool = True
    made_for_kids: bool | None = None
    thumbnail_at_s: float | None = Field(default=None, ge=0)  # None: the network chooses


class Changes(BaseModel):
    """What a person changes on a card; what is not given stays."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    file_key: str | None = None
    title: str | None = None
    body: str | None = None
    tags: list[str] | None = None
    visibility: Visibility | None = None
    ai_generated: bool | None = None
    made_for_kids: bool | None = None
    thumbnail_at_s: float | None = Field(default=None, ge=0)
    due_at: AwareDatetime | None = None


@dataclass(frozen=True)
class Card:
    """A row with what it names, and what its network would refuse of it."""

    row: models.Publication
    account: models.DistributionAccount
    file: models.Asset
    thumbnail: models.Asset | None
    post: Post
    refusals: Sequence[Refusal]
    fingerprint: str


def key_of(publication_id: UUID, attempt: int) -> str:
    return f"studio-{publication_id.hex}-{attempt}"


def fingerprint(
    row: models.Publication, account: models.DistributionAccount, thumbnail: models.Asset | None
) -> str:
    """Of everything the creator reads before saying yes."""
    said = {
        "account": [account.provider, account.external_id],
        "file": row.file_sha256,
        "thumbnail": thumbnail.sha256 if thumbnail else None,
        "title": row.title,
        "body": row.body,
        "settings": PostSettings.model_validate(row.settings).model_dump(mode="json"),
        "due_at": row.due_at.astimezone(UTC).isoformat() if row.due_at else None,
    }
    return hashlib.sha256(canonical_json(said).encode()).hexdigest()


def due(row: models.Publication) -> datetime:
    """The hour a confirmed post leaves; without one, as soon as it is confirmed."""
    at = row.due_at or row.confirmed_at
    assert at is not None  # only asked of a confirmed row
    return at


async def waiting(s: AsyncSession) -> list[UUID]:
    """Everything a workflow should be busy with."""
    p = models.Publication
    return list(await s.scalars(select(p.id).where(p.state.in_(WAITING)).order_by(p.created_at)))


class Publications:
    def __init__(self, deps: StudioDeps) -> None:
        self.deps = deps
        self.accounts = Accounts(deps)
        self.config = self.accounts.config

    # ------------------------------------------------------------ reading

    async def of_episode(self, s: AsyncSession, episode_id: UUID) -> list[Card]:
        """The cards of an episode, in the order of the networks; those put aside are not there."""
        p = models.Publication
        rows = await s.scalars(
            select(p)
            .where(p.episode_id == episode_id, p.state != "cancelled")
            .order_by(p.created_at, p.id)
        )
        order = list(self.config.networks)
        cards = [await self.card(s, row) for row in rows]
        return sorted(cards, key=lambda c: order.index(c.post.network))

    async def card(self, s: AsyncSession, row: models.Publication) -> Card:
        account = await s.get_one(models.DistributionAccount, row.account_id)
        file = await s.get_one(models.Asset, row.asset_id)
        thumbnail = (
            await s.get_one(models.Asset, row.thumbnail_asset_id)
            if row.thumbnail_asset_id
            else None
        )
        post = self._post(row, account, file)
        found = [] if row.state in THERE else refusals(post, of_row(account), self.config)
        if row.state == "draft" and row.due_at and row.due_at < datetime.now(UTC):
            found.append(Refusal(code="past", field="date", message="Cette heure est passée."))
        return Card(
            row, account, file, thumbnail, post, found, fingerprint(row, account, thumbnail)
        )

    def _post(
        self, row: models.Publication, account: models.DistributionAccount, file: models.Asset
    ) -> Post:
        name = cast(Network, account.network)
        network, settings = self.config.networks[name], PostSettings.model_validate(row.settings)
        said = settings.model_dump()
        said["tags"] = settings.tags if network.tags else ()
        found = facts(file)
        return Post(
            network=name,
            account=account.external_id,
            format=format_of(network, found),
            title=row.title.strip() if network.title else "",
            text=row.body.strip(),
            file=found,
            **said,
        )

    async def locked(self, s: AsyncSession, publication_id: UUID) -> models.Publication:
        row = await s.get(
            models.Publication, publication_id, with_for_update=True, populate_existing=True
        )
        if row is None:
            raise NotFound(f"publication {publication_id} not found")
        return row

    # ------------------------------------------------------------ preparing

    async def prepare(self, s: AsyncSession, episode_id: UUID, *, actor: str) -> int:
        """A card for each connected account that has none. How many were made."""
        having = {c.account.id for c in await self.of_episode(s, episode_id)}
        made = 0
        for account in await self.accounts.all(s):
            if account.state == "connected" and account.id not in having:
                made += await self._new(s, episode_id, account, "direct", actor=actor) is not None
        return made

    async def add(
        self,
        s: AsyncSession,
        episode_id: UUID,
        account_id: UUID,
        *,
        actor: str,
        file_key: str = "direct",
        again: bool = False,
    ) -> models.Publication:
        """One more card. The same file for the same account only `again`, a gesture of its own."""
        account = await s.get(models.DistributionAccount, account_id)
        if account is None or account.state == "gone":
            raise NotFound("Ce compte n’est plus connecté", field="account_id")
        row = await self._new(s, episode_id, account, file_key, actor=actor, again=again)
        if row is None:
            raise AlreadyExists("Cette carte vient d’être préparée")
        return row

    async def _new(
        self,
        s: AsyncSession,
        episode_id: UUID,
        account: models.DistributionAccount,
        file_key: str,
        *,
        actor: str,
        again: bool = False,
    ) -> models.Publication | None:
        found = await episode_row(s, episode_id)
        file = await self.deps.episode_files().one(s, found.episode, file_key)
        number, before = await self._round(s, episode_id, account.id, file.sha256, again=again)
        network = self.config.networks[cast(Network, account.network)]
        settings = PostSettings(visibility=network.visibilities[0]).model_dump(mode="json")
        title, body = _first_words(found.episode, network.title, network.text)
        thumbnail = None
        if before is not None:  # sent again: what was said the last time
            title, body, settings = before.title, before.body, before.settings
            thumbnail = before.thumbnail_asset_id
        p, new = models.Publication, uuid4()
        made = await s.scalar(
            insert(p)
            .values(
                id=new,
                universe_id=found.universe.id,
                episode_id=episode_id,
                account_id=account.id,
                file_key=file_key,
                asset_id=file.id,
                file_sha256=file.sha256,
                round=number,
                title=title,
                body=body,
                settings=settings,
                thumbnail_asset_id=thumbnail,
                key=key_of(new, 1),
                created_by=actor,
            )
            .on_conflict_do_nothing()  # asked twice at once: one card
            .returning(p.id)
        )
        if made is None:
            return None
        journal.decided(s, new, actor, "prepared", file=file_key, round=number)
        return await s.get_one(p, new)

    async def _round(
        self,
        s: AsyncSession,
        episode_id: UUID,
        account_id: UUID,
        sha256: str,
        *,
        again: bool = False,
        but: UUID | None = None,
    ) -> tuple[int, models.Publication | None]:
        """Which sending of this file to this account it would be, and the last that left."""
        p = models.Publication
        rows = (
            await s.scalars(
                select(p)
                .where(
                    p.episode_id == episode_id,
                    p.account_id == account_id,
                    p.file_sha256 == sha256,
                    p.id != (but or UUID(int=0)),
                )
                .order_by(p.round)
            )
        ).all()
        there = [r for r in rows if r.state in THERE]
        if there and not again:
            raise AlreadyExists("Cette vidéo est déjà partie vers ce compte", field="file_key")
        if any(r.state in ("draft", "scheduled", "failed") for r in rows):
            raise AlreadyExists("Une carte envoie déjà cette vidéo à ce compte", field="file_key")
        return max((r.round for r in rows), default=0) + 1, there[-1] if there else None

    async def edit(
        self, s: AsyncSession, publication_id: UUID, changes: Changes, *, actor: str
    ) -> models.Publication:
        """Change a card. One that was confirmed, or failed, waits for a new confirmation."""
        row = await self.locked(s, publication_id)
        if row.state not in ("draft", "scheduled", "failed"):
            raise InvalidStateTransition("Ce qui est parti ne se change plus ici")
        given = changes.model_dump(exclude_unset=True)
        file = await s.get_one(models.Asset, row.asset_id)
        settings = PostSettings.model_validate(row.settings)
        if (key := given.pop("file_key", None)) is not None and key != row.file_key:
            episode = (await episode_row(s, row.episode_id)).episode
            file = await self.deps.episode_files().one(s, episode, key)
            row.round, _ = await self._round(
                s, row.episode_id, row.account_id, file.sha256, but=row.id
            )
            row.file_key, row.asset_id, row.file_sha256 = key, file.id, file.sha256
            # The thumbnail is a moment of the very file that leaves.
            if settings.thumbnail_at_s is not None and "thumbnail_at_s" not in given:
                lasts = (file.duration_ms or 0) / 1000
                kept = settings.thumbnail_at_s if settings.thumbnail_at_s <= lasts else None
                given["thumbnail_at_s"] = kept
        for name in ("title", "body"):
            if (said := given.pop(name, None)) is not None:
                setattr(row, name, said)
        if "due_at" in given:
            row.due_at = given.pop("due_at")
        if (tags := given.get("tags")) is not None:
            given["tags"] = tuple(dict.fromkeys(t.strip().lstrip("#") for t in tags if t.strip()))
        if "thumbnail_at_s" in given:
            row.thumbnail_asset_id = None
            if (at_s := given["thumbnail_at_s"]) is not None:
                image = await self.deps.episode_files().moment(s, file, at_s)
                row.thumbnail_asset_id = image.id
        after = {**settings.model_dump(), **given}
        row.settings = PostSettings.model_validate(after).model_dump(mode="json")
        journal.decided(
            s, row.id, actor, "changed", fields=sorted(changes.model_dump(exclude_unset=True))
        )
        if row.state != "draft":
            await self._draft_again(s, row)
        row.updated_at = datetime.now(UTC)
        return row

    async def _draft_again(self, s: AsyncSession, row: models.Publication) -> None:
        """Nothing of the former sending stays, its key least of all."""
        self._new_attempt(row)
        row.confirmed_by = row.confirmed_at = row.confirmed_hash = None
        await moved(s, row, "draft")

    def _new_attempt(self, row: models.Publication) -> None:
        row.attempt += 1
        row.key = key_of(row.id, row.attempt)
        row.sent_at = row.external_ref = row.url = row.problem = None

    async def remove(self, s: AsyncSession, publication_id: UUID, *, actor: str) -> None:
        """Put a card aside: nothing goes to this account."""
        row = await self.locked(s, publication_id)
        if row.state not in ("draft", "failed"):
            raise InvalidStateTransition("Annulez d’abord cet envoi")
        journal.decided(s, row.id, actor, "removed")
        await moved(s, row, "cancelled")

    # ------------------------------------------------------------ deciding

    async def confirm(
        self, s: AsyncSession, episode_id: UUID, shown: Mapping[UUID, str], *, actor: str
    ) -> list[models.Publication]:
        """« Diffuser »: these cards, exactly as they were `shown` (their fingerprints), all or
        none. Said twice, it is said once."""
        if not shown:
            raise InvalidInput("Rien à diffuser", field="cards")
        agreed = []
        for publication_id in sorted(shown):  # always in the same order: no two wait for each other
            row = await self.locked(s, publication_id)
            if row.episode_id != episode_id:
                raise NotFound(f"publication {publication_id} is not of this episode")
            if row.confirmed_hash == shown[publication_id] and row.state in (*THERE, "scheduled"):
                continue
            if row.state != "draft":
                raise InvalidStateTransition("Cette carte n’attend plus votre accord")
            card = await self.card(s, row)
            if card.fingerprint != shown[publication_id]:
                raise InvalidStateTransition(
                    "Une carte a changé depuis que vous l’avez lue : relisez-la"
                )
            if card.refusals:
                raise InvalidInput(card.refusals[0].message, publication_id=str(row.id))
            self._agree(row, card, actor)
            journal.decided(s, row.id, actor, "confirmed", **_told(card))
            await moved(s, row, "scheduled")
            agreed.append(row)
        return agreed

    def _agree(self, row: models.Publication, card: Card, actor: str) -> None:
        row.confirmed_by, row.confirmed_at = actor, datetime.now(UTC)
        row.confirmed_hash = card.fingerprint

    async def put_back(self, ids: Iterable[UUID]) -> None:
        """Nobody could be told to send them: they wait for a confirmation, as before."""
        async with self.deps.db.session() as s:
            for publication_id in sorted(ids):
                row = await self.locked(s, publication_id)
                if row.state == "scheduled":
                    await self._draft_again(s, row)

    async def retry(
        self, s: AsyncSession, publication_id: UUID, *, actor: str
    ) -> models.Publication:
        """Send again, now, what did not leave: the same thing, under a new key."""
        row = await self.locked(s, publication_id)
        if row.state != "failed":
            raise InvalidStateTransition("Cet envoi n’a pas échoué : rien à renvoyer")
        await self._again_now(s, row, actor, "retried")
        return row

    async def _again_now(
        self, s: AsyncSession, row: models.Publication, actor: str, what: str
    ) -> None:
        self._new_attempt(row)
        row.due_at = None
        card = await self.card(s, row)
        # An access may have come back since: the worker reads the account again before it sends.
        found = [r for r in card.refusals if r.field != "account"]
        if found:
            raise InvalidInput(found[0].message, publication_id=str(row.id))
        self._agree(row, card, actor)
        journal.decided(s, row.id, actor, what, **_told(card))
        await moved(s, row, "scheduled")

    async def resolve(
        self,
        s: AsyncSession,
        publication_id: UUID,
        *,
        online: bool,
        actor: str,
        url: str | None = None,
    ) -> models.Publication:
        """Nobody knew whether the post was online. A person looked."""
        row = await self.locked(s, publication_id)
        if row.state != "attention":
            raise InvalidStateTransition("Cet envoi n’attend plus votre réponse")
        if not online:
            await self._again_now(s, row, actor, "not_online")
            return row
        journal.decided(s, row.id, actor, "online", url=url)
        row.url, row.problem = url or row.url, None
        row.published_at = datetime.now(UTC)
        await moved(s, row, "published", url=row.url)
        return row

    async def cancel(self, publication_id: UUID, *, actor: str) -> None:
        """Take a confirmed post back: at once if it has not left, else if its service still has
        it. The card stays, to be changed and confirmed again."""
        async with self.deps.db.session() as s:
            row = await self.locked(s, publication_id)
            if row.state == "scheduled" or (row.state == "sending" and row.sent_at is None):
                journal.decided(s, row.id, actor, "cancelled")
                await self._draft_again(s, row)
                return
            if row.state != "sent" or row.external_ref is None:
                raise InvalidStateTransition("Il est trop tard pour reprendre cet envoi")
            ref = row.external_ref
            account = await s.get_one(models.DistributionAccount, row.account_id)
        publisher = self.accounts.publishers.open(account.provider)
        try:
            gone = await publisher.cancel(ref)
        except StudioError:
            gone = False
        async with self.deps.db.session() as s:
            journal.exchanged(s, publisher, publication_id, actor=actor)
            row = await self.locked(s, publication_id)
            if gone and row.state in ("sent", "failed") and row.external_ref == ref:
                journal.decided(s, row.id, actor, "cancelled")
                await self._draft_again(s, row)
                return
        raise InvalidStateTransition("Il est trop tard pour reprendre cet envoi")

    # ------------------------------------------------------------ for the worker

    async def known_refs(self, s: AsyncSession, row: models.Publication) -> Collection[str]:
        """The posts of this account that other sendings made, tries of this one included."""
        p, e = models.Publication, models.PublicationEvent
        now = await s.scalars(
            select(p.external_ref).where(
                p.account_id == row.account_id, p.id != row.id, p.external_ref.is_not(None)
            )
        )
        ref = e.data["ref"].astext
        before = await s.scalars(
            select(func.distinct(ref))
            .join(p, p.id == e.publication_id)
            .where(p.account_id == row.account_id, e.kind == "state", ref.is_not(None))
        )
        return {*(r for r in now if r), *before}


def _first_words(episode: models.Episode, title_max: int, text_max: int) -> tuple[str, str]:
    """What a new card says until somebody writes better: the title, and the pitch if it fits."""
    title = episode.title.strip() or f"Épisode {episode.number}"
    story = story_of(episode)
    pitch = story.logline.strip() if story else ""
    if title_max:
        return title, pitch
    whole = f"{title}\n\n{pitch}".strip()
    return title, whole if units(whole) <= text_max else title


def _told(card: Card) -> dict[str, Any]:
    """What was confirmed, readable in the journal long after the row changed."""
    return {
        "account": card.account.name,
        "file": card.row.file_key,
        "file_sha256": card.row.file_sha256,
        "title": card.post.title,
        "text": card.post.text,
        "visibility": card.post.visibility,
        "due_at": card.row.due_at.isoformat() if card.row.due_at else None,
        "hash": card.fingerprint,
    }
