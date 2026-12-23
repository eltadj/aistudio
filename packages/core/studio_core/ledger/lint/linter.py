"""Canon lint over a universe's rules: structured and llm executors (docs/plan.md, section 8).

- `stage_invariant` whose statement is a count ("exactly six dryers") is checked in Python
  against every passage that numbers the counted thing; other statements go to the llm.
- `forbidden_action` goes to the llm when its subject is in scope (cast, op subject, named).
- `derived` turns the active visible conditions of in-scope entities, read from the
  projections at the subject's story time, into statements the llm checks.
- `proportion` belongs to the perception executor (section 15) and is skipped here.

The llm executor answers `{violated, evidence, confidence}`; a finding is kept at or above
`llm_min_confidence` (config/lint.yaml, overridable per universe). A rule it could not read is a
finding of its own, low, that says so: the check never loses what it checks (ST-33).
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.config import LintConfig
from studio_core.db import models
from studio_core.errors import BudgetExceeded, NotFound, ProviderError
from studio_core.ir.base import story_pos
from studio_core.ir.shot import ShotIR
from studio_core.ir.story import StoryIR
from studio_core.ledger.lint.base import LintFinding, LintSubject
from studio_core.ledger.lint.render import (
    op_segments,
    render_shot,
    render_story,
    shot_entity_ids,
    story_entity_ids,
)
from studio_core.ledger.lint.rules import (
    AnyRule,
    DerivedRule,
    ForbiddenActionRule,
    ProportionRule,
    StageInvariantRule,
    count_invariant,
    count_violations,
    parse_rules,
    split_ref,
)
from studio_core.ledger.projections import Projector
from studio_core.logging import get_logger
from studio_core.providers.llm import LLMCall, LLMClient, LLMOutputInvalid

log = get_logger(__name__)

NOT_CHECKED = "Claude n’a pas pu vérifier cette règle, relisez-la vous-même :"
JUDGE_SYSTEM = """\
You check an excerpt of an animated series (script lines, scene summaries or canon \
changes) against one canon rule of its universe.

