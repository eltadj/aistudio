"""The gates of an episode (docs/plan.md 12): the script, the animatic, the finished episode.

The stage of the episode gives their order: a gate opens only at its own stage. A person passes
them; the conductor of the Autopilot may pass the animatic alone, never the two others.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.db import models
from studio_core.errors import BranchConflict, Forbidden, InvalidStateTransition
from studio_core.ledger.branches import BranchService
from studio_core.logging import get_logger
from studio_core.production.script import EpisodeRow
from studio_core.production.shotlist import is_drawn
from studio_core.production.state import BuildState, Gate, expect

if TYPE_CHECKING:
    from studio_core.deps import StudioDeps

log = get_logger("production.gates")


async def pass_gate(
    deps: StudioDeps,
    session: AsyncSession,
    row: EpisodeRow,
    state: BuildState,
    gate: Gate,
    *,
    reviewer: str,
    note: str | None = None,
) -> None:
    """The episode goes on. `state` is written by the caller."""
    episode = row.episode
    if gate != "animatic" and reviewer.startswith("agent:"):
        raise Forbidden("only a person passes this gate", gate=gate)
    if gate == "script":
        expect(episode, "script_review")
        await deps.scripts().approve(session, row, reviewer=reviewer)
        episode.status = "blocking"
        if is_drawn(episode, state):  # back to the script the shots were made from
            await session.flush()
            await deps.compiler(session).compile(episode.id)
        else:
            state.ask("shots")
    elif gate == "animatic":
        expect(episode, "animatic_review")
        boards = deps.storyboards(session)
        board = await boards.plan(episode.id)
        if board.jobs() or await boards.animatic(episode.id, board) is None:
            raise InvalidStateTransition("L’animatique se prépare encore : attendez-la")
        fresh = state.continuity.to_compare(board.shown)
        if fresh and "board_check" in state.asked:
            raise InvalidStateTransition("Claude compare encore les images : attendez-le")
        if fresh and reviewer.startswith("agent:"):
            raise Forbidden("only a person goes on without the comparison", gate=gate)
        if state.continuity.blocking(state.continuity.of_board(board.shown)):
            raise InvalidStateTransition(
                "Des images se contredisent : refaites-les, ou dites que c’est voulu"
            )
        state.animatic = (await boards.animatic_node(episode.id, board)).key
        episode.status = "generating"
        sh = models.Shot
        await session.execute(
            update(sh)
            .where(sh.episode_id == episode.id, sh.status.in_(("planned", "blocked")))
            .values(status="animatic_ok")
        )
        state.write(episode)
        await session.flush()
        await deps.compiler(session).compile(episode.id)  # clips follow the key images now
    else:
        expect(episode, "final_review")
        montage = deps.montage()
        film = await montage.plan(session, episode.id)
        if not await montage.assembled(session, film):
            raise InvalidStateTransition("Le montage se prépare encore : attendez-le")
        if state.continuity.to_watch(film.shown) and "film_check" in state.asked:
            raise InvalidStateTransition("Claude regarde encore le film : attendez-le")
        if state.continuity.blocking(state.continuity.of_film(film.shown)):
            raise InvalidStateTransition(
                "Le film se contredit : refaites ces plans, ou dites que c’est voulu"
            )
        merge = await BranchService(session).preview_merge(row.universe.id, episode.branch)
        if merge:
            raise BranchConflict(
                "Le canon a reçu entre-temps des faits qui contredisent cet épisode",
                branch=episode.branch,
                conflicts=[c.model_dump(mode="json") for c in merge],
            )
        state.problem = None
        state.publisher = reviewer
        state.ask("publication")
        episode.status = "publishing"
    session.add(
        models.Review(
            item_type="episode",
            item_id=episode.id,
            verdict="accept",
            note=note,
            note_anchor={"gate": gate},
            reviewer=reviewer,
        )
    )
    await session.flush()
    log.info("gate.passed", episode_id=str(episode.id), gate=gate, by=reviewer)


__all__ = ["pass_gate"]
