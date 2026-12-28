"""Where an episode is, in one answer: what the studio is doing, and what it waits for from a
person (docs/plan.md 17; ticket M5-08). Read from the database, never stored."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.db import models
from studio_core.production.shotlist import is_drawn
from studio_core.production.state import BuildState, Step
from studio_core.production.take_state import UNDER_WAY

if TYPE_CHECKING:
    from studio_core.deps import StudioDeps

Wait = Literal[
    "script",  # ask for the script
    "answer",  # the canon says otherwise: choose a way out
    "script_gate",
    "shots",  # ask for the shot list
    "continuity",  # the sheet is missing, or says what a person must settle before the drawings
    "storyboard",  # launch the key images that are missing
    "board_check",  # compare the images: some changed since, or the comparison failed
    "contradictions",  # they contradict each other: draw one again, or say it is meant to be so
    "animatic_gate",
    "clips",  # launch the clips that are missing
    "takes",  # choose or refuse the clips that are ready
    "film_check",  # watch the finished film: a clip changed since, or the check failed
    "film_notes",  # it contradicts itself: film a shot again, or say it is meant to be so
    "final_gate",
]


@dataclass(frozen=True)
class Situation:
    doing: Step | None = None
    waits: Wait | None = None
    done: int = 0  # of `total`: images and lines, or clips
    total: int = 0


def waits_of(episode: models.Episode) -> Wait | None:
    """The same for a list of episodes, from the stage alone."""
    stage: dict[str, Wait] = {
        "draft": "script",
        "script_review": "script_gate",
        "blocking": "storyboard",
        "animatic_review": "animatic_gate",
        "generating": "clips",
        "final_review": "final_gate",
    }
    return stage.get(episode.status)


async def situation(deps: StudioDeps, session: AsyncSession, episode: models.Episode) -> Situation:
    state = BuildState.read(episode)
    match episode.status:
        case "draft":
            return Situation(waits="answer" if state.conflict else "script")
        case "planning":
            return Situation(doing="script")
        case "script_review":
            return Situation(waits="script_gate")
        case "publishing":
            return await _files(deps, session, episode, final=True)
        case "final_review":
            return await _files(deps, session, episode, final=False)
        case "generating":
            return await _clips(deps, session, episode)
        case "published" if "export" in state.asked:
            return await _again(deps, session, episode)
        case "published" if "film_check" in state.asked:
            return Situation(doing="film_check")
        case "blocking" | "animatic_review":
            pass
        case _:
            return Situation()
    if not is_drawn(episode, state):
        asked = "shots" in state.asked
        return Situation(doing="shots" if asked else None, waits=None if asked else "shots")
    if "continuity" in state.asked:
        return Situation(doing="continuity")
    boards = deps.storyboards(session)
    board = await boards.plan(episode.id)
    sounds = [s for c in board.cards for s in c.sounds if s.spec is not None]
    done = sum(c.made is not None for c in board.cards) + sum(s.made is not None for s in sounds)
    total = len(board.cards) + len(sounds)
    if board.jobs():
        return Situation(doing="storyboard", done=done, total=total)
    if state.continuity.stopped:
        return Situation(waits="continuity", done=done, total=total)
    if not (board.drawn and board.heard):
        return Situation(waits="storyboard", done=done, total=total)
    fresh = state.continuity.to_compare(board.shown)
    if fresh and "board_check" in state.asked:
        return Situation(doing="board_check", done=done, total=total)
    if await boards.animatic(episode.id, board) is None or episode.status == "blocking":
        failed = state.problem is not None and state.problem.step == "animatic"
        return Situation(doing=None if failed else "animatic", done=done, total=total)
    against = state.continuity.blocking(state.continuity.of_board(board.shown))
    waits: Wait = "board_check" if fresh else "contradictions" if against else "animatic_gate"
    return Situation(waits=waits, done=done, total=total)


async def _files(
    deps: StudioDeps, session: AsyncSession, episode: models.Episode, *, final: bool
) -> Situation:
    """The montage to watch, then, once it is approved, the files to publish."""
    service = deps.montage()
    plan = await service.plan(session, episode.id)
    if not plan.complete:  # a clip was refused or changed: the build goes back to them
        return await _clips(deps, session, episode)
    files = plan.files if final else plan.previews
    done, total = len(await service.found(session, files)), len(files)
    if done < total:
        problem = BuildState.read(episode).problem
        failed = not final and problem is not None and problem.step == "assembly"
        step: Step = "export" if final else "assembly"
        return Situation(doing=None if failed else step, done=done, total=total)
    if final:
        return Situation(doing="publication", done=done, total=total)
    state = BuildState.read(episode)
    fresh = state.continuity.to_watch(plan.shown)
    if fresh and "film_check" in state.asked:
        return Situation(doing="film_check", done=done, total=total)
    waits: Wait = "final_gate"
    if fresh and state.continuity.sheet is not None:
        waits = "film_check"
    elif state.continuity.blocking(state.continuity.of_film(plan.shown)):
        waits = "film_notes"
    return Situation(waits=waits, done=done, total=total)


async def _again(deps: StudioDeps, session: AsyncSession, episode: models.Episode) -> Situation:
    """A published episode whose montage a person changed: its files are made again (ADR 0026)."""
    service = deps.montage()
    plan = await service.plan(session, episode.id)
    done = await service.found(session, plan.previews) | await service.found(session, plan.files)
    names = {f.key for f in (*plan.previews, *plan.files)}
    return Situation(doing="export", done=len(done), total=len(names))


async def _clips(deps: StudioDeps, session: AsyncSession, episode: models.Episode) -> Situation:
    units = await deps.compiler(session).units(episode.id)
    known = await deps.takes(session).of_units([u.id for u in units])
    working = ready = missing = 0
    for unit in units:
        takes = known[unit.id]
        launched = unit.launched_key != "" and unit.launched_key == unit.cache_key
        if takes and takes[0].status in (*UNDER_WAY, "provider_failed"):
            working += 1
        elif unit.status == "approved":
            continue
        elif any(t.status == "needs_review" for t in takes):
            ready += 1
        elif launched:
            working += 1
        else:
            missing += 1
    return Situation(
        doing="clips" if working else None,
        waits="takes" if ready else "clips" if missing else None,
        done=sum(u.status == "approved" for u in units),
        total=len(units),
    )


__all__ = ["Situation", "Wait", "situation", "waits_of"]
