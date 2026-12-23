"""The map of a universe's story (docs/plan.md 17.5 S12; ticket M7-04): episode after episode, the
threads left open, who and what is there, what changes for them and which version of their
capsule is in force. Read from the canon, and from the episodes being made: what an episode
brings that is not published yet is `planned`.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.db import models
from studio_core.ir.base import split_story_pos
from studio_core.ir.story import StoryIR
from studio_core.ledger.events import (
    CapsuleVersionPublished,
    EntityCreated,
    FactDeclared,
    StoredEvent,
    ThreadOpened,
    ThreadPaidOff,
    referenced_entities,
)
from studio_core.ledger.lint.render import story_entity_ids
from studio_core.ledger.projections import canonical_order, superseded_ids
from studio_core.ledger.store import MAIN, EventStore
from studio_core.library import LibraryEntity, entity_cards

# What a story is made of, in the order of the rows. Outfits and voices are seen on the
# versions of the characters who have them.
MAP_KINDS = ("character", "creature", "faction", "location", "prop")


def episode_of(pos: int) -> int:
    return split_story_pos(pos)[0]


@dataclass(frozen=True, slots=True)
class Moment:
    pos: int
    planned: bool = False


@dataclass(frozen=True, slots=True)
class Thread:
    thread_id: str
    setup: str
    opened: Moment
    payoff: str | None = None
    closed: Moment | None = None

    @property
    def open(self) -> bool:
        """Still open for whoever writes the next episode: closing it is only planned, or not
        even that."""
        return self.closed is None or self.closed.planned


@dataclass(frozen=True, slots=True)
class Version:
    version: int
    at: Moment


@dataclass(slots=True)
class Row:
    """Someone or something of the story, episode by episode."""

    card: LibraryEntity
    episodes: set[int] = field(default_factory=set)
    changes: Counter[int] = field(default_factory=Counter)  # what happens to them
    versions: list[Version] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class MapEpisode:
    number: int  # 0: before the first episode
    episode: models.Episode | None  # None: written before the studio made episodes
    events: int  # in the canon
    planned: int  # on the episode's own branch, until it is published

    @property
    def published(self) -> bool:
        return self.episode is None or self.episode.status == "published"


@dataclass(frozen=True, slots=True)
class StoryMap:
    episodes: list[MapEpisode]
    threads: list[Thread]  # open first, then in the order they were opened
    rows: list[Row]
    facts: dict[str, str]  # what each fact says: an event only names it


@dataclass(frozen=True, slots=True)
class Told:
    """An event of the canon, or of an episode being made."""

    event: StoredEvent
    planned: bool

    @property
    def at(self) -> Moment:
        return Moment(self.event.story_pos, self.planned)

    @property
    def episode(self) -> int:
        return episode_of(self.event.story_pos)


def told(events: Iterable[StoredEvent], planned: Iterable[StoredEvent] = ()) -> list[Told]:
    """Every event still true, in story order."""
    canon, own = list(events), list(planned)
    replaced = superseded_ids([*canon, *own])
    drafts = {e.id for e in own}
    kept = canonical_order(e for e in (*canon, *own) if e.id not in replaced)
    return [Told(e, e.id in drafts) for e in kept]


def threads_of(events: Sequence[Told]) -> list[Thread]:
    threads: dict[str, Thread] = {}
    for item in events:
        match item.event.event:
            case ThreadOpened() as e:
                threads[e.thread_id] = Thread(e.thread_id, e.setup, item.at)
            case ThreadPaidOff() as e if (known := threads.get(e.thread_id)) is not None:
                threads[e.thread_id] = replace(known, payoff=e.payoff, closed=item.at)
            case _:
                pass
    return sorted(threads.values(), key=lambda t: (not t.open, t.opened.pos, t.thread_id))


def concerned(event: StoredEvent) -> set[UUID]:
    subject = {event.subject_id} if event.subject_id else set()
    return subject | referenced_entities(event.event)


class StoryMaps:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.store = EventStore(session)

    async def _episodes(self, universe_id: UUID) -> list[models.Episode]:
        ep, se = models.Episode, models.Series
        stmt = (
            select(ep)
            .join(se, se.id == ep.series_id)
            .where(se.universe_id == universe_id, ep.status != "abandoned")
            .order_by(ep.number, ep.created_at)
        )
        return list(await self.session.scalars(stmt))

    async def of(self, universe_id: UUID) -> StoryMap:
        episodes = await self._episodes(universe_id)
        planned: list[StoredEvent] = []
        for episode in episodes:
            if episode.status != "published":
                planned += await self.store.read(universe_id, episode.branch, own_only=True)
        events = told(await self.store.read(universe_id, MAIN), planned)
        return StoryMap(
            episodes=self._columns(episodes, events),
            threads=threads_of(events),
            rows=await self._rows(universe_id, episodes, events),
            facts={
                t.event.event.fact_id: t.event.event.statement
                for t in events
                if isinstance(t.event.event, FactDeclared)
            },
        )

    def _columns(
        self, episodes: Sequence[models.Episode], events: Sequence[Told]
    ) -> list[MapEpisode]:
        """Only the episodes that exist or where something happens: numbers may skip."""
        by_number = {e.number: e for e in episodes}
        canon = Counter(t.episode for t in events if not t.planned)
        planned = Counter(t.episode for t in events if t.planned)
        numbers = sorted({*by_number, *canon, *planned})
        return [MapEpisode(n, by_number.get(n), canon[n], planned[n]) for n in numbers]

    async def _rows(
        self, universe_id: UUID, episodes: Sequence[models.Episode], events: Sequence[Told]
    ) -> list[Row]:
        there: dict[UUID, set[int]] = {}
        for episode in episodes:
            if episode.story_ir is not None:
                for entity_id in story_entity_ids(StoryIR.model_validate(episode.story_ir)):
                    there.setdefault(entity_id, set()).add(episode.number)
        changes: dict[UUID, Counter[int]] = {}
        versions: dict[UUID, list[Version]] = {}
        for item in events:
            event = item.event.event
            if isinstance(event, CapsuleVersionPublished):
                found = versions.setdefault(event.entity_id, [])
                found.append(Version(event.version, item.at))
                continue
            for entity_id in concerned(item.event):
                if isinstance(event, EntityCreated):
                    there.setdefault(entity_id, set())  # in the canon, not in the story yet
                    continue
                there.setdefault(entity_id, set()).add(item.episode)
                changes.setdefault(entity_id, Counter())[item.episode] += 1
        cards = await entity_cards(self.session, there.keys() | versions.keys())
        rows = [
            Row(
                card,
                episodes=there.get(entity_id, set()),
                changes=changes.get(entity_id, Counter()),
                versions=versions.get(entity_id, []),
            )
            for entity_id, card in cards.items()
            if card.entity.kind in MAP_KINDS and card.lifecycle not in models.NOT_IN_CANON
        ]
        return sorted(rows, key=_order)


def _order(row: Row) -> tuple[int, int, str]:
    """By kind, then who comes first in the story; those who are not in it yet, last."""
    entity = row.card.entity
    seen = [n for n in row.episodes if n > 0] or sorted(row.episodes)
    return (MAP_KINDS.index(entity.kind), min(seen, default=1 << 16), entity.name.casefold())
