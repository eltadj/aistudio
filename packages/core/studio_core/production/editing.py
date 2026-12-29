"""The editing table: the film of an episode in the hands of a person (ADR 0026, TM-01).

    table    what is on it: the draft, else the montage in use, with everything it may show
    save     the draft, as often as they like; it changes nothing of the episode
    use      the draft becomes the montage of the episode, as a version that never changes again
    clear    the draft is thrown away

Nothing here is paid for, and nothing is made here either: the episode's workflow makes the films
of the montage in use. An episode already published can be cut again: its files are made again, and
take the place of the ones it had; the canon and what was sent to the networks do not move.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.db import models
from studio_core.errors import (
    InvalidInput,
    InvalidStateTransition,
    NotFound,
    StaleRevision,
)
from studio_core.ir.edit import FilmEdit
from studio_core.ir.shot import ShotIR
from studio_core.logging import get_logger
from studio_core.post.captions import Chunk
from studio_core.post.cutting import without_ids
from studio_core.production.montage import Edited, Kept, MontagePlan
from studio_core.production.script import EpisodeRow, episode_row
from studio_core.production.state import BuildState, EpisodeStatus, expect, progress

if TYPE_CHECKING:
    from studio_core.deps import StudioDeps

log = get_logger("production.editing")
EDITABLE: tuple[EpisodeStatus, ...] = ("final_review", "published")
SHOWN: tuple[EpisodeStatus, ...] = (*EDITABLE, "publishing")
DRAFT = 0


@dataclass(frozen=True)
class Version:
    number: int
    by: str
    at: datetime
    seconds: float | None  # None: the studio's own montage


@dataclass(frozen=True)
class Take:
    """A clip a person may put in the film."""

    of: Kept
    kept: bool
    number: int  # among those of its clip, the first one made is 1
    said: tuple[Chunk, ...]


@dataclass(frozen=True)
class Table:
    row: EpisodeRow
    plan: MontagePlan
    edit: FilmEdit  # what is on the table
    automatic: FilmEdit  # the montage the studio makes by itself
    film: FilmEdit  # the montage in use
    revision: int  # of the draft; 0: there is none
    changed: bool  # it is not the film of the episode
    in_use: int  # the version that is; 0: the studio's own
    versions: tuple[Version, ...]
    takes: tuple[Take, ...]
    media: dict[UUID, models.Asset]  # what it shows and plays, besides the takes
    shots: tuple[tuple[UUID, ShotIR, Kept], ...]
    editable: bool


class FilmEdits:
    def __init__(self, session: AsyncSession, deps: StudioDeps) -> None:
        self.session = session
        self.deps = deps
        self.montage = deps.montage()

    # ------------------------------------------------------------------ reading
    async def table(self, episode_id: UUID, *, number: int | None = None) -> Table:
        """`number`: an earlier version laid on the table, to look at it; nothing is saved."""
        s = self.session
        row = await episode_row(s, episode_id)
        plan = await self.montage.plan(s, episode_id)
        if not plan.complete or row.episode.status not in SHOWN:
            raise InvalidStateTransition(
                "La table de montage s’ouvre quand un clip est gardé pour chaque plan",
                episode_status=row.episode.status,
            )
        automatic = await self.montage.automatic(s, episode_id)
        rows = await self._rows(episode_id)
        draft = rows.get(DRAFT) if number is None else None
        if number is not None and number not in rows:
            raise NotFound(f"version {number} of the montage not found")
        used = plan.edited.edit if plan.edited else automatic
        on_table = draft or (rows[number] if number is not None else None)
        shown = plan.edited
        if on_table is not None:
            shown = await self._read(on_table, plan)
        edit = shown.edit if shown else automatic
        takes = await self._takes(plan)
        clips = {t.of.clip.id for t in takes}
        return Table(
            row=row,
            plan=plan,
            edit=edit,
            automatic=automatic,
            film=used,
            revision=draft.revision if draft else 0,
            changed=without_ids(edit) != without_ids(used),
            in_use=max(rows, default=0),
            versions=tuple(
                Version(n, r.created_by, r.created_at, _seconds(r))
                for n, r in sorted(rows.items(), reverse=True)
                if n != DRAFT
            ),
            takes=takes,
            media={i: a for i, a in (shown.media if shown else {}).items() if i not in clips},
            shots=tuple((i, shot, k) for k in plan.kept for i, shot in k.shots),
            editable=row.episode.status in EDITABLE,
        )

    async def _rows(self, episode_id: UUID) -> dict[int, models.FilmEditVersion]:
        v = models.FilmEditVersion
        rows = await self.session.scalars(select(v).where(v.episode_id == episode_id))
        return {r.number: r for r in rows}

    async def _read(self, row: models.FilmEditVersion, plan: MontagePlan) -> Edited | None:
        if row.content is None:
            return None
        return await self.montage.edited(
            self.session, row.number, FilmEdit.model_validate(row.content), plan.kept
        )

    async def _takes(self, plan: MontagePlan) -> tuple[Take, ...]:
        """Every take of the episode that can be shown, in the order of the film."""
        units = [k.unit.id for k in plan.kept]
        known = await self.deps.takes(self.session).of_units(units)
        found = {
            k.take.id: k
            for k in await self.montage.takes(
                self.session, [t.id for takes in known.values() for t in takes]
            )
        }
        said = await self.montage.said(self.session, list(found.values()))
        kept = {k.take.id for k in plan.kept}
        out = []
        for unit in units:
            for n, take in enumerate(reversed(known[unit]), start=1):  # the oldest first
                if (k := found.get(take.id)) is not None:
                    words = tuple(self.montage.chunks(said[k.clip.id]))
                    out.append(Take(k, take.id in kept, n, words))
        return tuple(out)

    # ------------------------------------------------------------------ writing
    async def _open(self, episode_id: UUID) -> tuple[EpisodeRow, MontagePlan]:
        row = await episode_row(self.session, episode_id, lock=True)
        expect(row.episode, *EDITABLE)
        plan = await self.montage.plan(self.session, episode_id)
        if not plan.complete:
            raise InvalidStateTransition("Il manque des clips pour monter l’épisode")
        return row, plan

    async def _draft(self, episode_id: UUID, revision: int) -> models.FilmEditVersion | None:
        """The draft, when it is still the one the person has before them."""
        v = models.FilmEditVersion
        found: models.FilmEditVersion | None = await self.session.scalar(
            select(v).where(v.episode_id == episode_id, v.number == DRAFT)
        )
        there = found.revision if found else 0
        if there != revision:
            raise StaleRevision(
                "Ce montage a changé ailleurs, dans un autre onglet peut-être : rechargez-le",
                revision=there,
            )
        return found

    def _check(self, edited: Edited, plan: MontagePlan) -> None:
        """It can be made: its files are there, of the right kind, and it is not too long."""
        most = self.montage.config.table.max_s
        if edited.edit.fps != self.montage.config.fps:
            raise InvalidInput("Ce montage n’a pas la cadence du studio", field="fps")
        if edited.edit.frames > most * edited.edit.fps:
            raise InvalidInput(f"Un film dure au plus {most / 60:g} minutes", field="pieces")
        self.montage.timeline(edited, plan.aspect)

    async def save(self, episode_id: UUID, edit: FilmEdit, *, revision: int, by: str) -> int:
        _, plan = await self._open(episode_id)
        row = await self._draft(episode_id, revision)
        self._check(await self.montage.edited(self.session, DRAFT, edit, plan.kept), plan)
        content = edit.model_dump(mode="json")
        if row is None:
            row = models.FilmEditVersion(
                episode_id=episode_id, number=DRAFT, content=content, revision=1, created_by=by
            )
            self.session.add(row)
        else:
            row.content, row.revision, row.created_by = content, revision + 1, by
            row.updated_at = func.now()
        await self.session.flush()
        return row.revision

    async def clear(self, episode_id: UUID, *, revision: int) -> None:
        await self._open(episode_id)
        row = await self._draft(episode_id, revision)
        if row is not None:
            await self.session.delete(row)
            await self.session.flush()

    async def use(self, episode_id: UUID, *, revision: int, by: str) -> int:
        """The draft becomes the film of the episode. The caller wakes its workflow."""
        row, plan = await self._open(episode_id)
        draft = await self._draft(episode_id, revision)
        edited = await self._read(draft, plan) if draft else None
        if draft is None or edited is None:
            raise InvalidStateTransition("Rien n’a changé dans ce montage")
        self._check(edited, plan)
        automatic = await self.montage.automatic(self.session, episode_id)
        used = plan.edited.edit if plan.edited else automatic
        if without_ids(edited.edit) == without_ids(used):
            raise InvalidStateTransition("Rien n’a changé dans ce montage")
        same = without_ids(edited.edit) == without_ids(automatic)
        number = max(await self._rows(episode_id), default=0) + 1
        self.session.add(
            models.FilmEditVersion(
                episode_id=episode_id,
                number=number,
                content=None if same else edited.edit.model_dump(mode="json"),
                created_by=by,
            )
        )
        await self.session.delete(draft)
        state = BuildState.read(row.episode)
        if row.episode.status == "published":
            state.ask("export")
        else:
            state.done("assembly")  # what stopped the one before does not stop this one
        state.write(row.episode)
        await self.session.flush()
        await progress(self.session, row.episode, row.universe.id)
        log.info("montage.edited", episode_id=str(episode_id), number=number, automatic=same)
        return number


async def summary(session: AsyncSession, episode_id: UUID) -> tuple[int, bool]:
    """The version in use (0: the studio's own), and whether a draft waits on the table."""
    v = models.FilmEditVersion
    rows: Sequence[tuple[int, bool]] = [
        (number, automatic)
        for number, automatic in await session.execute(
            select(v.number, v.content.is_(None)).where(v.episode_id == episode_id)
        )
    ]
    last = max(rows, default=(0, True))
    return (0 if last[1] else last[0]), any(n == DRAFT for n, _ in rows)


def _seconds(row: models.FilmEditVersion) -> float | None:
    if row.content is None:
        return None
    edit = FilmEdit.model_validate(row.content)
    return edit.frames / edit.fps


__all__ = ["EDITABLE", "FilmEdits", "Table", "Take", "Version", "summary"]