- Judge only the rule you are given, nothing else.
- violated is true only when the excerpt itself shows or states something the rule \
forbids or contradicts. Not mentioning something is not a violation.
- The excerpt may legitimately change the state of the world when it says so explicitly \
(a bandage taken off on screen); that is not a contradiction.
- The excerpt may be in any language; the rule may be in another one.
- evidence: the shortest passage of the excerpt that shows the violation, copied \
verbatim; empty when not violated.
- confidence: how sure you are of your verdict, from 0 to 1."""


class LintVerdict(BaseModel):
    model_config = ConfigDict(extra="forbid")

    violated: bool
    evidence: str = ""
    confidence: float = Field(ge=0, le=1)


@dataclass(frozen=True)
class _Entity:
    id: UUID
    kind: str
    slug: str
    name: str

    def mentioned_in(self, text: str) -> bool:
        return any(
            re.search(rf"(?<!\w){re.escape(term)}(?!\w)", text, re.IGNORECASE)
            for term in {self.name, self.slug}
        )


@dataclass(frozen=True, slots=True)
class ShotFinding:
    """A rule a shot breaks; `shot_id` is None when the finding is about the whole."""

    shot_id: str | None
    finding: LintFinding


Segments = Sequence[tuple[int | None, str]]


class UniverseLinter:
    def __init__(
        self, session: AsyncSession, llm: LLMClient | None, *, model: str, config: LintConfig
    ) -> None:
        """`llm=None` runs the structured executor only (llm rules are skipped and logged)."""
        self.session = session
        self.llm = llm
        self.model = model
        self.config = config

    async def lint_story(self, universe_id: UUID, branch: str, story: StoryIR) -> list[LintFinding]:
        return await self.lint(
            LintSubject(
                universe_id=universe_id,
                branch=branch,
                text=render_story(story),
                entity_ids=story_entity_ids(story),
                at=story_pos(story.episode_number),
            )
        )

    async def lint_shots(
        self, universe_id: UUID, branch: str, shots: Sequence[ShotIR]
    ) -> list[ShotFinding]:
        """`lint_shots` (docs/plan.md 11): the rules of the canon on the shots, and whatever a
        shot shows that is not in the canon yet at its time."""
        if not shots:
            return []
        worlds = await Projector(self.session).worlds(
            universe_id, [s.time.pos for s in shots], branch=branch
        )
        found = [
            ShotFinding(
                shot_id=shot.shot_id,
                finding=LintFinding(
                    rule_id="not-in-canon-yet",
                    severity="blocker",
                    message=f"{ref.slug} is not in the canon at this point of the story",
                    evidence=ref.slug,
                ),
            )
            for shot in shots
            for ref in dict.fromkeys([shot.location, *(p.entity for p in shot.placements)])
            if not worlds[shot.time.pos].entity(ref.entity_id).exists
        ]
        findings = await self.lint(
            LintSubject(
                universe_id=universe_id,
                branch=branch,
                parts=[render_shot(s) for s in shots],
                entity_ids=frozenset().union(*(shot_entity_ids(s) for s in shots)),
                at=shots[-1].time.pos,
            )
        )
        return found + [
            ShotFinding(
                shot_id=shots[f.op_index].shot_id if f.op_index is not None else None, finding=f
            )
            for f in findings
        ]

    async def lint(self, subject: LintSubject) -> list[LintFinding]:
        universe = await self.session.get(models.Universe, subject.universe_id)
        if universe is None:
            raise NotFound(f"universe {subject.universe_id} does not exist")
        rules = [r for r in parse_rules(universe.config) if r.enabled]
        if not rules:
            return []
        config = self.config.with_overrides(universe.config.get("lint"))
        entities = await self._entities(subject.universe_id)

        def name(entity_id: UUID | None) -> str:
            if entity_id is None:
                return "nowhere"
            ent = entities.get(entity_id)
            return ent.name if ent else str(entity_id)

        segments: list[tuple[int | None, str]] = []
        if subject.text.strip():
            segments.append((None, subject.text.strip()))
        segments.extend(op_segments(subject.ops, name))
        segments.extend(enumerate(subject.parts))
        if not segments:
            return []
        full_text = "\n".join(text for _, text in segments)
        in_scope = set(subject.entity_ids) | {
            e.id for e in entities.values() if e.mentioned_in(full_text)
        }
        by_ref = {f"{e.kind}:{e.slug}": e for e in entities.values()}
        run = _Run(self, subject, config, segments, full_text, in_scope, by_ref, entities)

        findings: list[LintFinding] = []
        for rule in rules:
            findings.extend(await run.check(rule))
        log.info(
            "lint.done",
            universe_id=str(subject.universe_id),
            rules=len(rules),
            findings=len(findings),
        )
        return findings

    async def _entities(self, universe_id: UUID) -> dict[UUID, _Entity]:
        """Entities of the canon: drafts and candidates are not read (section 7, rev. 2)."""
        rows = await self.session.execute(
            select(models.Entity).where(
                models.Entity.universe_id == universe_id,
                models.Entity.lifecycle.not_in(models.NOT_IN_CANON),
            )
        )
        return {e.id: _Entity(e.id, e.kind, e.slug, e.name) for e in rows.scalars()}


@dataclass
class _Run:
    linter: UniverseLinter
    subject: LintSubject
    config: LintConfig
    segments: Segments
    full_text: str
    in_scope: set[UUID]
    by_ref: dict[str, _Entity]
    entities: dict[UUID, _Entity]

    def resolve(self, rule: AnyRule, ref: str) -> _Entity | None:
        entity = self.by_ref.get(ref)
        if entity is None:
            log.warning("lint.unknown_ref", rule_id=rule.id, ref=ref, kind=split_ref(ref)[0])
        return entity

    async def check(self, rule: AnyRule) -> list[LintFinding]:
        match rule:
            case StageInvariantRule():
                return await self.stage_invariant(rule)
            case ForbiddenActionRule():
                return await self.forbidden_action(rule)
            case DerivedRule():
                return await self.derived(rule)
            case ProportionRule():
                return []  # perception executor, on takes

    async def stage_invariant(self, rule: StageInvariantRule) -> list[LintFinding]:
        inv = count_invariant(rule)
        if inv is not None:
            findings: list[LintFinding] = []
            for op_index, text in self.segments:
                for passage in count_violations(inv, text):
                    findings.append(
                        LintFinding(
                            rule_id=rule.id,
                            severity=rule.severity,
                            message=f'"{passage}" contradicts "{rule.statement}"',
                            evidence=passage,
                            executor="structured",
                            op_index=op_index,
                        )
                    )
            return findings
        location = self.resolve(rule, rule.location)
        if location is None or location.id not in self.in_scope:
            return []
        question = (
            f'Rule {rule.id}: at {location.name}, this always holds: "{rule.statement}"\n'
            "Question: does the excerpt contradict it?"
        )
        return await self.judge(rule, question)

    async def forbidden_action(self, rule: ForbiddenActionRule) -> list[LintFinding]:
        who = self.resolve(rule, rule.subject)
        if who is None or who.id not in self.in_scope:
            return []
        actions = "; ".join(rule.actions)
        question = (
            f"Rule {rule.id}: {who.name} ({who.kind}) must never do any of these: {actions}.\n"
            f"Question: does the excerpt show or state {who.name} doing one of them, "
            "in any wording or language?"
        )
        return await self.judge(rule, question)

    async def derived(self, rule: DerivedRule) -> list[LintFinding]:
        if rule.subject is not None:
            target = self.resolve(rule, rule.subject)
            candidates = [target] if target is not None and target.id in self.in_scope else []
        else:
            candidates = sorted(
                (self.entities[i] for i in self.in_scope if i in self.entities),
                key=lambda e: e.slug,
            )
        projector = Projector(self.linter.session)
        statements: list[str] = []
        for entity in candidates:
            state = await projector.entity_state(
                self.subject.universe_id,
                entity.id,
                at=self.subject.at,
                branch=self.subject.branch,
            )
            for cond in state.visible_conditions:
                if rule.condition and cond.condition != rule.condition:
                    continue
                where = " ".join(
                    p for p in (cond.side if cond.side != "none" else "", cond.body_part) if p
                )
                statements.append(
                    f"{entity.name} has {cond.condition}" + (f" on the {where}" if where else "")
                )
        if not statements:
            return []
        facts = "\n".join(f"- {s}" for s in statements)
        question = (
            f"Rule {rule.id}: these facts are canon at this point of the story:\n{facts}\n"
            "Question: does the excerpt contradict any of them (for example the wrong side)?"
        )
        return await self.judge(rule, question)

    async def judge(self, rule: AnyRule, question: str) -> list[LintFinding]:
        llm = self.linter.llm
        if llm is None:
            log.warning("lint.llm_unavailable", rule_id=rule.id)
            return []
        for chunk in self.chunks():
            call = LLMCall(
                purpose=f"lint.{rule.kind}",
                model=self.linter.model,
                system=JUDGE_SYSTEM,
                prompt=f"{question}\n\nExcerpt:\n<<<\n{chunk}\n>>>",
                max_tokens=self.config.llm_max_tokens,
                effort=self.config.llm_effort,
                metadata={"rule_id": rule.id, "universe_id": str(self.subject.universe_id)},
            )
            verdict = await self.read(llm, call)
            if verdict is None:
                return [
                    LintFinding(
                        rule_id=rule.id,
                        severity="low",
                        message=f"{NOT_CHECKED} {rule.description or rule.id}",
                        executor="llm",
                    )
                ]
            if verdict.violated and verdict.confidence >= self.config.llm_min_confidence:
                return [
                    LintFinding(
                        rule_id=rule.id,
                        severity=rule.severity,
                        message=rule.description or f"rule {rule.id} is violated",
                        evidence=verdict.evidence,
                        confidence=verdict.confidence,
                        executor="llm",
                        op_index=self.locate(verdict.evidence),
                    )
                ]
        return []

    async def read(self, llm: LLMClient, call: LLMCall) -> LintVerdict | None:
        """The verdict of one call, asked again when it was cut, invalid or met an outage; None
        when there is none to have, the budget of the episode being reached included."""
        for attempt in range(1, self.config.llm_attempts + 1):
            try:
                return (await llm.structured(call, LintVerdict)).output
            except (ProviderError, BudgetExceeded) as exc:
                log.warning(
                    "lint.not_read", purpose=call.purpose, attempt=attempt, detail=exc.detail
                )
                again = isinstance(exc, LLMOutputInvalid) or (
                    isinstance(exc, ProviderError) and exc.is_retryable
                )
                if not again:
                    return None
        return None

    def chunks(self) -> list[str]:
        limit = self.config.max_excerpt_chars
        chunks: list[str] = []
        current = ""
        for _, text in self.segments:
            for line in text.splitlines() or [text]:
                while len(line) > limit:
                    chunks.append(line[:limit])
                    line = line[limit:]
                if current and len(current) + len(line) + 1 > limit:
                    chunks.append(current)
                    current = ""
                current = f"{current}\n{line}" if current else line
        if current:
            chunks.append(current)
        return chunks

    def locate(self, evidence: str) -> int | None:
        needle = evidence.strip().lower()
        if not needle:
            return None
        for op_index, text in self.segments:
            if needle in text.lower():
                return op_index
        return None
