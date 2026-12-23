"""The showrunner (docs/plan.md 14; ticket M5-04): an intent becomes a script the canon allows.

It is a conversation with the canon, one structured answer per turn: Claude asks the read tools
of `CanonReader` what it needs, then hands in a script (`ScriptDraft`, lowered to a `StoryIR`
with the events it proposes), or says what in the intent contradicts the canon and offers two
ways out. A script that does not hold is sent back with its errors; one the rules of the canon
refuse goes back once with what they found. The agent only proposes: the script waits for a
person, and its events are a change set nobody has approved yet.

No database session is held while Claude thinks: the canon is read before, the lint opens its
own.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from studio_core.agents.context_pack import AgentTask, build_context_pack
from studio_core.agents.production import AgentEstimate, PreparedCall, ProductionAgents
from studio_core.agents.structured import CheckFailed
from studio_core.agents.tools import CanonReader, ToolName
from studio_core.compiler.lowering import CastEntry, beats_of
from studio_core.compiler.script import ScriptDraft, ScriptInvalid, lower_script
from studio_core.errors import AgentOutputInvalid
from studio_core.ir.story import StoryIR
from studio_core.ledger.lint.base import LintFinding
from studio_core.logging import get_logger
from studio_core.providers.llm import LLMImage

log = get_logger("agents.showrunner")
Lint = Callable[[StoryIR], Awaitable[list[LintFinding]]]
_SENT_BACK = ("blocker", "high")


# ------------------------------------------------------------------ what it answers
class _Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LookUp(_Answer):
    tool: ToolName
    argument: str  # a slug, a fact id, an episode number, or the words to search


class WayOut(_Answer):
    label: str
    intent: str  # the intent the creator would send instead


class CanonConflict(_Answer):
    explanation: str
    options: list[WayOut]


class ShowrunnerAnswer(_Answer):
    look_ups: list[LookUp]
    conflict: CanonConflict | None
    script: ScriptDraft | None
    reply: str


RedoStep = Literal["shots", "storyboard", "clips"]


class Redo(_Answer):
    """Something already made, to make again as the creator asks (M5-06)."""

    step: RedoStep
    shots: list[int]  # by their number; none for the whole shot list
    note: str


class PanelAnswer(ShowrunnerAnswer):
    """In the panel of the episode, where the creator talks about anything of it."""

    redo: Redo | None


# ------------------------------------------------------------------ what it is asked
@dataclass(frozen=True)
class WritingTask:
    series: str
    logline: str
    number: int
    target_seconds: int
    aspect: Literal["9:16", "16:9", "1:1"]
    intent: str
    message: str = ""  # what the creator asks now, about the script or anything else
    current: StoryIR | None = None  # the script as it is
    history: Sequence[Mapping[str, str]] = ()  # the conversation before
    named: Sequence[str] = ()  # slugs mentioned by the creator
    style: Mapping[str, Any] = field(default_factory=dict)
    write: bool = True  # a script is expected; False: only if the message asks for one
    # Of a conversation (`write` False): the shots as they are, those on screen, what can be
    # made again now.
    board: Sequence[Mapping[str, Any]] = ()  # number, beat, seconds, framing, description...
    on_screen: Sequence[int] = ()
    redo: Sequence[RedoStep] = ()
    images: tuple[LLMImage, ...] = ()  # of the shots on screen, in their order


@dataclass(frozen=True)
class Checked:
    look_ups: list[LookUp]
    conflict: CanonConflict | None
    story: StoryIR | None
    reply: str
    redo: Redo | None = None


@dataclass(frozen=True)
class Written:
    """What a writing session gave."""

    story: StoryIR | None
    findings: list[LintFinding]
    conflict: CanonConflict | None
    reply: str
    cost_usd: Decimal
    turns: int
    look_ups: list[LookUp]
    model: str
    attempts: int
    trace_id: str
    redo: Redo | None = None


def cast_of(canon: CanonReader) -> dict[str, CastEntry]:
    """The canon by slug, as the compiler takes it."""
    return {
        slug: CastEntry(
            ref=canon.ref(slug),
            kind=row.kind,
            name=row.name,
            description=canon.world.entity(row.id).description_short or row.description_short,
        )
        for slug, row in canon.entities.items()
    }


class Showrunner:
    def __init__(self, agents: ProductionAgents, *, max_turns: int) -> None:
        self.agents = agents
        self.max_turns = max_turns

    def prepare(
        self,
        task: WritingTask,
        canon: CanonReader,
        asked: Sequence[tuple[LookUp, str]] = (),
        feedback: Sequence[str] = (),
        *,
        last: bool = False,
    ) -> PreparedCall[ShowrunnerAnswer, Checked]:
        """One turn. `asked` holds the look-ups so far with their answers, `feedback` what the
        canon check said of the script handed in before."""
        config = self.agents.config.production
        rules = self.agents.production.shots
        pack = build_context_pack(
            AgentTask(
                series=task.series,
                logline=task.logline,
                target_seconds=task.target_seconds,
                aspect=task.aspect,
                query=f"{task.intent}\n{task.message}",
                entities=tuple(task.named),
            ),
            canon,
            config.context,
            self.agents.config.estimate.chars_per_token,
        )
        known = cast_of(canon)
        prompts = self.agents.prompts
        call = self.agents._call(
            "write_story" if task.write else "talk",
            system=prompts.render(
                "showrunner.md",
                series=task.series,
                number=task.number,
                target_seconds=task.target_seconds,
                aspect=task.aspect,
                style=dict(task.style),
                language=self.agents.config.assist.creator_language,
                context_pack=pack.text,
                max_beats=int((task.target_seconds + rules.tolerance_s) // rules.min_s),
                speech_chars=int(task.target_seconds * rules.speech_chars_per_s),
                redo=list(task.redo),
                talk=not task.write,
            ),
            prompt=prompts.render(
                "production/write_story.md",
                task=task,
                current=None if task.current is None else _as_draft(task.current),
                asked=[
                    {"tool": look.tool, "argument": look.argument, "answer": answer}
                    for look, answer in asked
                ],
                feedback=list(feedback),
                last=last,
            ),
            images=task.images,
        )
        numbers = {int(shot["number"]) for shot in task.board}

        def check(answer: ShowrunnerAnswer) -> Checked:
            errors: list[str] = []
            if answer.look_ups:
                if last:
                    errors.append("look_ups: no more look-ups: answer with what you know")
                else:
                    return Checked(answer.look_ups, None, None, "")
            if answer.conflict is not None and len(answer.conflict.options) != 2:
                errors.append("conflict.options: give exactly two ways out")
            if task.write and answer.script is None and answer.conflict is None:
                errors.append("script: hand in the script, or say what conflicts with the canon")
            if not answer.reply.strip():
                errors.append("reply: say something to the creator")
            redo = answer.redo if isinstance(answer, PanelAnswer) else None
            if redo is not None:
                if redo.step not in task.redo:
                    can = ", ".join(task.redo) or "nothing"
                    errors.append(f"redo.step: what can be made again now: {can}")
                if not redo.note.strip():
                    errors.append("redo.note: say what to change")
                if redo.step == "shots" and redo.shots:
                    errors.append("redo.shots: the shot list is made again whole: an empty list")
                if redo.step != "shots" and not (redo.shots and set(redo.shots) <= numbers):
                    errors.append(f"redo.shots: numbers from 1 to {len(numbers)}")
                if answer.script is not None:
                    errors.append("redo: a new script changes the shots: null with a script")
            story = None
            if answer.script is not None and answer.conflict is None:
                try:
                    story = lower_script(
                        answer.script,
                        number=task.number,
                        target_seconds=task.target_seconds,
                        aspect=task.aspect,
                        known=known,
                        config=rules,
                        outfits=canon.outfits,
                        facts=canon.world.facts,
                        threads=canon.world.threads,
                        current=task.current,
                    )
                except ScriptInvalid as exc:
                    errors += [f"script: {e}" for e in exc.errors]
            if errors:
                raise CheckFailed(errors)
            return Checked([], answer.conflict, story, answer.reply.strip(), redo)

        return PreparedCall(
            call=call,
            schema=ShowrunnerAnswer if task.write else PanelAnswer,
            check=check,
            what="a script or an answer",
        )

    def estimate(self, task: WritingTask, canon: CanonReader) -> AgentEstimate:
        """What one turn reserves; the most: every turn, with every attempt needed."""
        return self.agents.estimate(self.prepare(task, canon))

    async def write(
        self, task: WritingTask, canon: CanonReader, *, episode_id: UUID, lint: Lint | None = None
    ) -> Written:
        asked: list[tuple[LookUp, str]] = []
        feedback: list[str] = []
        spent, attempts, rounds = Decimal(0), 0, 0
        search = self.agents.config.production.context.search
        for turn in range(1, self.max_turns + 1):
            run = await self.agents.run(
                self.prepare(task, canon, asked, feedback, last=turn == self.max_turns),
                episode_id=episode_id,
            )
            spent, attempts = spent + run.cost_usd, attempts + run.attempts
            answer = run.output
            if answer.look_ups:
                asked += [(q, canon.ask(q.tool, q.argument, k=search)) for q in answer.look_ups]
                continue
            findings = [] if lint is None or answer.story is None else await lint(answer.story)
            sent_back = [f for f in findings if f.severity in _SENT_BACK]
            if (
                sent_back
                and rounds < self.agents.config.production.lint_rounds
                and turn < self.max_turns
            ):
                rounds += 1
                feedback = [
                    f"{f.rule_id} ({f.severity}): {f.message}"
                    + (f' — "{f.evidence}"' if f.evidence else "")
                    for f in sent_back
                ]
                continue
            log.info(
                "showrunner.answered",
                episode_id=str(episode_id),
                turns=turn,
                look_ups=len(asked),
                script=answer.story is not None,
                findings=len(findings),
                cost_usd=str(spent),
            )
            return Written(
                story=answer.story,
                findings=findings,
                conflict=answer.conflict,
                reply=answer.reply,
                cost_usd=spent,
                turns=turn,
                look_ups=[q for q, _ in asked],
                model=run.model,
                attempts=attempts,
                trace_id=run.trace_id,
                redo=answer.redo,
            )
        raise AgentOutputInvalid(  # pragma: no cover - the last turn answers or raises
            "Claude did not hand in a script", attempts=self.max_turns, errors=[]
        )


def _as_draft(story: StoryIR) -> dict[str, Any]:
    """The current script as the agent reads it back, ids included."""
    return {
        "title": story.title,
        "logline": story.logline,
        "beats": [
            {
                "id": p.beat.beat_id,
                "scene": p.scene_number,
                "location": p.scene.location.slug,
                "time_of_day": p.scene.time_of_day,
                "weather": p.scene.weather,
                "purpose": p.beat.purpose,
                "summary": p.beat.summary,
                "cast": [c.slug for c in p.beat.cast],
                "lines": [
                    {
                        "id": line.line_id,
                        "speaker": line.speaker.slug,
                        "delivery": line.delivery,
                        "text": line.text,
                    }
                    for line in p.beat.dialogue
                ],
                "changes": [_change_line(raw) for raw in p.beat.proposed_events],
            }
            for p in beats_of(story)
        ],
    }


def _change_line(raw: Mapping[str, Any]) -> str:
    facts = ", ".join(f"{k}={v}" for k, v in raw.items() if k != "type" and v not in (None, ""))
    return f"{raw.get('type')}: {facts}"


__all__ = [
    "CanonConflict",
    "LookUp",
    "PanelAnswer",
    "Redo",
    "RedoStep",
    "Showrunner",
    "ShowrunnerAnswer",
    "WayOut",
    "WritingTask",
    "Written",
    "cast_of",
]
