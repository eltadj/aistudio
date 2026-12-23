"""The agents of an episode (docs/plan.md 14). Each one is a structured answer checked by the
compiler before anybody sees it; they spend on the episode's budget, never write the canon.

    shots   the cinematographer: an approved StoryIR -> its shot list, lowered (M4-01)
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel

from studio_core.agents.prompts import PromptLibrary
from studio_core.agents.structured import AgentRun, CheckFailed, estimate_call, run_structured
from studio_core.compiler.lowering import (
    CastEntry,
    ShotListDraft,
    ShotListInvalid,
    beats_of,
    check_length,
    lower_story,
    speech_seconds,
)
from studio_core.config import LLMConfig, ProductionAction, ProductionConfig
from studio_core.errors import ProviderUnavailable
from studio_core.ir.shot import ShotIR
from studio_core.ir.story import StoryIR
from studio_core.providers.budget import BudgetGuard
from studio_core.providers.llm import LLMCall, LLMClient, LLMImage
from studio_core.settings import AgentModels


@dataclass(frozen=True)
class PreparedCall[T: BaseModel, U]:
    """A call ready to price or run."""

    call: LLMCall
    schema: type[T]
    check: Callable[[T], U]
    what: str


@dataclass(frozen=True)
class AgentEstimate:
    usd: Decimal  # what one attempt reserves
    max_usd: Decimal  # if every attempt were needed
    model: str


@dataclass(frozen=True)
class ShotBrief:
    """What the cinematographer works from."""

    series: str
    story: StoryIR
    cast: Mapping[str, CastEntry]  # by slug: every entity a shot may show, places included
    style: Mapping[str, Any] = field(default_factory=dict)  # `lab.style.style_facts`
    marks: Mapping[str, Sequence[str]] = field(default_factory=dict)  # by place: Stage marks
    note: str = ""  # what the creator asks to change in the list they saw
    current: Sequence[ShotIR] = ()  # that list


class ProductionAgents:
    def __init__(
        self,
        *,
        llm: LLMClient | None,
        budget: BudgetGuard,
        config: LLMConfig,
        models: AgentModels,
        prompts: PromptLibrary,
        production: ProductionConfig,
    ) -> None:
        self.llm = llm
        self.budget = budget
        self.config = config
        self.models = models
        self.prompts = prompts
        self.production = production

    # -------------------------------------------------------------- the shot list
    def shots(self, brief: ShotBrief) -> PreparedCall[ShotListDraft, list[ShotIR]]:
        """The shot list of a script. Refuses at once a script too talkative for its length."""
        story, rules = brief.story, self.production.shots
        check_length(story, rules)
        prompt = self.prompts.render(
            "production/shots.md",
            story=story,
            beats=[
                {
                    "id": placed.beat.beat_id,
                    "scene": placed.scene_number,
                    "time_of_day": placed.scene.time_of_day,
                    "weather": placed.scene.weather,
                    "purpose": placed.beat.purpose,
                    "summary": placed.beat.summary,
                    "place": placed.beat.location.slug,
                    "marks": list(brief.marks.get(placed.beat.location.slug, ())),
                    "cast": [ref.slug for ref in placed.beat.cast],
                    "lines": [
                        {
                            "id": line.line_id,
                            "speaker": line.speaker.slug,
                            "delivery": line.delivery,
                            "text": line.text,
                            "seconds": round(speech_seconds([line], rules), 1),
                        }
                        for line in placed.beat.dialogue
                    ],
                }
                for placed in beats_of(story)
            ],
            people=[e for e in brief.cast.values() if e.kind in ("character", "creature")],
            things=[
                e
                for e in brief.cast.values()
                if e.kind not in ("character", "creature", "location")
            ],
            places=[e for e in brief.cast.values() if e.kind == "location"],
            rules=rules,
            note=" ".join(brief.note.split()),
            current=[
                {
                    "framing": shot.camera.framing,
                    "seconds": shot.duration_s,
                    "description": shot.description,
                }
                for shot in brief.current
            ],
        )

        def check(answer: ShotListDraft) -> list[ShotIR]:
            try:
                return lower_story(story, answer, brief.cast, rules)
            except ShotListInvalid as exc:
                raise CheckFailed(exc.errors) from exc

        return PreparedCall(
            call=self._call(
                "lower_story",
                system=self.prompts.render(
                    "cinematographer.md", series=brief.series, style=dict(brief.style)
                ),
                prompt=prompt,
            ),
            schema=ShotListDraft,
            check=check,
            what="a shot list of the script",
        )

    # -------------------------------------------------------------- running
    def estimate(self, prepared: PreparedCall[Any, Any]) -> AgentEstimate:
        usd = estimate_call(prepared.call, self.config)
        return AgentEstimate(
            usd=usd,
            max_usd=usd * self.config.production.max_attempts,
            model=prepared.call.model,
        )

    async def run[T: BaseModel, U](
        self, prepared: PreparedCall[T, U], *, episode_id: UUID
    ) -> AgentRun[U]:
        if self.llm is None:
            raise ProviderUnavailable(
                "Claude is not configured here (ANTHROPIC_API_KEY is not set)", retryable=False
            )
        call = prepared.call.model_copy(
            update={"metadata": {**prepared.call.metadata, "episode_id": str(episode_id)}}
        )
        return await run_structured(
            self.llm,
            self.budget,
            self.config,
            call,
            prepared.schema,
            check=prepared.check,
            what=prepared.what,
            max_attempts=self.config.production.max_attempts,
            scope="episode",
            episode_id=episode_id,
        )

    def _call(
        self,
        action: ProductionAction,
        *,
        system: str,
        prompt: str,
        images: tuple[LLMImage, ...] = (),
    ) -> LLMCall:
        settings = self.config.production.actions[action]
        return LLMCall(
            purpose=f"production.{action}",
            model=self.models.for_agent(settings.agent),
            system=system,
            prompt=prompt,
            images=images,
            max_tokens=settings.max_tokens,
            effort=settings.effort,
            timeout_s=self.config.production.timeout_s,
            metadata={"trace_id": str(uuid.uuid4()), "trace_name": f"production.{action}"},
        )
