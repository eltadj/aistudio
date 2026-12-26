"""What keeps an episode the same from one shot to the next (ADR 0023; tickets ST-44 to ST-46; the
finished film: `film.py`).

    write, record   the continuity sheet, once the shots are known and before anything is drawn:
                    Claude reads the whole episode with the official images and says who wears what,
                    where the furniture stands, what each hand holds, how each gesture goes
    edit            a person changes a line of it, for free
    compare         the images of the storyboard, all together: what does not follow (ST-46)
    answer          « c’est voulu »: a remark that no longer stops anything

The sheet belongs to its shot list: another list, another sheet. An episode made before it exists
has none, and nothing changes for it. No session is held while Claude reads.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.agents.continuity import BoardBrief, ContinuityAgent, SheetBrief
from studio_core.agents.production import AgentEstimate
from studio_core.agents.showrunner import cast_of
from studio_core.agents.tools import CanonReader
from studio_core.compiler.comparing import Reading
from studio_core.compiler.continuity import MISSING, PERSONS, USUAL, Wardrobe, Written, same_moves
from studio_core.compiler.lowering import CastEntry
from studio_core.config import ContinuityConfig
from studio_core.db import models
from studio_core.errors import (
    ConfigError,
    InvalidInput,
    InvalidStateTransition,
    NotFound,
    StorageError,
)
from studio_core.ir.base import EntityRef
from studio_core.ir.continuity import ContinuityNote, ContinuitySheet, Hands
from studio_core.ir.shot import ShotIR
from studio_core.ir.story import StoryIR
from studio_core.lab.references import (
    Candidate,
    MentionedEntity,
    front_first,
    load_entities,
    outfits_of,
    usual_outfit,
)
from studio_core.lab.style import style_facts
from studio_core.ledger.projections import Projector
from studio_core.logging import get_logger
from studio_core.production.looking import pictures
from studio_core.production.script import EpisodeRow, changes_of, episode_row, story_of
from studio_core.production.state import BuildState, Continuity, progress
from studio_core.providers.llm import LLMImage
from studio_core.stages.model import StageContent
from studio_core.stages.service import StageService, content_of

if TYPE_CHECKING:
    from studio_core.deps import StudioDeps
    from studio_core.production.storyboard import Storyboard

log = get_logger("production.continuity")
SHEET_WORDS = 9000  # input tokens of a script and its shots, before they are written
DRAWING = ("blocking", "animatic_review")  # the stages where the storyboard is made
NoteSource = Literal["sheet", "board", "film"]
BoardState = Literal["none", "due", "running", "done"]
_WHOLE = ("anchor", "view", "outfit")  # images that show somebody dressed


# ---------------------------------------------------------------- what a person changes
class _Changes(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LookChanges(_Changes):
    look_id: str
    name: str | None = Field(default=None, min_length=1, max_length=120)
    # The slug of an approved outfit, `usual`, or `missing`: only the words say it.
    outfit: str | None = None
    clothes: str | None = Field(default=None, min_length=1, max_length=1500)
    shoes: str | None = Field(default=None, max_length=600)
    hair: str | None = Field(default=None, max_length=600)
    jewellery: str | None = Field(default=None, max_length=600)


class RoomChanges(_Changes):
    place_id: UUID
    layout: str = Field(min_length=1, max_length=3000)


class HandsChanges(_Changes):
    entity_id: UUID
    opens: str = Field(max_length=600)
    ends: str = Field(max_length=600)


class LineChanges(_Changes):
    shot_id: str  # "ep1.sh04"
    hands: list[HandsChanges] | None = None
    things: str | None = Field(default=None, max_length=1500)
    light: str | None = Field(default=None, max_length=600)
    behind: str | None = Field(default=None, max_length=1500)
    action: str | None = Field(default=None, max_length=1500)


class SheetChanges(_Changes):
    looks: list[LookChanges] = []
    rooms: list[RoomChanges] = []
    shots: list[LineChanges] = []


@dataclass(frozen=True)
class Dressed:
    """Somebody of the episode, with the outfits a look may be."""

    entity: EntityRef
    name: str
    outfits: Mapping[str, str]  # slug -> name


class ContinuityService:
    def __init__(self, deps: StudioDeps) -> None:
        if deps.production is None:
            raise ConfigError("the production's configuration was not given to this process")
        self.deps = deps
        self.config: ContinuityConfig = deps.production.continuity

    @property
    def agent(self) -> ContinuityAgent:
        return ContinuityAgent(self.deps.scripts().agents())

    # ------------------------------------------------------------------ the sheet
    async def episode(
        self, session: AsyncSession, episode_id: UUID
    ) -> tuple[EpisodeRow, StoryIR, list[ShotIR]]:
        row = await episode_row(session, episode_id)
        story = story_of(row.episode)
        shots = await self.deps.shot_lists().shots(session, episode_id)
        if story is None or not shots:
            raise InvalidStateTransition("Cet épisode n’a pas encore de plans")
        return row, story, shots

    async def seen(
        self, session: AsyncSession, row: EpisodeRow, shots: Sequence[ShotIR]
    ) -> list[MentionedEntity]:
        """Who, what and where the shots show, with their official images."""
        ids = [p.entity.entity_id for s in shots for p in s.placements]
        ids += [s.location.entity_id for s in shots]
        return await load_entities(
            session,
            row.universe.id,
            ids,
            assets=self.deps.assets(session),
            story_pos=max(s.time.pos for s in shots),
            branch=row.episode.branch,
        )

    async def _names(
        self, session: AsyncSession, universe_id: UUID, slugs: Iterable[str]
    ) -> dict[str, str]:
        e = models.Entity
        rows = await session.execute(
            select(e.slug, e.name).where(
                e.universe_id == universe_id, e.kind == "outfit", e.slug.in_(set(slugs))
            )
        )
        return {slug: name for slug, name in rows}

    async def _brief(
        self, session: AsyncSession, episode_id: UUID, note: str
    ) -> tuple[SheetBrief, list[tuple[str, UUID]]]:
        """What Claude reads, and the images to show with it: a label and an asset each."""
        row, story, shots = await self.episode(session, episode_id)
        canon = await CanonReader.open(
            session, row.universe, branch=row.episode.branch, episode=row.episode.number
        )
        cast = cast_of(canon)
        seen = await self.seen(session, row, shots)
        entries = {
            e.ref.slug: cast.get(e.ref.slug) or CastEntry(e.ref, e.kind, e.name) for e in seen
        }
        people = [e for e in seen if e.kind in PERSONS]
        worlds = await Projector(session).worlds(
            row.universe.id, {s.time.pos for s in shots}, branch=row.episode.branch
        )
        worn = {
            (s.shot_id, p.entity.slug): outfit
            for s in shots
            for p in s.placements
            if (outfit := worlds[s.time.pos].entity(p.entity.entity_id).outfit)
        }
        dressed = {e.ref.slug: [o for o in outfits_of(e) if o is not None] for e in people}
        names = await self._names(
            session, row.universe.id, [*(o for v in dressed.values() for o in v), *worn.values()]
        )
        stages = await StageService(session, self.deps.production.stage).of_places(  # type: ignore[union-attr]
            sorted({s.location.entity_id for s in shots})
        )
        state = BuildState.read(row.episode).continuity
        return (
            SheetBrief(
                series=row.series.name,
                story=story,
                shots=shots,
                people={
                    slug: Wardrobe(
                        entries[slug], {o: names.get(o, o.replace("-", " ")) for o in outfits}
                    )
                    for slug, outfits in dressed.items()
                },
                things=[entries[e.ref.slug] for e in seen if e.kind not in (*PERSONS, "location")],
                places={e.ref.slug: entries[e.ref.slug] for e in seen if e.kind == "location"},
                canon=worn,
                changes=changes_of(story, cast),
                plans={
                    e.ref.slug: plan
                    for e in seen
                    if (stage := stages.get(e.ref.entity_id))
                    and (plan := plan_of(content_of(stage)))
                },
                style=style_facts(row.universe.style),
                current=state.sheet if note else None,
                note=note,
            ),
            official(seen, self.config.references),
        )

    async def estimate(
        self, session: AsyncSession, episode_id: UUID, note: str = ""
    ) -> AgentEstimate:
        brief, shown = await self._brief(session, episode_id, note)
        blank = [LLMImage(media_type="image/jpeg", data=b"", label=label) for label, _ in shown]
        agent = self.agent
        return agent.agents.estimate(agent.sheet(replace(brief, pictures=blank)))

    def price(self) -> Decimal:
        """What the sheet of an episode costs at most, before its shots exist."""
        return self.agent.price("write_continuity", self.config.references, words=SHEET_WORDS)

    async def write(self, episode_id: UUID) -> Written:
        """The sheet of the shots as they are. Nothing is recorded."""
        async with self.deps.db.session() as s:
            row = await episode_row(s, episode_id)
            note = BuildState.read(row.episode).continuity.message
            brief, shown = await self._brief(s, episode_id, note)
        images = await pictures(
            self.deps, [i for _, i in shown], side_px=self.config.reference_side_px
        )
        brief = replace(brief, pictures=labelled(images, shown))
        agent = self.agent
        run = await agent.agents.run(agent.sheet(brief), episode_id=episode_id)
        return run.output

    async def record(self, session: AsyncSession, episode_id: UUID, written: Written) -> None:
        """The sheet of the episode from now on: what is drawn follows it."""
        row = await episode_row(session, episode_id, lock=True)
        state = BuildState.read(row.episode)
        state.continuity.sheet = written.sheet
        state.continuity.notes = written.notes
        state.continuity.message = ""
        state.done("continuity")
        await self._save(session, row, state)
        log.info(
            "continuity.written",
            episode_id=str(episode_id),
            looks=len(written.sheet.looks),
            notes=len(written.notes),
        )

    async def _save(self, session: AsyncSession, row: EpisodeRow, state: BuildState) -> None:
        state.write(row.episode)
        await session.flush()
        await self.deps.compiler(session).compile(row.episode.id)
        await progress(session, row.episode, row.universe.id)

    async def without(self, session: AsyncSession, episode_id: UUID) -> None:
        """The creator goes on without a sheet: its shots are drawn from their own words."""
        row = await episode_row(session, episode_id, lock=True)
        state = BuildState.read(row.episode)
        if not state.continuity.missing or "continuity" in state.asked:
            raise InvalidStateTransition("Cet épisode n’attend pas sa fiche de continuité")
        state.continuity.wanted = False
        state.done("continuity")
        await self._save(session, row, state)
        log.info("continuity.refused", episode_id=str(episode_id))

    # ------------------------------------------------------------------ the storyboard
    def checks(self, episode: models.Episode) -> bool:
        """The storyboard of this episode is compared before its clips are filmed."""
        sheet = BuildState.read(episode).continuity.sheet
        return sheet is not None and episode.status in DRAWING

    async def _board(
        self, session: AsyncSession, episode_id: UUID, fresh: Sequence[str] | None = None
    ) -> tuple[BoardBrief, list[tuple[str, UUID]], Storyboard]:
        """What Claude is told of the storyboard, the official images, and the storyboard.
        `fresh`: the shots to look at; none: those nobody compared as they are."""
        row, story, shots = await self.episode(session, episode_id)
        continuity = BuildState.read(row.episode).continuity
        if continuity.sheet is None:
            raise InvalidStateTransition("Cet épisode n’a pas de fiche de continuité")
        board = await self.deps.storyboards(session).plan(episode_id)
        seen = await self.seen(session, row, shots)
        people = {e.ref.slug for e in seen if e.kind in PERSONS}
        standing = continuity.of_board(board.shown)
        said = [*continuity.of_sheet, *(continuity.board.notes if continuity.board else [])]
        brief = BoardBrief(
            series=row.series.name,
            story=story,
            shots=[c.shot for c in board.cards],
            sheet=continuity.sheet,
            people={
                c.shot.shot_id: [
                    slug
                    for slug in dict.fromkeys(p.entity.slug for p in c.shot.placements)
                    if slug in people
                ]
                for c in board.cards
            },
            style=style_facts(row.universe.style),
            fresh=continuity.to_compare(board.shown) if fresh is None else fresh,
            known=[n.said for n in standing if n.note_id not in continuity.intended],
            meant=[n.said for n in said if n.note_id in continuity.intended],
        )
        return brief, official(seen, self.config.references), board

    async def board_estimate(
        self, session: AsyncSession, episode_id: UUID, drawn: Sequence[UUID] | None = None
    ) -> AgentEstimate:
        """What comparing the images costs at most; `drawn`: the shots about to be drawn."""
        brief, shown, board = await self._board(session, episode_id)
        if drawn is not None:
            again = {c.shot.shot_id for c in board.cards if c.still.row.id in drawn}
            again |= {c.shot.shot_id for c in board.cards if c.made is None}
            brief = replace(brief, fresh=sorted({*brief.fresh, *again}))
        blank = [LLMImage(media_type="image/jpeg", data=b"", label=label) for label, _ in shown]
        frames = [
            LLMImage(media_type="image/jpeg", data=b"", label=c.shot.shot_id) for c in board.cards
        ]
        agent = self.agent
        return agent.agents.estimate(agent.board(replace(brief, pictures=blank, frames=frames)))

    async def compare(self, episode_id: UUID) -> Reading:
        """Every image of the storyboard, looked at together. Nothing is recorded."""
        async with self.deps.db.session() as s:
            brief, shown, board = await self._board(s, episode_id)
            continuity = BuildState.read((await episode_row(s, episode_id)).episode).continuity
        now = board.shown
        made = {c.shot.shot_id: c.made.asset.id for c in board.cards if c.made is not None}
        if len(made) < len(board.cards):
            raise InvalidStateTransition("Il manque des images à ce storyboard")
        images = await pictures(
            self.deps, [i for _, i in shown], side_px=self.config.reference_side_px
        )
        frames = await pictures(self.deps, list(made.values()), side_px=self.config.board_side_px)
        if lost := [shot for shot, i in made.items() if i not in frames]:
            raise StorageError(f"L’image de {', '.join(lost)} n’a pas pu être lue", retryable=True)
        brief = replace(
            brief,
            pictures=labelled(images, shown),
            frames=labelled(frames, [(f"shot {s.shot_id}", made[s.shot_id]) for s in brief.shots]),
        )
        agent = self.agent
        run = await agent.agents.run(agent.board(brief), episode_id=episode_id)
        return Reading(seen=now, notes=[*continuity.of_board(now), *run.output])

    async def record_board(self, session: AsyncSession, episode_id: UUID, read: Reading) -> None:
        row = await episode_row(session, episode_id, lock=True)
        state = BuildState.read(row.episode)
        state.continuity.board = read
        board = await self.deps.storyboards(session).plan(episode_id)
        if not board.jobs() and not state.continuity.to_compare(board.shown):
            state.done("board_check")  # else an image changed meanwhile: looked at again
        state.write(row.episode)
        await session.flush()
        await progress(session, row.episode, row.universe.id)
        log.info("continuity.board_read", episode_id=str(episode_id), notes=len(read.notes))

    async def board_state(self, session: AsyncSession, episode_id: UUID) -> BoardState:
        """Whether the images there are now were looked at together."""
        episode = (await episode_row(session, episode_id)).episode
        state = BuildState.read(episode)
        if state.continuity.sheet is None:
            return "none"
        board = await self.deps.storyboards(session).plan(episode_id)
        if not board.drawn or board.jobs():
            return "none"
        if not state.continuity.to_compare(board.shown):
            return "done"
        return "running" if "board_check" in state.asked else "due"

    def to_mend(self, continuity: Continuity, board: Storyboard) -> dict[UUID, str]:
        """The images the check says are wrong, with what to ask of each."""
        asked: dict[str, list[str]] = {}
        for n in continuity.blocking(continuity.of_board(board.shown)):
            if n.redo is not None:
                asked.setdefault(n.redo, []).append(n.fix or n.said)
        rows = {c.shot.shot_id: c.still.row.id for c in board.cards}
        return {rows[shot]: " ".join(fixes) for shot, fixes in asked.items() if shot in rows}

    # ------------------------------------------------------------------ reading
    async def people(self, session: AsyncSession, episode_id: UUID) -> list[Dressed]:
        """Who the sheet dresses, and in what it may dress them now."""
        row, _, shots = await self.episode(session, episode_id)
        found = [e for e in await self.seen(session, row, shots) if e.kind in PERSONS]
        worn = {e.ref.slug: [o for o in outfits_of(e) if o is not None] for e in found}
        names = await self._names(session, row.universe.id, [o for v in worn.values() for o in v])
        return [
            Dressed(e.ref, e.name, {o: names.get(o, o.replace("-", " ")) for o in worn[e.ref.slug]})
            for e in found
        ]

    def notes(self, continuity: Continuity, shots: Sequence[ShotIR]) -> list[ContinuityNote]:
        """What the sheet has to say to the creator, the answered ones included."""
        if continuity.sheet is None:
            return []
        return [*continuity.of_sheet, *same_moves(shots, self.config)]

    async def all_notes(
        self, session: AsyncSession, episode_id: UUID, continuity: Continuity
    ) -> dict[NoteSource, list[ContinuityNote]]:
        """Everything that is said of the episode and still holds, by where it comes from."""
        said: dict[NoteSource, list[ContinuityNote]] = {}
        if continuity.sheet is not None:
            board = await self.deps.storyboards(session).plan(episode_id)
            said["sheet"] = self.notes(continuity, [c.shot for c in board.cards])
            said["board"] = continuity.of_board(board.shown)
        if continuity.film is not None:
            plan = await self.deps.montage().plan(session, episode_id)
            said["film"] = continuity.of_film(plan.shown)
        return said

    # ------------------------------------------------------------------ a person's hand
    async def edit(self, session: AsyncSession, episode_id: UUID, changes: SheetChanges) -> None:
        """What a person changes in the sheet: the images and the clips made from those lines
        are of another version, the others stay."""
        row = await episode_row(session, episode_id, lock=True)
        state = BuildState.read(row.episode)
        sheet = state.continuity.sheet
        if sheet is None:
            raise InvalidStateTransition("Cet épisode n’a pas de fiche de continuité")
        dressed = {p.entity.entity_id: p for p in await self.people(session, episode_id)}
        after = _edited(sheet, changes, dressed)
        if after == sheet:
            return
        state.continuity.sheet = after
        await self._save(session, row, state)
        log.info("continuity.edited", episode_id=str(episode_id))

    async def answer(
        self, session: AsyncSession, episode_id: UUID, note_id: str, *, intended: bool, by: str
    ) -> None:
        """« C’est voulu », or that answer taken back."""
        row = await episode_row(session, episode_id, lock=True)
        state = BuildState.read(row.episode)
        said = await self.all_notes(session, episode_id, state.continuity)
        if note_id not in {n.note_id for notes in said.values() for n in notes}:
            raise NotFound("Cette remarque n’est plus là")
        if intended:
            state.continuity.intended[note_id] = by
        else:
            state.continuity.intended.pop(note_id, None)
        state.write(row.episode)
        await session.flush()
        await progress(session, row.episode, row.universe.id)


# ---------------------------------------------------------------- helpers
def labelled(images: Mapping[UUID, LLMImage], shown: Sequence[tuple[str, UUID]]) -> list[LLMImage]:
    return [images[i].model_copy(update={"label": label}) for label, i in shown if i in images]


def _best(images: Iterable[Candidate]) -> Candidate | None:
    found = sorted(front_first(images), key=lambda i: not i.is_anchor)
    return found[0] if found else None


def official(seen: Sequence[MentionedEntity], at_most: int) -> list[tuple[str, UUID]]:
    """The images that say what the canon looks like: everybody, every place, then every outfit
    and every thing, while there is room."""
    first: list[tuple[str, UUID]] = []
    then: list[tuple[str, UUID]] = []
    for e in seen:
        images = [i for i in e.items if i.media == "image" and i.capsule_role != "negative"]
        if e.kind in PERSONS:
            whole = [i for i in images if i.capsule_role in _WHOLE]
            usual = usual_outfit(whole)
            if best := _best(i for i in whole if i.outfit == usual):
                first.append((f"{e.name} ({e.ref.slug}), usual look", best.asset_id))
            for outfit in sorted({i.outfit for i in whole if i.outfit} - {usual}):
                if best := _best(i for i in whole if i.outfit == outfit):
                    then.append((f"{e.name} ({e.ref.slug}), outfit {outfit}", best.asset_id))
        elif e.kind == "location":
            shown = _best(i for i in images if i.capsule_role in ("plate", "anchor"))
            if shown is not None:
                first.append((f"{e.name} ({e.ref.slug}), the place", shown.asset_id))
        elif best := _best(images):
            then.append((f"{e.name} ({e.ref.slug})", best.asset_id))
    return [*first, *then][:at_most]


def plan_of(stage: StageContent) -> str:
    """The stage of a place in words: each piece and each mark, in metres."""
    said = [f"{b.name} at x {b.x:g}, z {b.z:g}" for b in stage.scenery.blocks]
    said += [f"mark {m.name} at x {m.x:g}, z {m.z:g}" for m in stage.marks]
    room = stage.scenery.room
    return f"room {room.width:g} x {room.depth:g}; " + "; ".join(said) if said else ""


def _edited(
    sheet: ContinuitySheet, changes: SheetChanges, dressed: Mapping[UUID, Dressed]
) -> ContinuitySheet:
    def words(given: Mapping[str, Any]) -> dict[str, Any]:
        return {k: " ".join(v.split()) if isinstance(v, str) else v for k, v in given.items()}

    looks = {k.look_id: k for k in sheet.looks}
    for c in changes.looks:
        look = looks.get(c.look_id)
        if look is None:
            raise NotFound("Cette tenue n’est plus dans la fiche")
        given = words(c.model_dump(exclude_none=True, exclude={"look_id", "outfit"}))
        if c.outfit is not None:
            who = dressed.get(look.entity.entity_id)
            if c.outfit not in (USUAL, MISSING) and (who is None or c.outfit not in who.outfits):
                raise InvalidInput(
                    f"Aucune image validée ne montre « {c.outfit} »", field="looks.outfit"
                )
            given["outfit"] = None if c.outfit in (USUAL, MISSING) else c.outfit
            given["pictured"] = c.outfit != MISSING
        looks[c.look_id] = look.model_copy(update=given)
    rooms = {r.place.entity_id: r for r in sheet.rooms}
    for room in changes.rooms:
        if room.place_id not in rooms:
            raise NotFound("Ce lieu n’est pas dans la fiche")
        rooms[room.place_id] = rooms[room.place_id].model_copy(
            update={"layout": " ".join(room.layout.split())}
        )
    lines = {s.shot_id: s for s in sheet.shots}
    for line in changes.shots:
        if (known := lines.get(line.shot_id)) is None:
            raise NotFound("Ce plan n’est pas dans la fiche")
        given = words(line.model_dump(exclude_none=True, exclude={"shot_id", "hands"}))
        if line.hands is not None:
            refs = {who.entity.entity_id: who.entity for who in dressed.values()}
            if any(h.entity_id not in refs for h in line.hands):
                raise InvalidInput("Cette personne n’est pas dans l’épisode", field="shots.hands")
            given["hands"] = [
                Hands(entity=refs[h.entity_id], opens=h.opens.strip(), ends=h.ends.strip())
                for h in line.hands
            ]
        lines[line.shot_id] = known.model_copy(update=given)
    return sheet.model_copy(
        update={
            "looks": list(looks.values()),
            "rooms": list(rooms.values()),
            "shots": list(lines.values()),
        }
    )


__all__ = [
    "BoardState",
    "ContinuityService",
    "Dressed",
    "LineChanges",
    "LookChanges",
    "NoteSource",
    "RoomChanges",
    "SheetChanges",
    "labelled",
    "official",
    "plan_of",
]
