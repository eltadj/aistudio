"""What the console reads of the canon as a story (M7-04): its map, and what a proposal changes."""

from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, Field

from services.api.schemas import LibraryEntityOut
from studio_core.ir.base import StoryTime
from studio_core.ledger.diff import CanonChange
from studio_core.ledger.events import AnyEvent
from studio_core.ledger.store import MAIN
from studio_core.storymap import MapEpisode, Moment, Row, StoryMap, Thread


class MomentOut(BaseModel):
    at: StoryTime
    planned: bool = Field(description="In an episode not published yet: not in the canon")

    @classmethod
    def of(cls, moment: Moment) -> MomentOut:
        return cls(at=StoryTime.from_pos(moment.pos), planned=moment.planned)


class MapEpisodeOut(BaseModel):
    number: int = Field(description="0: before the first episode")
    id: UUID | None = Field(description="Null when the studio did not make this episode")
    title: str
    status: str | None
    published: bool
    branch: str = Field(description="Where its events are: main once published")
    events: int = Field(description="What it says in the canon")
    planned: int = Field(description="What it will say once published")

    @classmethod
    def of(cls, column: MapEpisode) -> MapEpisodeOut:
        episode = column.episode
        return cls(
            number=column.number,
            id=episode.id if episode else None,
            title=episode.title if episode else "",
            status=episode.status if episode else None,
            published=column.published,
            branch=MAIN if column.published or episode is None else episode.branch,
            events=column.events,
            planned=column.planned,
        )


class ThreadOut(BaseModel):
    thread_id: str
    setup: str = Field(description="The question it leaves open")
    opened: MomentOut
    payoff: str | None
    closed: MomentOut | None
    open: bool = Field(description="Not closed in the canon")

    @classmethod
    def of(cls, thread: Thread) -> ThreadOut:
        return cls(
            thread_id=thread.thread_id,
            setup=thread.setup,
            opened=MomentOut.of(thread.opened),
            payoff=thread.payoff,
            closed=MomentOut.of(thread.closed) if thread.closed else None,
            open=thread.open,
        )


class MapVersionOut(MomentOut):
    version: int


class MapRowOut(BaseModel):
    entity: LibraryEntityOut
    episodes: list[int] = Field(description="Those it is in")
    changes: dict[int, int] = Field(description="How many things change for it, by episode")
    versions: list[MapVersionOut] = Field(description="Of its capsule, from when each is in force")

    @classmethod
    def of(cls, row: Row) -> MapRowOut:
        return cls(
            entity=LibraryEntityOut.card(row.card),
            episodes=sorted(row.episodes),
            changes=dict(sorted(row.changes.items())),
            versions=[
                MapVersionOut(version=v.version, **MomentOut.of(v.at).model_dump())
                for v in row.versions
            ],
        )


class StoryMapOut(BaseModel):
    episodes: list[MapEpisodeOut]
    threads: list[ThreadOut] = Field(description="Open first")
    rows: list[MapRowOut] = Field(description="Characters, places, props")
    facts: dict[str, str] = Field(description="What each fact says")

    @classmethod
    def of(cls, story: StoryMap) -> StoryMapOut:
        return cls(
            episodes=[MapEpisodeOut.of(e) for e in story.episodes],
            threads=[ThreadOut.of(t) for t in story.threads],
            rows=[MapRowOut.of(r) for r in story.rows],
            facts=story.facts,
        )


class CanonChangeOut(BaseModel):
    at: StoryTime = Field(description="Story time from which it is true")
    subject_id: UUID | None
    event: AnyEvent
    before: AnyEvent | None = Field(description="What was true until then; null: nothing was said")
    since: StoryTime | None = Field(description="From when that was true")

    @classmethod
    def of(cls, change: CanonChange) -> CanonChangeOut:
        return cls(
            at=StoryTime.from_pos(change.pos),
            subject_id=change.subject_id,
            event=change.event,
            before=change.before,
            since=None if change.since is None else StoryTime.from_pos(change.since),
        )


class CanonDiffOut(BaseModel):
    changes: list[CanonChangeOut] = Field(description="In story order")
    entities: list[LibraryEntityOut] = Field(description="Those the changes speak of")
    facts: dict[str, str] = Field(description="What each fact they name says")
