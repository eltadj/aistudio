"""The shots of a script (docs/plan.md 11 and 12; tickets M4-01, M5-03).

The cinematographer draws the list once the script is approved. When a person then changes only
what somebody says, the shots stay and say the new words: Claude is not paid again.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Any
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.agents.production import AgentEstimate, ShotBrief
from studio_core.agents.showrunner import cast_of
from studio_core.agents.structured import EpisodeLLM
from studio_core.agents.tools import CanonReader
from studio_core.compiler.lowering import ShotListInvalid, beats_of, fit_durations, speech_seconds
from studio_core.config import ShotsConfig
from studio_core.db import models
from studio_core.errors import InvalidStateTransition
from studio_core.ir.shot import ShotIR
from studio_core.ir.story import StoryIR
from studio_core.lab.style import style_facts
from studio_core.ledger.lint.linter import UniverseLinter
from studio_core.logging import get_logger
from studio_core.production.script import EpisodeRow, changes_of, episode_row, story_of
from studio_core.production.state import BuildState, Continuity, ShotNote, expect

if TYPE_CHECKING:
    from studio_core.deps import StudioDeps

log = get_logger("production.shotlist")


@dataclass(frozen=True)
class ShotList:
    shots: list[ShotIR]
    notes: list[ShotNote]
    cost_usd: Decimal = Decimal(0)
    reworded: bool = False  # the shots known already, saying new words


def _skeleton(story: StoryIR) -> list[Any]:
    """A script without the words said: what the shots were drawn for."""
    return [
        story.target_seconds,
        story.aspect,
        *(
            [
                p.beat.beat_id,
                p.scene_number,
                p.beat_number,
                p.scene.time_of_day,
                p.scene.weather,
                p.beat.summary,
                p.beat.purpose,
                p.beat.location,
                p.beat.cast,
                p.beat.proposed_events,
                [(line.line_id, line.speaker) for line in p.beat.dialogue],
            ]
            for p in beats_of(story)
        ),
    ]


def reworded(
    before: StoryIR, after: StoryIR, shots: Sequence[ShotIR], config: ShotsConfig
) -> list[ShotIR] | None:
    """The same shots saying the new words, when nothing else changed and they still fit."""
    if not shots or _skeleton(before) != _skeleton(after):
        return None
    lines = {line.line_id: line for p in beats_of(after) for line in p.beat.dialogue}
    said = [[lines[i.line_id] for i in s.dialogue if i.line_id in lines] for s in shots]
    if any(speech_seconds(s, config) > config.max_s for s in said):
        return None
    try:
        lengths = fit_durations(
            [s.duration_s for s in shots],
            [speech_seconds(s, config) for s in said],
            after.target_seconds,
            config,
        )
    except ShotListInvalid:
        return None
    return [
        s.model_copy(update={"dialogue": d, "duration_s": length})
        for s, d, length in zip(shots, said, lengths, strict=True)
    ]


def is_drawn(episode: models.Episode, state: BuildState) -> bool:
    """The shots are those of the script as it is, and nobody asked to change them."""
    return state.drawn is not None and state.drawn == episode.story_ir and not state.shot_message


class ShotListService:
    def __init__(self, deps: StudioDeps) -> None:
        self.deps = deps

    async def _brief(
        self, session: AsyncSession, row: EpisodeRow, story: StoryIR | None = None
    ) -> tuple[ShotBrief, StoryIR]:
        story = story or story_of(row.episode)
        if story is None:
            raise InvalidStateTransition("Cet épisode n’a pas encore de script")
        canon = await CanonReader.open(
            session, row.universe, branch=row.episode.branch, episode=row.episode.number
        )
        note = BuildState.read(row.episode).shot_message
        cast = cast_of(canon)
        return (
            ShotBrief(
                series=row.series.name,
                story=story,
                cast=cast,
                style=style_facts(row.universe.style),
                marks=canon.marks,
                changes=changes_of(story, cast),
                note=note,
                current=await self.shots(session, row.episode.id) if note else [],
            ),
            story,
        )

    async def estimate(
        self, session: AsyncSession, episode_id: UUID, *, story: StoryIR | None = None
    ) -> AgentEstimate:
        """The shot list of the script of the episode, or of another it may take."""
        brief, _ = await self._brief(session, await episode_row(session, episode_id), story)
        agents = self.deps.scripts().agents()
        return agents.estimate(agents.shots(brief))

    async def shots(self, session: AsyncSession, episode_id: UUID) -> list[ShotIR]:
        s = models.Shot
        rows = await session.scalars(
            select(s).where(s.episode_id == episode_id).order_by(s.ordinal)
        )
        return [ShotIR.model_validate(row.shot_ir) for row in rows]

    async def ready(self, session: AsyncSession, episode_id: UUID) -> bool:
        """The shots are those of the script as it is."""
        row = await episode_row(session, episode_id)
        state = BuildState.read(row.episode)
        return is_drawn(row.episode, state)

    async def write(self, episode_id: UUID) -> ShotList:
        """The shots of the script as it is. Nothing is recorded."""
        deps = self.deps
        async with deps.db.session() as s:
            row = await episode_row(s, episode_id)
            brief, story = await self._brief(s, row)
            state = BuildState.read(row.episode)
            known = await self.shots(s, episode_id)
        if state.drawn is not None and not state.shot_message and deps.production is not None:
            before = StoryIR.model_validate(state.drawn)
            if same := reworded(before, story, known, deps.production.shots):
                return ShotList(same, state.shot_notes, reworded=True)
        agents = deps.scripts().agents()
        run = await agents.run(agents.shots(brief), episode_id=episode_id)
        return ShotList(run.output, await self._lint(row, run.output), run.cost_usd)

    async def _lint(self, row: EpisodeRow, shots: Sequence[ShotIR]) -> list[ShotNote]:
        deps = self.deps
        if deps.lint is None or deps.llm_config is None or deps.llm is None:
            return []
        async with deps.db.session() as s:
            linter = UniverseLinter(
                s,
                EpisodeLLM(deps.llm, deps.guard, deps.llm_config, row.episode.id),
                model=deps.agent_models.for_agent("lint"),
                config=deps.lint,
            )
            found = await linter.lint_shots(row.universe.id, row.episode.branch, shots)
        return [ShotNote(shot=f.shot_id, finding=f.finding) for f in found]

    async def record(self, session: AsyncSession, episode_id: UUID, made: ShotList) -> None:
        """The shots of the episode from now on, and their clips."""
        row = await episode_row(session, episode_id, lock=True)
        episode = row.episode
        expect(episode, "blocking")
        sh = models.Shot
        rows = {
            r.key: r for r in await session.scalars(select(sh).where(sh.episode_id == episode_id))
        }
        state = BuildState.read(episode)
        reused = made.reworded and set(rows) == {s.shot_id for s in made.shots}
        if not reused:  # another list: its images are its own
            state.images = {}
            state.continuity = Continuity(wanted=True)
            await session.execute(
                update(sh).where(sh.episode_id == episode_id).values(approved_take_id=None)
            )
            await session.execute(
                delete(models.GenerationUnit).where(models.GenerationUnit.episode_id == episode_id)
            )
            await session.execute(delete(sh).where(sh.episode_id == episode_id))
            rows = {}
        for ordinal, shot in enumerate(made.shots, start=1):
            known = rows.get(shot.shot_id)
            if known is None:
                known = models.Shot(episode_id=episode_id, key=shot.shot_id, ordinal=ordinal)
                session.add(known)
            known.ordinal = ordinal
            known.shot_ir = shot.model_dump(mode="json")
            known.status = "planned" if known.approved_take_id is None else known.status
        state.drawn = episode.story_ir
        state.shot_notes = made.notes
        state.shot_message = ""
        state.done("shots")
        if state.continuity.missing:  # written with the shots, before anything is drawn
            state.ask("continuity")
        state.write(episode)
        await session.flush()
        await self.deps.compiler(session).compile(episode_id)
        log.info("shots.recorded", episode_id=str(episode_id), shots=len(made.shots), reused=reused)


__all__ = ["ShotList", "ShotListService", "is_drawn", "reworded"]
