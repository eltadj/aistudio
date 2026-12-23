"""Read tools of the agents (docs/plan.md 14): the canon as an agent may ask it.

The showrunner and the production planner read the canon only through these. Drafts and
candidates are not in the canon (`models.NOT_IN_CANON`): an agent never sees them here, and
an entity is found only on a branch where its `EntityCreated` is visible.

`get_entity_state` is the projection itself. `CanonReader` holds what an episode's agent may
read, loaded once at one story time of one branch, and answers each tool in words: it needs
no database afterwards, so a long conversation with the agent keeps no transaction open.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.db import models
from studio_core.errors import NotFound
from studio_core.ir import StoryTime
from studio_core.ir.base import EntityRef, story_pos
from studio_core.ir.story import StoryIR
from studio_core.ledger.events import EventOp
from studio_core.ledger.lint.render import render_op
from studio_core.ledger.lint.rules import (
    AnyRule,
    DerivedRule,
    ForbiddenActionRule,
    ProportionRule,
    StageInvariantRule,
    parse_rules,
    rule_refs,
)
from studio_core.ledger.projections import EntityState, Projector, WorldState
from studio_core.ledger.store import MAIN, EventStore
from studio_core.text_search import fold

ToolName = Literal[
    "get_entity_state",
    "who_knows",
    "open_threads",
    "props_at",
    "search_canon",
    "list_rules",
    "episode_summary",
]
PERSONS = ("character", "creature")
# Episodes whose script a person approved: the only ones worth telling the next one about.
_WRITTEN = (
    "blocking",
    "animatic_review",
    "generating",
    "paused_budget",
    "final_review",
    "publishing",
    "published",
)


async def get_entity_state(
    session: AsyncSession,
    universe_id: UUID,
    entity_slug: str,
    at: StoryTime | None = None,
    branch: str = MAIN,
) -> EntityState:
    """Projected state of a canon entity (core, surface, outfit, conditions, place, capsule
    version) at a story time, the branch head when `at` is None."""
    entity = await session.scalar(
        select(models.Entity).where(
            models.Entity.universe_id == universe_id,
            models.Entity.slug == entity_slug,
            models.Entity.lifecycle.not_in((*models.NOT_IN_CANON, "archived")),
        )
    )
    if entity is None or not await EventStore(session).entity_visible(
        universe_id, branch, entity.id
    ):
        raise NotFound(
            f"no entity '{entity_slug}' in the canon of branch '{branch}'", slug=entity_slug
        )
    return await Projector(session).entity_state(
        universe_id, entity.id, at=None if at is None else at.pos, branch=branch
    )


# ------------------------------------------------------------------ the canon in words
@dataclass(frozen=True, slots=True)
class EpisodeSummary:
    number: int
    title: str
    text: str
    published: bool


@dataclass(frozen=True)
class CanonReader:
    """The canon of a branch at the start of an episode."""

    number: int  # the episode being written
    world: WorldState
    entities: Mapping[str, models.Entity]  # by slug: what exists at that time
    rules: Sequence[AnyRule]
    summaries: Sequence[EpisodeSummary]  # before this one, the latest first
    passages: Sequence[str]  # the bible, the summaries, the events: what a search reads
    outfits: Mapping[str, Sequence[str]] = field(default_factory=dict)  # by character slug
    marks: Mapping[str, Sequence[str]] = field(default_factory=dict)  # by place slug

    @classmethod
    async def open(
        cls,
        session: AsyncSession,
        universe: models.Universe,
        *,
        branch: str,
        episode: int,
        series_id: UUID | None = None,
    ) -> CanonReader:
        at = story_pos(episode)
        world = await Projector(session).world(universe.id, at=at, branch=branch)
        e = models.Entity
        rows = {
            row.id: row
            for row in await session.scalars(
                select(e)
                .where(
                    e.universe_id == universe.id,
                    e.lifecycle.not_in((*models.NOT_IN_CANON, "archived")),
                )
                .order_by(e.created_at, e.slug)
            )
        }
        entities = {row.slug: row for row in rows.values() if world.entity(row.id).exists}
        summaries = await _summaries(session, series_id, episode)

        def name(entity_id: UUID | None) -> str:
            if entity_id is None:
                return "nowhere"
            row = rows.get(entity_id)
            return row.name if row is not None else "somebody"

        events = await EventStore(session).read(universe.id, branch, to_pos=at)
        passages = [
            *(p.strip() for p in re.split(r"\n\s*\n", universe.bible_md) if p.strip()),
            *(f"Episode {s.number}, {s.title}: {s.text}" for s in summaries),
            *(
                f"Episode {ev.story_pos >> 48}: "
                + render_op(
                    EventOp(subject_id=ev.subject_id, story_pos=ev.story_pos, event=ev.event), name
                )
                for ev in events
                if ev.type
                not in ("EntityCreated", "CapsuleVersionPublished", "EpisodePublished", "Retcon")
            ),
        ]
        return cls(
            number=episode,
            world=world,
            entities=entities,
            rules=[r for r in parse_rules(universe.config) if r.enabled],
            summaries=summaries,
            passages=passages,
            outfits=await _outfits(session, universe.id, entities, world),
            marks=await _marks(session, entities),
        )

    # ------------------------------------------------------------ entities
    def ref(self, slug: str) -> EntityRef:
        return EntityRef(entity_id=self.entities[slug].id, slug=slug)

    def slug_of(self, entity_id: UUID | None) -> str:
        found = next((s for s, row in self.entities.items() if row.id == entity_id), None)
        return found or "somewhere"

    def of_kind(self, *kinds: str) -> list[str]:
        return [slug for slug, row in self.entities.items() if row.kind in kinds]

    def named_in(self, text: str) -> list[str]:
        """The entities a text names, by name or slug, whatever the accents."""
        words = f" {re.sub(r'[^a-z0-9]+', ' ', fold(text))} "
        return [
            slug
            for slug, row in self.entities.items()
            if any(
                f" {plain} " in words
                for raw in (row.name, slug)
                if (plain := re.sub(r"[^a-z0-9]+", " ", fold(raw)).strip())
            )
        ]

    def one_line(self, slug: str) -> str:
        row = self.entities[slug]
        described = self.world.entity(row.id).description_short or row.description_short
        return f"{slug} ({row.kind}): {row.name}" + (f", {described}" if described else "")

    def entity(self, slug: str) -> str:
        """`get_entity_state`: who they are, what never changes, how they are now."""
        row = self.entities.get(slug)
        if row is None:
            return self._unknown(slug)
        state = self.world.entity(row.id)
        lines = [self.one_line(slug)]
        if state.core:
            lines.append(f"  never changes: {_pairs(state.core)}")
        if state.surface:
            lines.append(f"  otherwise: {_pairs(state.surface)}")
        now = []
        if state.outfit:
            now.append(f"wears {state.outfit}")
        for c in state.conditions:
            where = " ".join(p for p in (c.side if c.side != "none" else "", c.body_part) if p)
            now.append(c.condition + (f" on the {where}" if where else ""))
        if state.location_id is not None:
            mark = f" (mark {state.mark})" if state.mark else ""
            now.append(f"last seen at {self.slug_of(state.location_id)}{mark}")
        if state.holder_id is not None:
            now.append(f"held by or lying at {self.slug_of(state.holder_id)}")
        if state.form is not None:
            now.append(f"has become {state.form.slug}: {state.form.description}")
        if now:
            lines.append(f"  now: {'; '.join(now)}")
        if self.outfits.get(slug):
            lines.append(f"  outfits with images: {', '.join(self.outfits[slug])}")
        if self.marks.get(slug):
            lines.append(f"  marks: {', '.join(self.marks[slug])}")
        return "\n".join(lines)

    # ------------------------------------------------------------ what is known
    def facts(self) -> list[str]:
        """Every fact, with who believes it."""
        out = []
        for fact in self.world.facts.values():
            told = self.world.who_knows(fact.fact_id)
            believers = [self.slug_of(i) for i, belief in told.items() if belief]
            doubters = [self.slug_of(i) for i, belief in told.items() if not belief]
            out.append(
                f"{fact.fact_id}: {fact.statement}"
                + ("" if fact.truth else " (false)")
                + (f"; known by {', '.join(believers)}" if believers else "; nobody knows it yet")
                + (f"; {', '.join(doubters)} believes the contrary" if doubters else "")
            )
        return out

    def who_knows(self, fact_id: str) -> str:
        found = next((f for f in self.facts() if f.startswith(f"{fact_id}:")), None)
        if found is not None:
            return found
        known = ", ".join(self.world.facts) or "none"
        return f"no fact '{fact_id}'. Facts of the canon: {known}"

    def threads(self) -> list[str]:
        return [
            f"{t.thread_id} (since episode {t.opened_episode}): {t.setup}"
            for t in self.world.open_threads(before_episode=self.number)
        ]

    def relationships(self, slugs: Sequence[str]) -> list[str]:
        ids = [self.entities[s].id for s in slugs if s in self.entities]
        return [
            f"{self.slug_of(r.a)} → {self.slug_of(r.b)}: {r.kind} {r.value:+.1f}"
            for r in self.world.relationships_among(ids)
        ]

    def props_at(self, slug: str) -> str:
        row = self.entities.get(slug)
        if row is None or row.kind != "location":
            return self._unknown(slug, "location")
        found = [
            f"{s.slug}, held by or lying at {self.slug_of(s.holder_id)}"
            for s in self.world.props_at(row.id)
        ]
        return "\n".join(found) or f"no prop is known at {slug}"

    def rules_for(self, slugs: Sequence[str] | None = None) -> list[str]:
        """The rules on these entities, and those on nobody in particular; all when None."""
        wanted = None if slugs is None else set(slugs)
        out = []
        for rule in self.rules:
            about = {r.split(":", 1)[1] for r in rule_refs(rule)}
            if wanted is None or not about or about & wanted:
                out.append(f"{rule.id} ({rule.severity}): {rule_text(rule)}")
        return out

    def summary(self, number: int) -> str:
        found = next((s for s in self.summaries if s.number == number), None)
        if found is None:
            known = ", ".join(str(s.number) for s in reversed(self.summaries)) or "none"
            return f"no summary of episode {number}. Episodes written before: {known}"
        return summary_line(found)

    def search(self, query: str, k: int) -> list[str]:
        """`search_canon`: the passages that share the most telling words with the query."""
        asked = _words(query)
        if not asked:
            return []
        read = [(_words(p), p) for p in self.passages]
        held = {w: sum(1 for words, _ in read if w in words) for w in asked}
        scored = [
            (sum(math.log(1 + len(read) / held[w]) for w in asked & words), -n, passage)
            for n, (words, passage) in enumerate(read)
        ]
        return [p for score, _, p in sorted(scored, reverse=True)[:k] if score > 0]

    # ------------------------------------------------------------ the tools
    def ask(self, tool: ToolName, argument: str, *, k: int = 8) -> str:
        """What one tool answers, always in words: a wrong argument is an answer too."""
        said = argument.strip()
        match tool:
            case "get_entity_state":
                return self.entity(said)
            case "who_knows":
                return self.who_knows(said)
            case "open_threads":
                return "\n".join(self.threads()) or "no open thread"
            case "props_at":
                return self.props_at(said)
            case "search_canon":
                return "\n".join(f"- {p}" for p in self.search(said, k)) or "nothing found"
            case "list_rules":
                found = self.rules_for([said] if said else None)
                return "\n".join(found) or "no rule"
            case "episode_summary":
                digits = re.search(r"\d+", said)
                return self.summary(int(digits.group()) if digits else 0)

    def _unknown(self, slug: str, kind: str | None = None) -> str:
        known = self.of_kind(kind) if kind else list(self.entities)
        what = kind or "entity"
        return f"no {what} '{slug}' in the canon. Known: {', '.join(known) or 'none'}"


def summary_line(summary: EpisodeSummary) -> str:
    state = "" if summary.published else " (in production, not published yet)"
    return f"Episode {summary.number}{state}, {summary.title}: {summary.text}"


def rule_text(rule: AnyRule) -> str:
    """A lint rule as a sentence."""
    said = rule.description.strip()
    match rule:
        case ForbiddenActionRule():
            who = rule.subject.split(":", 1)[1]
            return said or f"{who} never does this: {', '.join(rule.actions)}"
        case StageInvariantRule():
            return f"at {rule.location.split(':', 1)[1]}: {rule.statement}"
        case ProportionRule():
            a, b = (r.split(":", 1)[1] for r in (rule.a, rule.b))
            return said or f"{a} is {rule.ratio:g} times as tall as {b}"
        case DerivedRule():
            whose = rule.subject.split(":", 1)[1] if rule.subject else "anybody"
            return (
                said or f"{rule.condition or 'a visible mark'} of {whose} stays as the canon says"
            )


def _pairs(values: Mapping[str, object]) -> str:
    return "; ".join(f"{k} {v}" for k, v in values.items() if v not in (None, "", [], {}))


# Words that say nothing of what is looked for (French and English).
_STOP = frozenset(
    re.findall(
        r"\w+",
        "the and for with from that this are was his her its into les des une aux est sont dans "
        "pour avec par sur qui que ses son leur leurs elle ils elles nous vous pas plus mais tout",
    )
)


def _words(text: str) -> set[str]:
    """The telling words of a text, cut to their first letters: "lave" answers "laver"."""
    return {w[:6] for w in re.findall(r"[a-z0-9]{3,}", fold(text)) if w not in _STOP}


async def _summaries(
    session: AsyncSession, series_id: UUID | None, before: int
) -> list[EpisodeSummary]:
    if series_id is None:
        return []
    ep = models.Episode
    rows = await session.scalars(
        select(ep)
        .where(
            ep.series_id == series_id,
            ep.number < before,
            ep.story_ir.is_not(None),
            ep.status.in_(_WRITTEN),
        )
        .order_by(ep.number.desc())
    )
    out = []
    for row in rows:
        story = StoryIR.model_validate(row.story_ir)
        beats = " ".join(b.summary.strip() for s in story.scenes for b in s.beats)
        out.append(
            EpisodeSummary(
                number=row.number,
                title=story.title,
                text=f"{story.logline} {beats}".strip(),
                published=row.status == "published",
            )
        )
    return out


async def _outfits(
    session: AsyncSession,
    universe_id: UUID,
    entities: Mapping[str, models.Entity],
    world: WorldState,
) -> dict[str, list[str]]:
    """The outfits each character has approved images in, the one they wear included."""
    ci = models.CapsuleItem
    slugs = {row.id: slug for slug, row in entities.items() if row.kind in PERSONS}
    out: dict[str, list[str]] = {}
    for entity_id, slug in slugs.items():
        if worn := world.entity(entity_id).outfit:
            out[slug] = [worn]
    if slugs:
        rows = await session.execute(
            select(ci.entity_id, ci.outfit_slug)
            .where(ci.entity_id.in_(slugs), ci.status == "approved", ci.outfit_slug.is_not(None))
            .distinct()
            .order_by(ci.outfit_slug)
        )
        for entity_id, outfit in rows:
            held = out.setdefault(slugs[entity_id], [])
            if outfit not in held:
                held.append(str(outfit))
    return out


async def _marks(
    session: AsyncSession, entities: Mapping[str, models.Entity]
) -> dict[str, list[str]]:
    """The marks of the stage of each place that has one (M9-01)."""
    places = {row.id: slug for slug, row in entities.items() if row.kind == "location"}
    s = models.Stage
    rows = await session.scalars(
        select(s).where(s.location_entity_id.in_(places)).order_by(s.version)
    )
    return {
        places[row.location_entity_id]: [m["name"] for m in row.marks] for row in rows if row.marks
    }


__all__ = [
    "PERSONS",
    "CanonReader",
    "EpisodeSummary",
    "ToolName",
    "get_entity_state",
    "rule_text",
    "summary_line",
]
