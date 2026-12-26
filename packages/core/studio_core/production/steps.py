"""The steps of an episode a person launches, priced the same way (docs/plan.md 12, 17):

    script       the showrunner writes it, with what the person asks
    shots        the shot list again, and the continuity sheet it needs
    continuity   that sheet again, with what the person asks
    storyboard   the key images and the voices that are missing; with `shots`, their images again;
                 with `mend`, those the check says are wrong. The check that follows is in the price
    board_check  the images of the storyboard, compared again
    clips        the clips that are missing; with `shots`, the clips that hold them again. Watching
                 the film they make is in the price
    film_check   the finished film, watched as a whole

`plan` says what a launch would make and cost, `start` asks for exactly that.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Literal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.db import models
from studio_core.errors import InvalidStateTransition, NotFound
from studio_core.production.continuity import DRAWING
from studio_core.production.episodes import EpisodeService
from studio_core.production.pictures import STORYBOARD
from studio_core.production.script import episode_row
from studio_core.production.state import CLOSED, WATCHABLE, BuildState, Gate, Step, expect
from studio_core.production.storyboard import Wanted, total_usd
from studio_core.production.takes import ClipLaunch

if TYPE_CHECKING:
    from studio_core.deps import StudioDeps

Launchable = Literal[
    "script", "shots", "continuity", "storyboard", "board_check", "clips", "film_check"
]
STAGES: dict[Launchable, tuple[str, ...]] = {
    "continuity": ("blocking", "animatic_review"),
    "board_check": DRAWING,
    "storyboard": ("blocking", "animatic_review", "generating", "final_review"),
    "clips": ("generating", "final_review"),
    "film_check": WATCHABLE,
}


@dataclass(frozen=True)
class StepPlan:
    step: Launchable
    usd: Decimal
    max_usd: Decimal
    note: str = ""
    model: str = ""
    wanted: Sequence[Wanted] = ()  # storyboard
    launch: ClipLaunch | None = None  # clips
    check_usd: Decimal = Decimal(0)  # of `usd`: looking at what is made, once it is there

    @property
    def images(self) -> int:
        return sum(w.kind == STORYBOARD for w in self.wanted)

    @property
    def lines(self) -> int:
        return len(self.wanted) - self.images

    @property
    def clips(self) -> int:
        return len(self.launch.clips) if self.launch else 0


def step_of_refusal(gate: Gate, shots: Sequence[UUID]) -> Launchable:
    """What is done again when a person asks for changes at a gate."""
    if gate == "script":
        return "script"
    if gate == "animatic":
        return "storyboard" if shots else "shots"
    return "clips"


class StepService:
    def __init__(self, session: AsyncSession, deps: StudioDeps) -> None:
        self.session = session
        self.deps = deps

    async def plan(
        self,
        episode_id: UUID,
        step: Launchable,
        *,
        note: str = "",
        shots: Sequence[UUID] = (),
        mend: bool = False,
    ) -> StepPlan:
        row = await episode_row(self.session, episode_id)
        if row.episode.status in CLOSED and step != "film_check":  # looking changes nothing
            raise InvalidStateTransition("Cet épisode est terminé")
        if step in STAGES:
            expect(row.episode, *STAGES[step])  # type: ignore[arg-type]
        if step == "script":
            cost = await self.deps.scripts().estimate(self.session, episode_id, message=note)
            return StepPlan(step, cost.usd, cost.max_usd, note, cost.model)
        if step == "shots":
            cost = await self.deps.shot_lists().estimate(self.session, episode_id)
            continuity = self.deps.continuity()
            sheet, tries = continuity.price(), self.deps.scripts().agents().max_attempts
            return StepPlan(step, cost.usd + sheet, cost.max_usd + sheet * tries, note, cost.model)
        if step == "continuity":
            cost = await self.deps.continuity().estimate(self.session, episode_id, note)
            return StepPlan(step, cost.usd, cost.max_usd, note, cost.model)
        if step == "storyboard":
            return await self._storyboard(row.episode, note, shots, mend=mend)
        if step == "board_check":
            cost = await self.deps.continuity().board_estimate(self.session, episode_id)
            return StepPlan(step, cost.usd, cost.max_usd, note, cost.model)
        if step == "film_check":
            cost = await self.deps.film_check().estimate(self.session, episode_id)
            return StepPlan(step, cost.usd, cost.max_usd, note, cost.model)
        launch = await self.deps.takes(self.session).plan(
            episode_id,
            await self._units(episode_id, shots) if shots else None,
            instruction=note,
        )
        film = self.deps.film_check()
        asked = "film_check" in BuildState.read(row.episode).asked  # and paid with other clips
        if not launch.clips or asked or not film.checks(row.episode):
            return StepPlan(step, launch.usd, launch.usd, note, launch=launch)
        check = await film.estimate(
            self.session, episode_id, [i for c in launch.clips for i in c.row.shot_ids]
        )
        return StepPlan(
            step,
            launch.usd + check.usd,
            launch.usd + check.max_usd,
            note,
            launch=launch,
            check_usd=check.usd,
        )

    async def _storyboard(
        self, episode: models.Episode, note: str, shots: Sequence[UUID], *, mend: bool
    ) -> StepPlan:
        boards, service = self.deps.storyboards(self.session), self.deps.continuity()
        board = await boards.plan(episode.id)
        each: dict[UUID, str] = {}
        if mend:
            each = service.to_mend(BuildState.read(episode).continuity, board)
            if not each:
                raise InvalidStateTransition("Aucune image n’est à corriger")
        again = [*shots, *(i for i in each if i not in shots)]
        wanted = await boards.wanted(board, again or None, instruction=note, each=each)
        usd = total_usd(wanted)
        if not wanted or not service.checks(episode):
            return StepPlan("storyboard", usd, usd, note, wanted=wanted)
        drawn = [w.shot_id for w in wanted if w.kind == STORYBOARD]
        check = await service.board_estimate(self.session, episode.id, drawn)
        return StepPlan(
            "storyboard",
            usd + check.usd,
            usd + check.max_usd,
            note,
            wanted=wanted,
            check_usd=check.usd,
        )

    async def _units(self, episode_id: UUID, shots: Sequence[UUID]) -> list[UUID]:
        units = await self.deps.compiler(self.session).units(episode_id)
        held = [u.id for u in units if set(u.shot_ids) & set(shots)]
        if set(shots) - {i for u in units for i in u.shot_ids}:
            raise NotFound("Un de ces plans n’est plus dans l’épisode")
        return held

    async def start(self, episode_id: UUID, plan: StepPlan, *, by: str) -> models.Episode:
        """Asks for what was priced. The caller commits, then wakes the episode."""
        episodes = EpisodeService(self.session, self.deps)
        if plan.step == "script":
            return await episodes.write_script(episode_id, plan.note)
        if plan.step == "shots":
            return await episodes.redraw(episode_id, plan.note)
        if plan.step == "continuity":
            return await episodes.write_sheet(episode_id, plan.note)
        if plan.step == "board_check":
            return await episodes.compare_board(episode_id)
        if plan.step == "film_check":
            return await episodes.watch_film(episode_id)
        if not (plan.wanted if plan.step == "storyboard" else plan.clips):
            raise InvalidStateTransition("Il n’y a rien à lancer")
        if plan.step == "storyboard":
            row = await episode_row(self.session, episode_id)
            if BuildState.read(row.episode).continuity.stopped:
                raise InvalidStateTransition(
                    "La fiche de continuité attend une réponse avant de dessiner"
                )
            await self.deps.storyboards(self.session).launch(episode_id, plan.wanted, by=by)
        else:
            assert plan.launch is not None
            await self.deps.takes(self.session).launch(plan.launch, created_by=by)
        then: Step = "board_check" if plan.step == "storyboard" else "film_check"
        return await episodes.launched(episode_id, plan.step, then=then if plan.check_usd else None)


__all__ = ["Launchable", "Step", "StepPlan", "StepService", "step_of_refusal"]
