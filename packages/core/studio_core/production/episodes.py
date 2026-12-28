"""An episode and what a person decides about it (docs/plan.md 12, 16 and 17; M5-03, M5-08).

Each decision is written here, then the caller commits and wakes `EpisodeBuildWorkflow`, which
reads it (ADR 0014). Whatever costs is priced first by the caller, on the same objects.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.db import models
from studio_core.errors import (
    BranchConflict,
    InvalidInput,
    InvalidStateTransition,
    NotFound,
)
from studio_core.ir.base import MAX_EPISODE, split_story_pos
from studio_core.lab.autopilot import amend_queued
from studio_core.lab.orchestration import episode_build_workflow_id
from studio_core.lab.style import universe_format
from studio_core.ledger.branches import BranchService
from studio_core.ledger.store import MAIN, EventStore
from studio_core.logging import get_logger
from studio_core.production.gates import pass_gate
from studio_core.production.script import EpisodeRow, episode_row
from studio_core.production.state import (
    CLOSED,
    THOUGHT,
    WATCHABLE,
    BuildState,
    Gate,
    Step,
    expect,
    progress,
)

if TYPE_CHECKING:
    from studio_core.deps import StudioDeps

log = get_logger("production.episodes")
SERIES = "principale"  # one series per universe: its slug


class EpisodeService:
    def __init__(self, session: AsyncSession, deps: StudioDeps) -> None:
        self.session = session
        self.deps = deps

    # ------------------------------------------------------------------ opening
    async def series_or_default(self, universe_id: UUID) -> models.Series:
        """The series of a universe, or the one its first episode would open: its name and its
        format."""
        se = models.Series
        found: models.Series | None = await self.session.scalar(
            select(se).where(se.universe_id == universe_id).order_by(se.slug).limit(1)
        )
        if found is not None:
            return found
        universe = await self.session.get(models.Universe, universe_id)
        if universe is None:
            raise NotFound(f"universe {universe_id} not found")
        aspect, seconds = universe_format(universe.style)
        return models.Series(
            universe_id=universe_id,
            slug=SERIES,
            name=universe.name,
            format={"aspect": aspect, "target_seconds": seconds},
        )

    async def series(self, universe_id: UUID) -> models.Series:
        found = await self.series_or_default(universe_id)
        self.session.add(found)
        await self.session.flush()
        return found

    async def next_number(self, universe_id: UUID) -> int:
        """After every episode there is, and after the last one the canon tells of."""
        ep, se, ev = models.Episode, models.Series, models.Event
        made = await self.session.scalar(
            select(func.max(ep.number))
            .join(se, se.id == ep.series_id)
            .where(se.universe_id == universe_id)
        )
        told = await self.session.scalar(
            select(func.max(ev.story_pos)).where(
                ev.universe_id == universe_id,
                ev.branch == MAIN,
                ev.type.not_in(("CapsuleVersionPublished", "EntityCreated")),
            )
        )
        return max(int(made or 0), split_story_pos(int(told or 0))[0]) + 1

    async def create(
        self,
        universe_id: UUID,
        *,
        intent: str,
        title: str = "",
        number: int | None = None,
        target_seconds: int | None = None,
        mode: str | None = None,
        budget_usd: Decimal | None = None,
    ) -> models.Episode:
        # One at a time in a universe: two asked together would take the same number.
        u = models.Universe
        await self.session.execute(
            select(u.id).where(u.id == universe_id).with_for_update(key_share=True)
        )
        series = await self.series(universe_id)
        number = number or await self.next_number(universe_id)
        if not 1 <= number <= MAX_EPISODE:
            raise InvalidInput("Ce numéro d’épisode n’est pas possible", field="number")
        ep, se = models.Episode, models.Series
        taken = await self.session.scalar(
            select(ep.id)
            .join(se, se.id == ep.series_id)
            .where(se.universe_id == universe_id, ep.number == number)
        )
        if taken is not None:
            raise InvalidInput(f"L’épisode {number} existe déjà", field="number")
        branch = f"ep-{number}"
        await EventStore(self.session).create_branch(universe_id, branch)
        episode = models.Episode(
            series_id=series.id,
            number=number,
            title=title.strip(),
            branch=branch,
            intent=intent.strip(),
            mode=mode or (self.deps.ui.default_mode if self.deps.ui else "copilot"),
        )
        if budget_usd is not None:
            episode.budget_usd = budget_usd
        BuildState(target_seconds=target_seconds).write(episode)
        self.session.add(episode)
        await self.session.flush()
        episode.workflow_id = episode_build_workflow_id(episode.id)
        await self.session.flush()
        await self.session.refresh(episode)
        await progress(self.session, episode, universe_id)
        log.info("episode.created", episode_id=str(episode.id), number=number)
        return episode

    async def _open(self, episode_id: UUID) -> tuple[EpisodeRow, BuildState]:
        row = await episode_row(self.session, episode_id, lock=True)
        return row, BuildState.read(row.episode)

    async def _save(self, row: EpisodeRow, state: BuildState) -> models.Episode:
        state.write(row.episode)
        await self.session.flush()
        await progress(self.session, row.episode, row.universe.id)
        return row.episode

    # ------------------------------------------------------------------ asking
    async def write_script(self, episode_id: UUID, message: str = "") -> models.Episode:
        """The showrunner is asked for the script, or for another version of it."""
        row, state = await self._open(episode_id)
        expect(
            row.episode,
            "draft",
            "script_review",
            "blocking",
            "animatic_review",
            "generating",
            "final_review",
        )
        if missing := await self.deps.scripts().missing(self.session, row.universe.id):
            said = {"character": "un personnage", "location": "un lieu"}
            raise InvalidInput(
                f"Il faut d’abord {' et '.join(said[m] for m in missing)} dans le canon",
                field="canon",
                missing=missing,
            )
        state.before = row.episode.status
        state.message = message.strip()
        state.conflict = None
        state.reply = ""
        state.ask("script")
        row.episode.status = "planning"
        return await self._save(row, state)

    async def redraw(self, episode_id: UUID, note: str = "") -> models.Episode:
        """The shot list again, with what the person asks of it; without a word, the one that
        failed."""
        row, state = await self._open(episode_id)
        expect(row.episode, "blocking", "animatic_review", "generating", "final_review")
        if state.drawn is not None and state.drawn == row.episode.story_ir and not note.strip():
            raise InvalidInput("Dites ce qu’il faut changer au découpage", field="note")
        state.shot_message = note.strip()
        state.ask("shots")
        row.episode.status = "blocking"
        return await self._save(row, state)

    async def write_sheet(self, episode_id: UUID, note: str = "") -> models.Episode:
        """The continuity sheet, or the same with what the person asks of it."""
        row, state = await self._open(episode_id)
        expect(row.episode, "blocking", "animatic_review")
        if state.continuity.sheet is not None and not note.strip():
            raise InvalidInput("Dites ce qu’il faut changer à la fiche", field="note")
        state.continuity.message = note.strip()
        state.continuity.wanted = True
        state.ask("continuity")
        return await self._save(row, state)

    async def compare_board(self, episode_id: UUID) -> models.Episode:
        """The images of the storyboard, looked at together again."""
        row, state = await self._open(episode_id)
        expect(row.episode, "blocking", "animatic_review")
        if state.continuity.sheet is None:
            raise InvalidStateTransition("Cet épisode n’a pas de fiche de continuité")
        board = await self.deps.storyboards(self.session).plan(episode_id)
        if not board.drawn or board.jobs():
            raise InvalidStateTransition("Le storyboard n’est pas encore complet")
        if not state.continuity.to_compare(board.shown):
            raise InvalidStateTransition("Ces images ont déjà été comparées")
        state.ask("board_check")
        return await self._save(row, state)

    async def watch_film(self, episode_id: UUID) -> models.Episode:
        """The finished film, watched as a whole. Once it is published it stays as it is: what is
        said of it serves the next one."""
        row, state = await self._open(episode_id)
        expect(row.episode, *WATCHABLE)
        montage = self.deps.montage()
        film = await montage.plan(self.session, episode_id)
        if not await montage.assembled(self.session, film):
            raise InvalidStateTransition("Le montage se prépare encore : attendez-le")
        if not state.continuity.to_watch(film.shown):
            raise InvalidStateTransition("Ce film a déjà été regardé")
        state.ask("film_check")
        return await self._save(row, state)

    async def launched(
        self, episode_id: UUID, step: Step, *, then: Step | None = None
    ) -> models.Episode:
        """Images or clips were asked for: what had stopped them no longer does. `then`: what
        the price said yes to also holds, done once they are all there."""
        row, state = await self._open(episode_id)
        state.done(step)
        if then is not None:
            state.ask(then)
        if step == "clips" and row.episode.status == "final_review":
            row.episode.status = "generating"  # its montage waits for them
        return await self._save(row, state)

    async def catch_up(self, episode_id: UUID) -> models.Episode:
        """The episode reads the canon as it is now."""
        row, state = await self._open(episode_id)
        if row.episode.status in CLOSED:
            raise InvalidStateTransition("Cet épisode est terminé")
        conflicts = await BranchService(self.session).catch_up(row.universe.id, row.episode.branch)
        if conflicts:
            raise BranchConflict(
                "Le canon contredit maintenant cet épisode",
                branch=row.episode.branch,
                conflicts=[c.model_dump(mode="json") for c in conflicts],
            )
        if await self.deps.shot_lists().shots(self.session, episode_id):
            await self.deps.compiler(self.session).compile(episode_id)
        return await self._save(row, state)

    async def retry(self, episode_id: UUID) -> models.Episode:
        """What failed for a reason that may have passed, again."""
        row, state = await self._open(episode_id)
        if state.problem is None:
            raise InvalidStateTransition("Rien n’a échoué dans cet épisode")
        step = state.problem.step
        if step == "script":
            return await self.write_script(episode_id, state.message)
        if row.episode.status == "published" and step == "export":
            state.ask(step)  # the files of its new montage (ADR 0026)
            return await self._save(row, state)
        if step in ("export", "publication"):
            raise InvalidStateTransition("Validez de nouveau l’épisode pour le publier")
        state.ask(step)
        if step not in THOUGHT:
            state.done(step)
        return await self._save(row, state)

    # ------------------------------------------------------------------ the montage
    async def set_moment(self, episode_id: UUID, shot_id: UUID | None) -> models.Episode:
        """The shot one of the openings shows first; none: the studio chooses it."""
        row, state = await self._open(episode_id)
        expect(row.episode, "final_review")
        if shot_id is not None:
            shot = await self.session.get(models.Shot, shot_id)
            if shot is None or shot.episode_id != episode_id:
                raise NotFound(f"shot {shot_id} is not in this episode")
        state.moment = shot_id
        return await self._save(row, state)

    # ------------------------------------------------------------------ the gates
    async def approve(
        self, episode_id: UUID, gate: Gate, *, reviewer: str, note: str | None = None
    ) -> models.Episode:
        row, state = await self._open(episode_id)
        await pass_gate(self.deps, self.session, row, state, gate, reviewer=reviewer, note=note)
        return await self._save(row, state)

    async def refused(
        self,
        episode_id: UUID,
        gate: Gate,
        *,
        reviewer: str,
        note: str = "",
        shots: Sequence[UUID] = (),
    ) -> None:
        """A person says no: kept with their words. What is made again is another call."""
        self.session.add(
            models.Review(
                item_type="episode",
                item_id=episode_id,
                verdict="fix",
                note=note.strip() or None,
                note_anchor={"gate": gate, "shots": [str(i) for i in shots]},
                reviewer=reviewer,
            )
        )
        await self.session.flush()

    # ------------------------------------------------------------------ interrupting
    async def pause(self, episode_id: UUID, paused: bool) -> models.Episode:
        """What was asked for finishes; nothing else starts until it is resumed."""
        row, state = await self._open(episode_id)
        state.paused = paused
        return await self._save(row, state)

    async def set_mode(self, episode_id: UUID, mode: str) -> models.Episode:
        row, state = await self._open(episode_id)
        row.episode.mode = mode
        return await self._save(row, state)

    async def set_budget(self, episode_id: UUID, budget_usd: Decimal) -> models.Episode:
        """A larger budget also clears the stop it caused."""
        row, state = await self._open(episode_id)
        row.episode.budget_usd = budget_usd
        if state.problem is not None and state.problem.code == "budget_exceeded":
            state.problem = None
        return await self._save(row, state)

    async def amend(self, episode_id: UUID, instruction: str) -> int:
        """An instruction for the images and clips that wait their turn. How many it reached."""
        g = models.Generation
        waiting = list(
            await self.session.scalars(
                select(g.id).where(g.episode_id == episode_id, g.status == "queued")
            )
        )
        assert self.deps.presets is not None
        return await amend_queued(
            self.deps.generations(self.session),
            waiting,
            instruction,
            phrase=self.deps.presets.amendment,
        )

    async def abandon(self, episode_id: UUID) -> models.Episode:
        """The episode is put away: its branch closes, the canon never hears of it."""
        row, state = await self._open(episode_id)
        if row.episode.status in ("publishing", "published", "abandoned"):
            raise InvalidStateTransition("Un épisode publié ou abandonné ne s’abandonne plus")
        await self.deps.scripts().withdraw(self.session, state)
        await BranchService(self.session).abandon(row.universe.id, row.episode.branch)
        row.episode.status = "abandoned"
        state.asked = []
        state.problem = None
        return await self._save(row, state)


__all__ = ["EpisodeService"]
