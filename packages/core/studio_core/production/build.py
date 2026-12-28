"""What an episode does by itself between two decisions of a person (docs/plan.md 12; ticket
M5-03, ADR 0014).

    next   read from the database: what can start now, inside `build` of production.yaml
    think  a step Claude does: the script, the shot list, the continuity sheet and its checks
    make   a step the studio does: the animatic, the montage, the files, the publication
    stop   the person cancels: what waits is given up, what was asked for finishes

`EpisodeBuildWorkflow` asks `next` at each turn and ends when nothing is left to do without a
person: a gate, a launch, a clip to review. In Autopilot, `next` launches what a person would
have launched, inside the budget of the episode, and passes the animatic gate alone when the
canon check found nothing. The script and the finished episode always wait for a person.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.db import models
from studio_core.errors import BudgetExceeded, ConfigError, StudioError
from studio_core.ir.generation import GenerationUnitIR
from studio_core.lab.jobs import ACTIVE_STATUSES
from studio_core.lab.orchestration import BuildJob, EpisodePlan, GenerationFailure
from studio_core.lab.runner import GenerationRunner
from studio_core.ledger.branches import BranchService
from studio_core.logging import get_logger
from studio_core.production.gates import pass_gate
from studio_core.production.script import SHOWRUNNER, EpisodeRow, episode_row
from studio_core.production.shotlist import is_drawn
from studio_core.production.state import BuildState, Contradiction, Step, WayOut, progress
from studio_core.production.storyboard import total_usd
from studio_core.production.take_state import UNDER_WAY

if TYPE_CHECKING:
    from studio_core.deps import StudioDeps

log = get_logger("production.build")
CONDUCTOR = "agent:episode"


class EpisodeBuild:
    def __init__(self, deps: StudioDeps) -> None:
        self.deps = deps

    # ------------------------------------------------------------------ what is next
    async def next(self, episode_id: UUID, running: Sequence[str] = ()) -> EpisodePlan:
        """What can start now. `running`: the keys of what is under way."""
        async with self.deps.db.session() as s:
            row = await episode_row(s, episode_id, lock=True)
            state = BuildState.read(row.episode)
            before = (row.episode.status, row.episode.build)
            jobs = [] if state.paused else await self._jobs(s, row, state, running)
            state.write(row.episode)
            if (row.episode.status, row.episode.build) != before:
                await progress(s, row.episode, row.universe.id)
            return EpisodePlan(
                status=row.episode.status,
                paused=state.paused,
                jobs=[j for j in jobs if j.key not in running],
            )

    async def _jobs(
        self, s: AsyncSession, row: EpisodeRow, state: BuildState, running: Sequence[str]
    ) -> list[BuildJob]:
        episode = row.episode
        match episode.status:
            case "planning":
                return [BuildJob("think", "script", "script")] if "script" in state.asked else []
            case "publishing":
                montage = self.deps.montage()
                ready = await montage.exported(s, await montage.plan(s, episode.id))
                step = "publication" if ready else "export"
                return [BuildJob("make", step, step)]
            case "blocking" if not is_drawn(episode, state):
                return [BuildJob("think", "shots", "shots")] if "shots" in state.asked else []
            case "blocking" | "animatic_review" | "generating" | "final_review":
                pass
            case "published" if "export" in state.asked:  # its montage changed (ADR 0026)
                return [BuildJob("make", "export", "export")]
            case "published" if "film_check" in state.asked:
                return [BuildJob("think", "film_check", "film_check")]
            case _:
                return []
        jobs = await self._pictures(s, episode, running)
        if "continuity" in state.asked:  # nothing new is drawn before it is written
            return [BuildJob("think", "continuity", "continuity"), *jobs]
        drawing = bool(jobs) or _drawing(running)
        if episode.status in ("blocking", "animatic_review") and not drawing:
            jobs = await self._storyboard(s, row, state, running)
        if episode.status in ("generating", "final_review"):
            jobs += await self._clips(s, row, state, running)
        return jobs

    async def _pictures(
        self, s: AsyncSession, episode: models.Episode, running: Sequence[str]
    ) -> list[BuildJob]:
        """The key images and the lines asked for and not there yet, as many as may run."""
        assert self.deps.production is not None
        g, t = models.Generation, models.Take
        rows = list(
            await s.scalars(
                select(g)
                .outerjoin(t, t.generation_id == g.id)
                .where(g.episode_id == episode.id, g.status.in_(ACTIVE_STATUSES), t.id.is_(None))
                .order_by(g.created_at, g.id)
            )
        )
        rows = await self.deps.storyboards(s).in_turn(episode.id, rows) if rows else []
        limits = self.deps.production.build
        room = {
            "image": limits.images - _count(running, "image"),
            "voice": limits.voices - _count(running, "voice"),
        }
        jobs = []
        for made in rows:
            kind = "voice" if made.media == "audio" else "image"
            key = f"{kind}:{made.id}"
            if key in running or room[kind] <= 0:
                continue
            room[kind] -= 1
            jobs.append(BuildJob("generation", key, str(made.id)))
        return jobs

    async def _storyboard(
        self, s: AsyncSession, row: EpisodeRow, state: BuildState, running: Sequence[str]
    ) -> list[BuildJob]:
        """No image is being made: the next step is the animatic, or its gate."""
        episode = row.episode
        boards = self.deps.storyboards(s)
        board = await boards.plan(episode.id)
        alone = episode.mode == "autopilot" and state.problem is None
        if state.continuity.stopped:  # a person answers first
            return []
        if alone:
            never = await boards.wanted(board, never_asked=True)
            cost = total_usd(never)
            if never and state.continuity.sheet is not None:
                cost += (await self.deps.continuity().board_estimate(s, episode.id)).usd
            if never and await self._afford(state, "storyboard", cost, episode.id):
                state.write(episode)
                await boards.launch(episode.id, never, by=CONDUCTOR)
                if state.continuity.sheet is not None:
                    state.ask("board_check")  # paid with the images, done once they are there
                state.images = BuildState.read(episode).images
                return await self._pictures(s, episode, running)
        if not (board.drawn and board.heard):
            return []
        jobs = []
        fresh = state.continuity.to_compare(board.shown)
        if not fresh:
            state.done("board_check")
        elif alone and "board_check" not in state.asked:
            compared = await self.deps.continuity().board_estimate(s, episode.id)
            if await self._afford(state, "board_check", compared.usd, episode.id):
                state.ask("board_check")
        if "board_check" in state.asked:
            jobs.append(BuildJob("think", "board_check", "board_check"))
        film = await boards.animatic(episode.id, board)
        if film is None:
            failed = state.problem is not None and state.problem.step == "animatic"
            return jobs if failed else [*jobs, BuildJob("make", "animatic", "animatic")]
        if episode.status == "blocking":
            episode.status = "animatic_review"
            log.info("episode.animatic_ready", episode_id=str(episode.id))
        agree = not fresh and not state.continuity.blocking(state.continuity.of_board(board.shown))
        if alone and agree and not state.findings and not state.shot_notes:
            await pass_gate(self.deps, s, row, state, "animatic", reviewer=CONDUCTOR)
        return jobs  # past its gate, `_jobs` goes on with the clips

    async def _clips(
        self, s: AsyncSession, row: EpisodeRow, state: BuildState, running: Sequence[str]
    ) -> list[BuildJob]:
        """The clips launched whose turn has come, and the end of them all."""
        assert self.deps.production is not None
        episode = row.episode
        compiler, takes = self.deps.compiler(s), self.deps.takes(s)
        units = await compiler.units(episode.id)
        known = await takes.of_units([u.id for u in units])
        if episode.mode == "autopilot" and state.problem is None:
            most = self.deps.production.takes.max_per_unit
            never = [
                u.id
                for u in units
                if u.status == "pending" and not u.launched_key and len(known[u.id]) < most
            ]
            if never:
                launch = await takes.plan(episode.id, never)
                film, cost = self.deps.film_check(), launch.usd
                if watched := film.checks(episode) and "film_check" not in state.asked:
                    shots = [i for c in launch.clips for i in c.row.shot_ids]
                    cost += (await film.estimate(s, episode.id, shots)).usd
                if await self._afford(state, "clips", cost, episode.id):
                    await takes.launch(launch, created_by=CONDUCTOR)
                    if watched:
                        state.ask("film_check")  # paid with the clips, done once they are kept
                units = await compiler.units(episode.id)
                known = await takes.of_units([u.id for u in units])
        if units and all(u.status == "approved" for u in units):
            if episode.status == "generating":
                episode.status = "final_review"
                log.info("episode.clips_ready", episode_id=str(episode.id))
            montage = self.deps.montage()
            plan = await montage.plan(s, episode.id)
            if await montage.assembled(s, plan):
                film = self.deps.film_check()
                if not state.continuity.to_watch(plan.shown):
                    state.done("film_check")
                elif (
                    episode.mode == "autopilot"
                    and state.problem is None
                    and film.checks(episode)
                    and "film_check" not in state.asked
                ):
                    watching = await film.estimate(s, episode.id)
                    if await self._afford(state, "film_check", watching.usd, episode.id):
                        state.ask("film_check")
                asked = "film_check" in state.asked
                return [BuildJob("think", "film_check", "film_check")] if asked else []
            failed = state.problem is not None and state.problem.step == "assembly"
            return [] if failed else [BuildJob("make", "assembly", "assembly")]
        episode.status = "generating"  # a clip was refused, or changed, after the last one
        status = {u.key: u.status for u in units}
        room = self.deps.production.build.clips - _count(running, "clip")
        jobs = []
        for unit in units:
            key = f"clip:{unit.id}"
            before = GenerationUnitIR.model_validate(unit.unit_ir).previous_unit_id
            if key in running or room <= 0:
                continue
            if not _under_way(known[unit.id]):
                if not _launched(unit, known[unit.id]):
                    continue
                if before is not None and status.get(before) != "approved":
                    continue  # it starts from the last image of that clip
            room -= 1
            jobs.append(BuildJob("clip", key, str(unit.id)))
        return jobs

    async def _afford(self, state: BuildState, step: Step, usd: object, episode_id: UUID) -> bool:
        """The Autopilot spends inside the budget of the episode, and stops before it is out."""
        assert self.deps.ui is not None
        estimate = await self.deps.guard.estimate_usd(
            usd,  # type: ignore[arg-type]
            confirm_above_usd=self.deps.ui.confirm_above_usd,
            scope="episode",
            episode_id=episode_id,
        )
        if (cap := estimate.blocking) is None:
            return True
        state.failed(
            step,
            BudgetExceeded(
                f"Il faudrait {estimate.usd} $, et il reste {cap.remaining_usd} $ au budget",
                scope=cap.scope,
                requested_usd=str(estimate.usd),
                remaining_usd=str(cap.remaining_usd),
            ),
        )
        return False

    # ------------------------------------------------------------------ steps
    async def think(self, episode_id: UUID, step: Step) -> None:
        """The script, the shot list or the continuity sheet. No session is held while Claude
        thinks; what goes wrong is written for the person, and asked again only by them."""
        async with self.deps.db.session() as s:
            row = await episode_row(s, episode_id)
            if step not in BuildState.read(row.episode).asked:
                return  # cancelled, or an earlier attempt did it
        try:
            match step:
                case "script":
                    await self._script(episode_id)
                case "shots":
                    await self._shots(episode_id)
                case "continuity":
                    await self._continuity(episode_id)
                case "board_check":
                    await self._board_check(episode_id)
                case "film_check":
                    await self._film_check(episode_id)
                case _:  # pragma: no cover - the workflow asks what `next` gave it
                    raise ConfigError(f"nobody thinks about {step!r}")
        except StudioError as exc:
            await self.failed(episode_id, step, exc)

    async def _script(self, episode_id: UUID) -> None:
        scripts = self.deps.scripts()
        async with self.deps.db.session() as s:
            asked = BuildState.read((await episode_row(s, episode_id)).episode).message
        written = await scripts.write(episode_id, message=asked)
        async with self.deps.db.session() as s:
            row = await episode_row(s, episode_id, lock=True)
            state = BuildState.read(row.episode)
            if "script" not in state.asked:
                log.info("script.dropped", episode_id=str(episode_id))
                return
            if written.story is not None:
                await scripts.record(
                    s,
                    episode_id,
                    written.story,
                    author=SHOWRUNNER,
                    findings=written.findings,
                    reply=written.reply,
                )
            else:  # it answers instead of writing: the canon says otherwise
                row.episode.status = state.before
                state.reply = written.reply
                state.conflict = (
                    None
                    if written.conflict is None
                    else Contradiction(
                        explanation=written.conflict.explanation,
                        options=[
                            WayOut(label=o.label, intent=o.intent) for o in written.conflict.options
                        ],
                    )
                )
                state.done("script")
                state.write(row.episode)
            await progress(s, row.episode, row.universe.id)

    async def _shots(self, episode_id: UUID) -> None:
        lists = self.deps.shot_lists()
        made = await lists.write(episode_id)
        async with self.deps.db.session() as s:
            row = await episode_row(s, episode_id, lock=True)
            if "shots" not in BuildState.read(row.episode).asked:
                log.info("shots.dropped", episode_id=str(episode_id))
                return
            await lists.record(s, episode_id, made)
            await progress(s, row.episode, row.universe.id)

    async def _continuity(self, episode_id: UUID) -> None:
        service = self.deps.continuity()
        written = await service.write(episode_id)
        async with self.deps.db.session() as s:
            row = await episode_row(s, episode_id, lock=True)
            if "continuity" not in BuildState.read(row.episode).asked:
                log.info("continuity.dropped", episode_id=str(episode_id))
                return
            await service.record(s, episode_id, written)

    async def _board_check(self, episode_id: UUID) -> None:
        service = self.deps.continuity()
        read = await service.compare(episode_id)
        async with self.deps.db.session() as s:
            row = await episode_row(s, episode_id, lock=True)
            if "board_check" not in BuildState.read(row.episode).asked:
                log.info("board_check.dropped", episode_id=str(episode_id))
                return
            await service.record_board(s, episode_id, read)

    async def _film_check(self, episode_id: UUID) -> None:
        film = self.deps.film_check()
        read = await film.watch(episode_id)
        async with self.deps.db.session() as s:
            row = await episode_row(s, episode_id, lock=True)
            if "film_check" not in BuildState.read(row.episode).asked:
                log.info("film_check.dropped", episode_id=str(episode_id))
                return
            await film.record(s, episode_id, read)

    async def make(self, episode_id: UUID, step: Step) -> None:
        """What the studio does itself. It costs nothing, and gives the same thing twice."""
        try:
            if step == "assembly":
                await self.deps.montage().assemble(episode_id)
            elif step == "export":
                await self.deps.montage().export(episode_id)
                await self._out_again(episode_id)
            elif step == "animatic":
                async with self.deps.db.session() as s:
                    await self.deps.storyboards(s).make_animatic(episode_id)
                    # A new one of the same stage changes nothing else: the screen is told here.
                    row = await episode_row(s, episode_id)
                    await progress(s, row.episode, row.universe.id)
            elif step == "publication":
                async with self.deps.db.session() as s:
                    await self._publish(s, episode_id)
                await self._enrich(episode_id)
            else:  # pragma: no cover - the workflow asks what `next` gave it
                raise ConfigError(f"nobody makes {step!r}")
        except StudioError as exc:
            await self.failed(episode_id, step, exc)

    async def _publish(self, s: AsyncSession, episode_id: UUID) -> None:
        """The facts of the episode enter the canon of every episode after it."""
        row = await episode_row(s, episode_id, lock=True)
        state = BuildState.read(row.episode)
        if row.episode.status != "publishing":
            return
        state.release = await self.deps.montage().release(s, episode_id)
        await BranchService(s).publish(
            row.universe.id,
            row.episode.branch,
            author=state.publisher or CONDUCTOR,
            episode_id=episode_id,
        )
        row.episode.status = "published"
        row.episode.published_at = func.now()
        state.done("publication")
        state.write(row.episode)
        await s.flush()
        await progress(s, row.episode, row.universe.id)
        log.info("episode.published", episode_id=str(episode_id))

    async def _out_again(self, episode_id: UUID) -> None:
        """The files of a published episode, made of another montage, take the place of the ones
        it had. What was already sent to the networks keeps its own (ADR 0026)."""
        async with self.deps.db.session() as s:
            row = await episode_row(s, episode_id, lock=True)
            state = BuildState.read(row.episode)
            if row.episode.status != "published" or "export" not in state.asked:
                return
            montage = self.deps.montage()
            if not await montage.exported(s, await montage.plan(s, episode_id)):
                return  # another version was put in use meanwhile: its files come next
            state.release = await montage.release(s, episode_id)
            state.done("export")
            state.write(row.episode)
            await progress(s, row.episode, row.universe.id)
        log.info("episode.released_again", episode_id=str(episode_id))

    async def _enrich(self, episode_id: UUID) -> None:
        """The episode is out: what follows is a gift to the next ones, never a failure."""
        try:
            found = await self.deps.enrichment().propose(episode_id)
        except Exception:
            log.exception("episode.not_enriched", episode_id=str(episode_id))
            return
        if found:
            async with self.deps.db.session() as s:
                row = await episode_row(s, episode_id, lock=True)
                state = BuildState.read(row.episode)
                state.candidates = [*state.candidates, *found]
                state.write(row.episode)
                await progress(s, row.episode, row.universe.id)

    async def failed(self, episode_id: UUID, step: Step, exc: Exception) -> None:
        """What stopped a step, for the person; the episode goes back to where it can be asked
        again."""
        async with self.deps.db.session() as s:
            row = await episode_row(s, episode_id, lock=True)
            state = BuildState.read(row.episode)
            state.failed(step, exc)
            if row.episode.status == "planning":
                row.episode.status = state.before
            elif row.episode.status == "publishing":
                row.episode.status = "final_review"
            state.write(row.episode)
            await progress(s, row.episode, row.universe.id)
        log.warning("episode.step_failed", episode_id=str(episode_id), step=step, error=str(exc))

    # ------------------------------------------------------------------ stopping
    async def stop(self, episode_id: UUID, *, keep_mode: bool = False) -> None:
        """What waits is given up and costs nothing; what a provider was asked for finishes.
        The Autopilot hands the episode back."""
        async with self.deps.db.session() as s:
            row = await episode_row(s, episode_id, lock=True)
            state = BuildState.read(row.episode)
            state.asked = [i for i in state.asked if i == "publication"]
            if row.episode.status == "planning":
                row.episode.status = state.before
            if row.episode.mode == "autopilot" and not keep_mode:
                row.episode.mode = "copilot"
            state.write(row.episode)
            takes = self.deps.takes(s)
            units = await self.deps.compiler(s).units(episode_id)
            known = await takes.of_units([u.id for u in units])
            for unit in units:
                if not any(t.status in UNDER_WAY for t in known[unit.id]):
                    unit.launched_key = ""
            g = models.Generation
            waiting = list(
                await s.scalars(
                    select(g.id).where(g.episode_id == episode_id, g.status == "queued")
                )
            )
            await progress(s, row.episode, row.universe.id)
        for generation_id in waiting:
            await GenerationRunner(self.deps).finish(
                generation_id, "cancelled", GenerationFailure("cancelled", "Annulé")
            )
        async with self.deps.db.session() as s:
            for unit in units:
                await self.deps.takes(s).step(unit.id, cancel=True)
        log.info("episode.stopped", episode_id=str(episode_id), waiting=len(waiting))


def _count(running: Sequence[str], kind: str) -> int:
    return sum(1 for key in running if key.startswith(f"{kind}:"))


def _drawing(running: Sequence[str]) -> bool:
    return _count(running, "image") + _count(running, "voice") > 0


def _under_way(takes: Sequence[models.Take]) -> bool:
    """Its last take is not finished."""
    return bool(takes) and takes[0].status in (*UNDER_WAY, "provider_failed")


def _launched(unit: models.GenerationUnit, takes: Sequence[models.Take]) -> bool:
    """A person launched it, and no take answers its request yet."""
    launched = unit.launched_key != "" and unit.launched_key == unit.cache_key
    return launched and all(t.cache_key != unit.cache_key for t in takes)


__all__ = ["CONDUCTOR", "EpisodeBuild"]
