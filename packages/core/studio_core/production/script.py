"""The script of an episode (docs/plan.md 12 to 14; ticket M5-04).

    write    the showrunner writes it, or answers a question about it
    record   it becomes the script under review; what it changes in the canon is proposed on the
             branch of the episode, and waits for the person's yes to the script
    edit     a person changes it by hand
    approve  its changes enter the branch

A script approved once can be opened again: what it proposes then is the difference with what
the branch already holds (events that are gone are retconned, the others stay).
"""

from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.agents.production import AgentEstimate, ProductionAgents
from studio_core.agents.showrunner import Showrunner, WritingTask, Written, cast_of
from studio_core.agents.structured import EpisodeLLM
from studio_core.agents.tools import CanonReader
from studio_core.compiler.lowering import CastEntry, beats_of, check_length
from studio_core.compiler.script import story_ops
from studio_core.db import models
from studio_core.errors import (
    ChangeSetConflict,
    ChangeSetInvalid,
    ConfigError,
    InvalidInput,
    NotFound,
)
from studio_core.ir.story import StoryIR
from studio_core.lab.style import style_facts
from studio_core.ledger.branches import BranchService
from studio_core.ledger.changesets import ChangeSetService
from studio_core.ledger.events import EventOp, Retcon, StoredEvent
from studio_core.ledger.lint.base import LintFinding
from studio_core.ledger.lint.linter import UniverseLinter
from studio_core.ledger.lint.render import render_op
from studio_core.ledger.store import EventStore
from studio_core.logging import get_logger
from studio_core.production.state import BuildState, expect
from studio_core.providers.base import canonical_json

if TYPE_CHECKING:
    from studio_core.deps import StudioDeps

log = get_logger("production.script")
SHOWRUNNER = "agent:showrunner"
OPEN = (
    "draft",
    "planning",
    "script_review",
    "blocking",
    "animatic_review",
    "generating",
    "final_review",
)
REPLACED = "remplacé par une nouvelle version du script"


@dataclass(frozen=True)
class EpisodeRow:
    episode: models.Episode
    series: models.Series
    universe: models.Universe


def changes_of(story: StoryIR, cast: Mapping[str, CastEntry]) -> dict[str, list[str]]:
    """What each beat of a script changes in the canon, in words: "Mira wears the raincoat"."""
    names = {c.ref.entity_id: c.name for c in cast.values()}
    said: dict[str, list[str]] = {}
    for op in story_ops(story):
        beat = str(op.source_ref).removeprefix("script:beat ")
        said.setdefault(beat, []).append(
            render_op(op, lambda i: "nobody" if i is None else names.get(i, "somebody"))
        )
    return said


async def episode_row(session: AsyncSession, episode_id: UUID, *, lock: bool = False) -> EpisodeRow:
    ep, se, un = models.Episode, models.Series, models.Universe
    stmt = (
        select(ep, se, un)
        .join(se, se.id == ep.series_id)
        .join(un, un.id == se.universe_id)
        .where(ep.id == episode_id)
        .execution_options(populate_existing=True)
    )
    if lock:  # the budget writes `episodes` in its own transactions: never block its readers
        stmt = stmt.with_for_update(key_share=True, of=ep)
    row = (await session.execute(stmt)).one_or_none()
    if row is None:
        raise NotFound(f"episode {episode_id} not found")
    return EpisodeRow(row[0], row[1], row[2])


def story_of(episode: models.Episode) -> StoryIR | None:
    return StoryIR.model_validate(episode.story_ir) if episode.story_ir else None


def story_hash(story: StoryIR) -> str:
    return hashlib.sha256(canonical_json(story.model_dump(mode="json")).encode()).hexdigest()


def target_of(series: models.Series) -> tuple[int, Any]:
    """The length and frame its episodes have by default."""
    return int(series.format.get("target_seconds") or 45), series.format.get("aspect") or "9:16"


def differences(story: StoryIR, applied: Sequence[StoredEvent]) -> list[EventOp]:
    """What the branch lacks to hold what the script says, and no longer more."""
    wanted = list(story_ops(story))
    held = Counter(same_event(ev.subject_id, ev.story_pos, ev.event) for ev in applied)
    new: list[EventOp] = []
    for op in wanted:
        key = same_event(op.subject_id, op.pos, op.event)
        if held[key]:
            held[key] -= 1
        else:
            new.append(op)
    gone: list[EventOp] = []
    for ev in reversed(applied):
        key = same_event(ev.subject_id, ev.story_pos, ev.event)
        if held[key]:
            held[key] -= 1
            gone.append(
                EventOp(
                    story_pos=ev.story_pos,
                    event=Retcon(supersedes=ev.id, reason="le script ne le dit plus"),
                )
            )
    return [*reversed(gone), *new]


def same_event(subject: UUID | None, pos: int, event: Any) -> str:
    """The key of a fact: whom it is about, when, and what it says."""
    said = event.model_dump(mode="json")
    return canonical_json({"subject": str(subject), "pos": pos, "event": said})


