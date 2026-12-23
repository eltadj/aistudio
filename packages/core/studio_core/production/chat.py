"""The showrunner in Claude's panel, beside the episode on screen (docs/plan.md 14; M5-06).

A turn is a conversation of the showrunner with the canon, on the budget of the episode: a
reply and, when asked, one card.

    script    a script, with what it changes in the canon: taken as the script under review
              (`used`), or approved at once, which passes the gate of the script
    conflict  what was asked contradicts the canon: why, and two other things to ask
    redo      images, clips or the shot list to make again, with what to change

A card changes nothing by itself. A person decides (`decide`), through the same steps and gates
as the buttons of the episode; a script written from another version than the one there now is
refused, so nothing a person wrote in between is lost.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.agents.production import AgentEstimate
from studio_core.agents.showrunner import RedoStep, WritingTask, Written
from studio_core.agents.tools import CanonReader
from studio_core.compiler.script import story_ops
from studio_core.config import LLMConfig
from studio_core.db import models
from studio_core.errors import ConfigError, InvalidInput, InvalidStateTransition, NotFound
from studio_core.ir.prompt import MentionSegment, PromptDoc
from studio_core.ir.story import StoryIR
from studio_core.lab.chat import (
    AssistantContent,
    Card,
    CardDecision,
    CardShot,
    CardWayOut,
    ChatScope,
    ConflictCard,
    RedoCard,
    ScriptCard,
    SelectedRef,
    Selection,
    Turn,
    clip,
    conversation,
    message_text,
    new_message,
)
from studio_core.lab.explorations import Mode
from studio_core.ledger.branches import BranchService
from studio_core.ledger.events import EventOp
from studio_core.logging import get_logger
from studio_core.mentions import resolve_prompt
from studio_core.production.episodes import EpisodeService
from studio_core.production.script import SHOWRUNNER, EpisodeRow, episode_row, same_event, story_of
from studio_core.production.shotlist import is_drawn
from studio_core.production.state import CLOSED, BuildState
from studio_core.production.steps import STAGES, StepService
from studio_core.providers.budget import Estimate

if TYPE_CHECKING:
    from studio_core.deps import StudioDeps

log = get_logger("production.chat")
Said = Literal["approve", "use", "refuse"]
Check = Callable[[Estimate], None]  # refuses a price without its confirmation, or past a cap
_CLIPS = {
    "pending": "not made yet",
    "generating": "being made",
    "needs_review": "waiting for the creator's choice",
    "approved": "chosen",
}


@dataclass(frozen=True)
class EpisodeTurn(Turn):
    episode_id: UUID
    task: WritingTask
    canon: CanonReader
    row: EpisodeRow
    shots: tuple[CardShot, ...]


@dataclass(frozen=True)
class ScriptChange:
    """A fact of the canon a script brings, no longer brings, or still brings."""

    sign: Literal["added", "removed", "kept"]
    op: EventOp


def _fact(op: EventOp) -> str:
    return same_event(op.subject_id, 0, op.event)  # a scene that moves changes no fact


def script_changes(card: ScriptCard) -> list[ScriptChange]:
    """What the script changes in the canon, against the one it was written from."""
    before = [] if card.before is None else list(story_ops(card.before))
    after = list(story_ops(card.story))
    held, still = {_fact(op) for op in before}, {_fact(op) for op in after}
    return [
        *(ScriptChange("kept" if _fact(op) in held else "added", op) for op in after),
        *(ScriptChange("removed", op) for op in before if _fact(op) not in still),
    ]


class EpisodeChat:
    def __init__(self, deps: StudioDeps) -> None:
        if deps.llm_config is None or deps.ui is None:
            raise ConfigError("Claude's configuration was not given to this process")
        self.deps = deps
        self.config: LLMConfig = deps.llm_config
        self.confirm_above_usd = deps.ui.confirm_above_usd

    # ------------------------------------------------------------------ a turn
    async def prepare(
        self,
        session: AsyncSession,
        scope: ChatScope,
        message: PromptDoc,
        selection: Sequence[SelectedRef],
        *,
        mode: Mode,
        allow_empty: bool = False,
    ) -> EpisodeTurn:
        """Everything a turn needs; nothing is written or spent."""
        if scope.episode_id is None:
            raise InvalidInput("Ouvrez un épisode pour en parler avec Claude", field="episode_id")
        row = await episode_row(session, scope.episode_id)
        if row.universe.id != scope.universe_id:
            raise NotFound(f"episode {scope.episode_id} is not in this universe")
        resolved = (await resolve_prompt(session, row.universe.id, message)).prompt
        text = resolved.plain_text().strip()
        if not text and not allow_empty:
            raise InvalidInput("the message is empty", field="message")
        if len(text) > self.config.chat.max_message_chars:
            raise InvalidInput(
                f"{len(text)} characters: at most {self.config.chat.max_message_chars}",
                field="message",
            )
        production = self.config.production
        said = await conversation(session, scope, limit=production.history_messages)
        task, canon, row = await self.deps.scripts().task(
            session,
            scope.episode_id,
            message=text,
            history=[
                {
                    "role": "creator" if m.role == "user" else "you",
                    "text": clip(message_text(m), self.config.chat.history_chars),
                }
                for m in said
            ],
            named=await self._named(session, resolved, selection),
            write=False,
        )
        board, shots, on_screen, images = await self._board(session, row, selection)
        return EpisodeTurn(
            scope=scope,
            mode=mode,
            message=resolved,
            selection=Selection(items=list({(s.kind, s.id): s for s in selection}.values())),
            episode_id=scope.episode_id,
            task=replace(
                task,
                board=board,
                on_screen=on_screen,
                redo=_redoable(row.episode) if board else (),
                images=tuple(await self.deps.assist(session).images(images)),
            ),
            canon=canon,
            row=row,
            shots=tuple(shots),
        )

    async def _named(
        self, session: AsyncSession, message: PromptDoc, selection: Sequence[SelectedRef]
    ) -> list[str]:
        """The slugs of who the person names or has picked: what the canon says of them comes
        first."""
        e = models.Entity
        picked = [s.id for s in selection if s.kind == "entity"]
        slugs = await session.scalars(select(e.slug).where(e.id.in_(picked)))
        written = [s.entity.slug for s in message.segments if isinstance(s, MentionSegment)]
        return list(dict.fromkeys([*written, *slugs]))

    async def _board(
        self, session: AsyncSession, row: EpisodeRow, selection: Sequence[SelectedRef]
    ) -> tuple[list[dict[str, Any]], list[CardShot], list[int], list[UUID]]:
        """The shots as they are, those on screen and their images."""
        episode = row.episode
        if not is_drawn(episode, BuildState.read(episode)):
            return [], [], [], []
        board = await self.deps.storyboards(session).plan(episode.id)
        units = await self.deps.compiler(session).units(episode.id)
        clips = {
            shot_id: f"{u.key.rpartition('.u')[2]} {_CLIPS.get(u.status, u.status)}"
            for u in units
            for shot_id in u.shot_ids
        }
        filming = episode.status in STAGES["clips"]
        lines, shots = [], []
        for card in board.cards:
            still, shot = card.still.row, card.shot
            shots.append(CardShot(id=still.id, number=still.ordinal))
            lines.append(
                {
                    "number": still.ordinal,
                    "beat": f"scene {shot.time.scene} beat {shot.time.beat}",
                    "framing": shot.camera.framing,
                    "seconds": shot.duration_s,
                    "description": shot.description,
                    "image": "not made yet"
                    if card.made is None
                    else "made"
                    if card.fresh
                    else "made before the shot changed",
                    "clip": clips.get(still.id, "") if filming else "",
                }
            )
        picked = {s.id for s in selection if s.kind == "shot"}
        there = [c for c in board.cards if c.still.row.id in picked]
        images = [c.made.asset.id for c in there if c.made is not None]
        return (
            lines,
            shots,
            [c.still.row.ordinal for c in there],
            images[: self.config.assist.max_images],
        )

    async def price(self, turn: EpisodeTurn) -> tuple[Estimate, AgentEstimate]:
        """What one answer reserves on the episode's budget, and at most."""
        cost = self.deps.scripts().showrunner().estimate(turn.task, turn.canon)
        estimate = await self.deps.guard.estimate_usd(
            cost.usd,
            confirm_above_usd=self.confirm_above_usd,
            scope="episode",
            episode_id=turn.episode_id,
        )
        return estimate, cost

    async def answer(self, turn: EpisodeTurn) -> UUID:
        """Claude's reply with its card, stored. No session is held while it thinks."""
        written = await self.deps.scripts().run(turn.task, turn.canon, turn.row)
        cards = self._cards(turn, written)
        content = AssistantContent(
            text=written.reply,
            cards=cards,
            model=written.model,
            attempts=written.attempts,
            cost_usd=float(written.cost_usd),
            trace_id=written.trace_id,
        )
        async with self.deps.db.session() as s:
            message = new_message(turn.scope, "assistant", content, None)
            s.add(message)
            await s.flush()
            made: UUID = message.id
        log.info(
            "chat.answered",
            episode_id=str(turn.episode_id),
            cards=[c.kind for c in cards],
            cost_usd=str(written.cost_usd),
        )
        return made

    def _cards(self, turn: EpisodeTurn, written: Written) -> list[Card]:
        cards: list[Card] = []
        if written.conflict is not None:
            cards.append(
                ConflictCard(
                    explanation=written.conflict.explanation,
                    options=[
                        CardWayOut(label=o.label, intent=o.intent) for o in written.conflict.options
                    ],
                )
            )
        if written.story is not None:
            cards.append(
                ScriptCard(story=written.story, before=turn.task.current, findings=written.findings)
            )
        if written.redo is not None:
            asked = set(written.redo.shots)
            cards.append(
                RedoCard(
                    step=written.redo.step,
                    shots=[s for s in turn.shots if s.number in asked],
                    note=written.redo.note.strip(),
                )
            )
        return cards

    # ------------------------------------------------------------------ a card
    async def approval(
        self, session: AsyncSession, episode_id: UUID, card: ScriptCard
    ) -> tuple[bool, Estimate | None]:
        """Whether the script can still be taken, and what approving it launches: its shot
        list, unless the shots there are already its own."""
        row = await episode_row(session, episode_id)
        if card.decision is not None or not _takes(row, card):
            return False, None
        state = BuildState.read(row.episode)
        usd = Decimal(0)
        if state.drawn != card.story.model_dump(mode="json"):
            cost = await self.deps.shot_lists().estimate(session, episode_id, story=card.story)
            usd = cost.usd
        return True, await self.deps.guard.estimate_usd(
            usd,
            confirm_above_usd=self.confirm_above_usd,
            scope="episode",
            episode_id=episode_id,
        )

    async def decide(
        self,
        session: AsyncSession,
        message_id: UUID,
        index: int,
        said: Said,
        *,
        by: str,
        check: Check,
    ) -> models.ChatMessage:
        """The person's word on a card. The caller commits, then wakes the episode."""
        message = await session.scalar(
            select(models.ChatMessage).where(models.ChatMessage.id == message_id).with_for_update()
        )
        if message is None or message.role != "assistant" or message.episode_id is None:
            raise NotFound(f"no answer of Claude {message_id} about an episode")
        content = AssistantContent.model_validate(message.content)
        if not 0 <= index < len(content.cards):
            raise NotFound(f"answer {message_id} has no card {index}")
        card = content.cards[index]
        if not isinstance(card, ScriptCard | RedoCard):
            raise InvalidInput(f"card {index} is a {card.kind} card: nothing to decide")
        if card.decision is not None:
            raise InvalidStateTransition("Vous avez déjà répondu à cette proposition")
        decision: CardDecision = "refused"
        if said != "refuse":
            decision = "used" if said == "use" else "approved"
            if isinstance(card, ScriptCard):
                await self._take(
                    session, message.episode_id, card, content.text, decision, by=by, check=check
                )
            elif said == "use":
                raise InvalidInput("only a script is taken without its launch", field="decision")
            else:
                await self._redo(session, message.episode_id, card, by=by, check=check)
        cards = list(content.cards)
        cards[index] = card.model_copy(
            update={"decision": decision, "decided_at": datetime.now(UTC), "decided_by": by}
        )
        message.content = content.model_copy(update={"cards": cards}).model_dump(mode="json")
        await session.flush()
        log.info("chat.card_decided", message_id=str(message_id), card=card.kind, said=decision)
        return message

    async def _take(
        self,
        session: AsyncSession,
        episode_id: UUID,
        card: ScriptCard,
        reply: str,
        decision: CardDecision,
        *,
        by: str,
        check: Check,
    ) -> None:
        row = await episode_row(session, episode_id, lock=True)
        if not _takes(row, card):
            raise InvalidStateTransition(
                "Le script a changé depuis cette proposition : redemandez-la à Claude"
            )
        _, price = await self.approval(session, episode_id, card)
        if decision == "approved" and price is not None:
            check(price)
        await BranchService(session).catch_up(row.universe.id, row.episode.branch)
        await self.deps.scripts().record(
            session,
            episode_id,
            card.story,
            author=SHOWRUNNER,
            findings=card.findings,
            reply=reply,
        )
        if decision == "approved":
            await EpisodeService(session, self.deps).approve(episode_id, "script", reviewer=by)

    async def _redo(
        self, session: AsyncSession, episode_id: UUID, card: RedoCard, *, by: str, check: Check
    ) -> None:
        steps = StepService(session, self.deps)
        plan = await steps.plan(
            episode_id, card.step, note=card.note, shots=[s.id for s in card.shots]
        )
        check(
            await self.deps.guard.estimate_usd(
                plan.usd,
                confirm_above_usd=self.confirm_above_usd,
                scope="episode",
                episode_id=episode_id,
            )
        )
        await steps.start(episode_id, plan, by=by)


def _takes(row: EpisodeRow, card: ScriptCard) -> bool:
    """The episode still holds the script this one was written from."""
    now: StoryIR | None = story_of(row.episode)
    return row.episode.status not in CLOSED and now == card.before


def _redoable(episode: models.Episode) -> tuple[RedoStep, ...]:
    steps: list[RedoStep] = ["shots"] if episode.status in STAGES["storyboard"] else []
    if episode.status in STAGES["storyboard"]:
        steps.append("storyboard")
    if episode.status in STAGES["clips"]:
        steps.append("clips")
    return tuple(steps)


__all__ = ["EpisodeChat", "EpisodeTurn", "Said", "ScriptChange", "script_changes"]
