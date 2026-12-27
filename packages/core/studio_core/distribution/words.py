"""The words of the posts, proposed by Claude (D-07): one call for every network at once, priced
before it is made and paid apart from the episode's budget. They fill cards that wait for a
confirmation; a person still reads them before anything leaves."""

from __future__ import annotations

import uuid
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.agents.structured import AgentRun, CheckFailed, estimate_call, run_structured
from studio_core.db import models
from studio_core.distribution.base import NETWORKS, Network
from studio_core.distribution.publications import Changes, Publications
from studio_core.distribution.rules import words_refused
from studio_core.errors import ConfigError, InvalidStateTransition, ProviderUnavailable
from studio_core.ir.story import StoryIR
from studio_core.production.script import episode_row, story_of
from studio_core.providers.budget import Estimate, Number
from studio_core.providers.llm import LLMCall

if TYPE_CHECKING:
    from studio_core.deps import StudioDeps

PURPOSE = "distribution.texts"
REWRITABLE = ("draft", "failed")  # a scheduled post is agreed: only a person changes it


class NetworkWords(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    network: Network
    title: str
    text: str
    tags: list[str] = Field(description="Without #; empty when the network takes none")


class WordsAnswer(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    posts: list[NetworkWords]


@dataclass(frozen=True)
class PreparedWords:
    """A call ready to price or make, and the cards it writes, as they were when it was asked."""

    episode_id: UUID
    call: LLMCall
    networks: Sequence[Network]
    cards: Mapping[UUID, str]  # their fingerprints


class Words:
    def __init__(self, deps: StudioDeps) -> None:
        if deps.llm_config is None or deps.agent_models is None or deps.prompts is None:
            raise ConfigError("Claude's configuration was not given to this process")
        self.deps = deps
        self.config, self.models, self.prompts = deps.llm_config, deps.agent_models, deps.prompts
        self.publications = Publications(deps)

    async def prepare(
        self, s: AsyncSession, episode_id: UUID, only: Collection[UUID] | None = None
    ) -> PreparedWords:
        cards = [
            c
            for c in await self.publications.of_episode(s, episode_id)
            if c.row.state in REWRITABLE and (only is None or c.row.id in only)
        ]
        if not cards:
            raise InvalidStateTransition("Aucune carte n’attend ses textes")
        found = await episode_row(s, episode_id)
        story = story_of(found.episode)
        settings = self.config.distribution
        wanted = [n for n in NETWORKS if any(c.post.network == n for c in cards)]
        rules = self.publications.config.networks
        beats = [b.summary for scene in story.scenes for b in scene.beats] if story else []
        prompt = self.prompts.render(
            "distribution/texts.md",
            series=found.series.name,
            number=found.episode.number,
            title=found.episode.title,
            logline=story.logline if story else "",
            cast=await self._cast(s, story),
            seconds=round(cards[0].post.file.seconds),
            beats=_within(beats, settings.story_chars),
            networks=[
                {
                    "id": n,
                    "label": rules[n].label,
                    "title": rules[n].title,
                    "text": min(rules[n].text, settings.text_chars),
                    "tags": rules[n].tags,
                    "forbidden": " ".join(rules[n].forbidden),
                }
                for n in wanted
            ],
        )
        call = LLMCall(
            purpose=PURPOSE,
            model=self.models.for_agent(settings.agent),
            system=self.prompts.render(
                "distribution/writer.md", language_name=self.config.assist.creator_language
            ),
            prompt=prompt,
            max_tokens=settings.max_tokens,
            effort=settings.effort,
            metadata={
                "trace_id": str(uuid.uuid4()),
                "trace_name": PURPOSE,
                "episode_id": str(episode_id),
            },
        )
        return PreparedWords(episode_id, call, wanted, {c.row.id: c.fingerprint for c in cards})

    async def _cast(self, s: AsyncSession, story: StoryIR | None) -> list[str]:
        if story is None:
            return []
        ids = {ref.entity_id for scene in story.scenes for b in scene.beats for ref in b.cast}
        rows = [await s.get(models.Entity, i) for i in sorted(ids)]
        return sorted(r.name for r in rows if r is not None)

    async def estimate(self, prepared: PreparedWords, *, confirm_above_usd: Number) -> Estimate:
        return await self.deps.guard.estimate_usd(
            estimate_call(prepared.call, self.config, WordsAnswer),
            confirm_above_usd=confirm_above_usd,
            episode_id=prepared.episode_id,
            scope="distribution",
        )

    async def write(self, prepared: PreparedWords, *, actor: str) -> int:
        """Ask Claude, then fill the cards nobody touched meanwhile. How many were written."""
        run = await self._ask(prepared)
        said = {p.network: p for p in run.output.posts}
        written = 0
        async with self.deps.db.session() as s:
            for card in await self.publications.of_episode(s, prepared.episode_id):
                row = card.row
                if prepared.cards.get(row.id) != card.fingerprint or row.state not in REWRITABLE:
                    continue
                words = said[card.post.network]
                await self.publications.edit(
                    s,
                    row.id,
                    Changes(title=words.title, body=words.text, tags=words.tags),
                    actor=f"claude:{actor}",
                )
                written += 1
        return written

    async def _ask(self, prepared: PreparedWords) -> AgentRun[WordsAnswer]:
        if self.deps.llm is None:
            raise ProviderUnavailable(
                "Claude is not configured here (ANTHROPIC_API_KEY is not set)", retryable=False
            )
        return await run_structured(
            self.deps.llm,
            self.deps.guard,
            self.config,
            prepared.call,
            WordsAnswer,
            check=lambda answer: self._checked(answer, prepared.networks),
            what="the words of the posts",
            max_attempts=self.config.assist.max_attempts,
            scope="distribution",
            episode_id=prepared.episode_id,
        )

    def _checked(self, answer: WordsAnswer, wanted: Sequence[Network]) -> WordsAnswer:
        errors = []
        if sorted(p.network for p in answer.posts) != sorted(wanted):
            errors.append(f"posts: exactly one for each of {', '.join(wanted)}")
        for post in answer.posts:
            rules = self.publications.config.networks[post.network]
            if not post.text.strip():
                errors.append(f"{post.network}.text: must not be empty")
            errors += [
                f"{post.network}.{r.field}: {r.message}"
                for r in words_refused(rules, post.title, post.text, post.tags)
            ]
        if errors:
            raise CheckFailed(errors)
        return answer


def _within(beats: Sequence[str], chars: int) -> list[str]:
    """The story from its start, as much of it as `chars` holds."""
    kept: list[str] = []
    for beat in beats:
        chars -= len(beat)
        if chars < 0:
            break
        kept.append(beat)
    return kept


__all__ = ["PURPOSE", "PreparedWords", "Words", "WordsAnswer"]