class ScriptService:
    def __init__(self, deps: StudioDeps) -> None:
        self.deps = deps

    # ------------------------------------------------------------------ the showrunner
    def showrunner(self) -> Showrunner:
        return Showrunner(self.agents(), max_turns=self.deps.agent_max_turns)

    def agents(self) -> ProductionAgents:
        deps = self.deps
        if deps.llm_config is None or deps.prompts is None or deps.production is None:
            raise ConfigError("the production's configuration was not given to this process")
        return ProductionAgents(
            llm=deps.llm,
            budget=deps.guard,
            config=deps.llm_config,
            models=deps.agent_models,
            prompts=deps.prompts,
            production=deps.production,
        )

    async def task(
        self,
        session: AsyncSession,
        episode_id: UUID,
        *,
        message: str = "",
        history: Sequence[Mapping[str, str]] = (),
        named: Sequence[str] = (),
        write: bool = True,
    ) -> tuple[WritingTask, CanonReader, EpisodeRow]:
        row = await episode_row(session, episode_id)
        canon = await CanonReader.open(
            session,
            row.universe,
            branch=row.episode.branch,
            episode=row.episode.number,
            series_id=row.series.id,
        )
        current = story_of(row.episode)
        seconds, aspect = target_of(row.series)
        if current is not None:
            seconds, aspect = current.target_seconds, current.aspect
        else:
            seconds = BuildState.read(row.episode).target_seconds or seconds
        return (
            WritingTask(
                series=row.series.name,
                logline=row.universe.bible_md.strip().split("\n\n")[0],
                number=row.episode.number,
                target_seconds=seconds,
                aspect=aspect,
                intent=row.episode.intent,
                message=message,
                current=current,
                history=list(history),
                named=list(named),
                style=style_facts(row.universe.style),
                write=write,
            ),
            canon,
            row,
        )

    async def missing(self, session: AsyncSession, universe_id: UUID) -> list[str]:
        """What the canon lacks for anybody to play: a character, a place."""
        e = models.Entity
        kinds = set(
            await session.scalars(
                select(e.kind)
                .where(
                    e.universe_id == universe_id,
                    e.lifecycle.not_in((*models.NOT_IN_CANON, "archived")),
                )
                .distinct()
            )
        )
        return [
            *([] if kinds & {"character", "creature"} else ["character"]),
            *([] if "location" in kinds else ["location"]),
        ]

    async def estimate(
        self, session: AsyncSession, episode_id: UUID, **asked: Any
    ) -> AgentEstimate:
        task, canon, _ = await self.task(session, episode_id, **asked)
        return self.showrunner().estimate(task, canon)

    async def write(self, episode_id: UUID, **asked: Any) -> Written:
        """The showrunner at work. Nothing is recorded; no session is held while it thinks."""
        async with self.deps.db.session() as s:
            before = await episode_row(s, episode_id)
            await BranchService(s).catch_up(before.universe.id, before.episode.branch)
            task, canon, row = await self.task(s, episode_id, **asked)
        return await self.run(task, canon, row)

    async def run(self, task: WritingTask, canon: CanonReader, row: EpisodeRow) -> Written:
        """One conversation of the showrunner with the canon, whatever comes out of it."""

        async def lint(story: StoryIR) -> list[LintFinding]:
            return await self.lint(row, story)

        return await self.showrunner().write(task, canon, episode_id=row.episode.id, lint=lint)

    async def lint(
        self, row: EpisodeRow, story: StoryIR, *, judge: bool = True
    ) -> list[LintFinding]:
        """The rules of the canon on a script, and whether its changes hold in the ledger.
        Without `judge`, only the rules that need no reading by Claude: they cost nothing."""
        deps = self.deps
        if deps.lint is None or deps.llm_config is None:
            return []
        async with deps.db.session() as s:
            ops = differences(story, await self._applied(s, row))
            if ops:
                changes = ChangeSetService(s)
                proposed = await changes.propose(
                    row.universe.id,
                    row.episode.branch,
                    ops,
                    author_kind="agent",
                    author=SHOWRUNNER,
                    summary=story.title,
                    auto_apply=False,
                )
                report = changes.report_of(proposed)
                await s.rollback()  # a trial: nothing is proposed yet
                if not report.ok:
                    return [
                        LintFinding(rule_id="canon", severity="blocker", message=i.message)
                        for i in report.errors
                    ] or [
                        LintFinding(rule_id="canon", severity="blocker", message=report.to_text())
                    ]
        async with deps.db.session() as s:
            reader = (
                None
                if deps.llm is None or not judge
                else EpisodeLLM(deps.llm, deps.guard, deps.llm_config, row.episode.id)
            )
            linter = UniverseLinter(
                s, reader, model=deps.agent_models.for_agent("lint"), config=deps.lint
            )
            found = await linter.lint_story(row.universe.id, row.episode.branch, story)
        assumed = {
            str(raw.get("rule_id"))
            for placed in beats_of(story)
            for raw in placed.beat.proposed_events
            if raw.get("type") == "AnomalyRecorded"
        }
        return [f for f in found if f.rule_id not in assumed]

    # ------------------------------------------------------------------ the script under review
    async def record(
        self,
        session: AsyncSession,
        episode_id: UUID,
        story: StoryIR,
        *,
        author: str,
        findings: Sequence[LintFinding] = (),
        reply: str = "",
    ) -> models.ChangeSet | None:
        row = await episode_row(session, episode_id, lock=True)
        episode = row.episode
        expect(episode, *OPEN)  # type: ignore[arg-type]
        if story.episode_number != episode.number:
            raise InvalidInput(f"this script is not the one of episode {episode.number}")
        state = BuildState.read(episode)
        changes = ChangeSetService(session)
        await self.withdraw(session, state)
        ops = differences(story, await self._applied(session, row))
        proposed = None
        if ops:
            by_agent = author.startswith("agent:")
            proposed = await changes.propose(
                row.universe.id,
                episode.branch,
                ops,
                author_kind="agent" if by_agent else "human",
                author=author,
                summary=f"Épisode {episode.number}, {story.title}",
                auto_apply=False,
                hold=True,
            )
            if proposed.status == "invalid":
                raise ChangeSetInvalid(
                    changes.report_of(proposed).to_text(), change_set_id=str(proposed.id)
                )
        episode.story_ir = story.model_dump(mode="json")
        episode.title = story.title
        episode.status = "script_review"
        state.change_set_id = None if proposed is None else proposed.id
        state.findings = list(findings)
        state.reply = reply
        state.conflict = None
        state.message = ""
        state.done("script")
        state.write(episode)
        await session.flush()
        log.info(
            "script.recorded",
            episode_id=str(episode.id),
            by=author,
            beats=sum(len(s.beats) for s in story.scenes),
            changes=len(ops),
        )
        return proposed

    async def edit(
        self, session: AsyncSession, episode_id: UUID, story: StoryIR, *, author: str
    ) -> models.ChangeSet | None:
        """A person's own version of the script. The rules that cost nothing are read again; those
        Claude reads are, on the shots it becomes."""
        row = await episode_row(session, episode_id)
        await BranchService(session).catch_up(row.universe.id, row.episode.branch)
        canon = await CanonReader.open(
            session, row.universe, branch=row.episode.branch, episode=row.episode.number
        )
        known = {e.ref.entity_id for e in cast_of(canon).values()}
        for placed in beats_of(story):
            beat = placed.beat
            speakers = [line.speaker for line in beat.dialogue]
            for ref in [beat.location, *beat.cast, *speakers]:
                if ref.entity_id not in known:
                    raise InvalidInput(f"{ref.slug} n’est pas dans le canon", field="story")
        if self.deps.production is not None:
            check_length(story, self.deps.production.shots)
        return await self.record(
            session,
            episode_id,
            story,
            author=author,
            findings=await self.lint(row, story, judge=False),
        )

    async def approve(self, session: AsyncSession, row: EpisodeRow, *, reviewer: str) -> None:
        """What the script changes enters the branch of the episode."""
        state = BuildState.read(row.episode)
        if state.change_set_id is None:
            return
        changes = ChangeSetService(session)
        proposed = await changes.get(state.change_set_id)
        if proposed.status == "awaiting_approval":
            await changes.approve(proposed.id, reviewer=reviewer)
        elif proposed.status == "approved":
            await changes.apply(proposed.id)
        if proposed.status == "conflicted":
            raise ChangeSetConflict(
                "Le canon a changé depuis que ce script a été écrit : faites-le réécrire",
                change_set_id=str(proposed.id),
            )

    async def withdraw(self, session: AsyncSession, state: BuildState) -> None:
        """The changes of the script this one replaces are no longer proposed."""
        if state.change_set_id is None:
            return
        changes = ChangeSetService(session)
        before = await changes.get(state.change_set_id)
        if before.status in ("awaiting_approval", "approved"):
            await changes.reject(before.id, reviewer=SHOWRUNNER, reason=REPLACED)

    async def _applied(self, session: AsyncSession, row: EpisodeRow) -> list[StoredEvent]:
        """The events of the script the branch holds now."""
        own = await EventStore(session).read(
            row.universe.id, row.episode.branch, own_only=True, order="seq"
        )
        gone = {ev.event.supersedes for ev in own if isinstance(ev.event, Retcon)}
        return [
            ev
            for ev in own
            if ev.id not in gone
            and not isinstance(ev.event, Retcon)
            and str(ev.source.get("op_ref", "")).startswith("script:")
        ]


__all__ = [
    "OPEN",
    "SHOWRUNNER",
    "EpisodeRow",
    "ScriptService",
    "differences",
    "episode_row",
    "same_event",
    "story_hash",
    "story_of",
    "target_of",
]
