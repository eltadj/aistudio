"""Change set lifecycle (docs/plan.md, section 8).

    proposed ──validate──▶ invalid
                     ├───▶ awaiting_approval ──approve──▶ approved
                     └───▶ approved ──apply──▶ applied | conflicted
    proposed | awaiting_approval | approved ──reject──▶ rejected

Validation runs in order: schema, referenced entities and events, canon lint, conflicts
with what the branch received since `base_seq`. A change set waits for a human when an op
touches an identity core, when it writes to `main`, when it brings an entity into the canon
or publishes a capsule version, or when it assumes a blocker lint rule (an `AnomalyRecorded`
op naming the rule). A change set proposed by a human is that human's decision and needs no
second approval.

An `EntityCreated` may promote a draft of the same kind (revision 2): the draft becomes a
`candidate` while the change set is pending, a `draft` again if it is rejected or
conflicted, and `approved` (episode branch) or `canonical` (main) once applied.

`apply()` is the only path that writes canon events. It locks the branch, then compares the
subjects of the ops with the events appended since `base_seq`: any overlap makes the change
set `conflicted` and nothing is written.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.db import models
from studio_core.errors import InvalidInput, InvalidStateTransition, NotFound
from studio_core.ledger.events import (
    AnomalyRecorded,
    CapsuleVersionPublished,
    EntityCreated,
    EpisodePublished,
    EventOp,
    Retcon,
    StoredEvent,
    conflict_keys,
    referenced_entities,
    touches_core,
)
from studio_core.ledger.lint.base import CanonLinter, LintFinding, LintSubject, NoLint
from studio_core.ledger.store import MAIN, EventStore
from studio_core.logging import get_logger
from studio_core.realtime import StreamEvent, publish

log = get_logger(__name__)

ChangeSetStatus = Literal[
    "proposed", "invalid", "awaiting_approval", "approved", "applied", "rejected", "conflicted"
]
AuthorKind = Literal["agent", "human", "perception"]

TRANSITIONS: dict[str, frozenset[str]] = {
    "proposed": frozenset({"invalid", "awaiting_approval", "approved", "rejected"}),
    "awaiting_approval": frozenset({"approved", "rejected"}),
    "approved": frozenset({"applied", "conflicted", "rejected"}),
    "invalid": frozenset(),
    "applied": frozenset(),
    "rejected": frozenset(),
    "conflicted": frozenset(),
}


class Issue(BaseModel):
    model_config = ConfigDict(frozen=True)

    op_index: int | None = None
    code: str
    message: str


class Conflict(BaseModel):
    """An op of the change set and a later event on the branch share a subject."""

    model_config = ConfigDict(frozen=True)

    op_index: int
    subject: str
    event_id: UUID
    seq: int
    type: str


class ValidationReport(BaseModel):
    """Stored in `change_sets.validation`; readable by agents (`to_text`) and the console."""

    errors: list[Issue] = Field(default_factory=list)
    lint: list[LintFinding] = Field(default_factory=list)
    assumed_rules: list[str] = Field(default_factory=list)
    conflicts: list[Conflict] = Field(default_factory=list)
    approval_reasons: list[str] = Field(default_factory=list)
    auto_approved_by: str | None = None
    head_seq: int | None = None
    checked_at: datetime | None = None

    @property
    def ok(self) -> bool:
        return not self.errors and not self.conflicts

    def to_text(self) -> str:
        lines: list[str] = []
        for e in self.errors:
            where = f"op {e.op_index}" if e.op_index is not None else "change set"
            lines.append(f"- {where} [{e.code}]: {e.message}")
        for c in self.conflicts:
            lines.append(
                f"- op {c.op_index} [conflict]: {c.type} (seq {c.seq}) already changed {c.subject}"
            )
        for f in self.lint:
            assumed = " (assumed)" if f.rule_id in self.assumed_rules else ""
            lines.append(f"- lint {f.rule_id} [{f.severity}]{assumed}: {f.message}")
        for r in self.approval_reasons:
            lines.append(f"- needs approval: {r}")
        return "\n".join(lines) or "- no findings"


def subject_keys(op: EventOp) -> set[str]:
    """Subjects an op writes (entities, facts, threads, retcon targets, slugs)."""
    return {s for s, _ in conflict_keys(op.subject_id, op.event)}


def find_conflicts(ops: Sequence[EventOp], later: Iterable[StoredEvent]) -> list[Conflict]:
    taken: dict[str, StoredEvent] = {}
    for ev in later:
        for key, _ in conflict_keys(ev.subject_id, ev.event):
            taken.setdefault(key, ev)
    conflicts: list[Conflict] = []
    for i, op in enumerate(ops):
        for key in sorted(subject_keys(op)):
            if key in taken:
                ev = taken[key]
                conflicts.append(
                    Conflict(op_index=i, subject=key, event_id=ev.id, seq=ev.seq, type=ev.type)
                )
    return conflicts


def op_json(op: EventOp | Mapping[str, Any]) -> dict[str, Any]:
    """JSON stored in `change_sets.ops` (a raw op is kept as given, made JSON-safe)."""
    if isinstance(op, EventOp):
        data = op.model_dump(mode="json")
        return {k: v for k, v in data.items() if v is not None and v != ""}
    result: dict[str, Any] = json.loads(json.dumps(dict(op), default=str))
    return result


class ChangeSetService:
    def __init__(self, session: AsyncSession, linter: CanonLinter | None = None) -> None:
        self.session = session
        self.store = EventStore(session)
        self.linter: CanonLinter = linter or NoLint()

    # ------------------------------------------------------------ reads
    async def get(self, change_set_id: UUID) -> models.ChangeSet:
        cs = await self.session.get(models.ChangeSet, change_set_id)
        if cs is None:
            raise NotFound(f"change set {change_set_id} does not exist")
        return cs

    async def _lock(self, change_set_id: UUID) -> models.ChangeSet:
        stmt = (
            select(models.ChangeSet)
            .where(models.ChangeSet.id == change_set_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        cs = (await self.session.execute(stmt)).scalar_one_or_none()
        if cs is None:
            raise NotFound(f"change set {change_set_id} does not exist")
        return cs

    @staticmethod
    def ops_of(cs: models.ChangeSet) -> list[EventOp]:
        return [EventOp.model_validate(raw) for raw in cs.ops]

    @staticmethod
    def report_of(cs: models.ChangeSet) -> ValidationReport:
        return ValidationReport.model_validate(cs.validation or {})

    def _move(self, cs: models.ChangeSet, status: ChangeSetStatus) -> None:
        if status not in TRANSITIONS[cs.status]:
            raise InvalidStateTransition(
                f"change set {cs.id} is {cs.status}; it cannot become {status}",
                change_set_id=str(cs.id),
                status=cs.status,
            )
        cs.status = status
        if status not in ("proposed", "awaiting_approval"):
            cs.decided_at = datetime.now(UTC)

    async def _set_lifecycle(self, ops: Sequence[EventOp], before: str, after: str) -> None:
        """Move the drafts this change set brings into the canon: `draft` → `candidate` while
        it is pending, back to `draft` when it is rejected or conflicted. Applying it makes
        them approved or canonical (EventStore)."""
        ids = [op.subject_id for op in ops if isinstance(op.event, EntityCreated)]
        if ids:
            moved = await self.session.scalars(
                update(models.Entity)
                .where(models.Entity.id.in_(ids), models.Entity.lifecycle == before)
                .values(lifecycle=after)
                .returning(models.Entity.id)
            )
            await self._notify(list(moved.all()))

    async def _notify(self, entity_ids: Sequence[UUID | None]) -> None:
        """`entity.updated` for entities whose lifecycle moved (sent on commit)."""
        ids = [i for i in entity_ids if i is not None]
        if not ids:
            return
        rows = await self.session.execute(
            select(models.Entity.id, models.Entity.universe_id, models.Entity.lifecycle).where(
                models.Entity.id.in_(ids)
            )
        )
        for entity_id, universe_id, lifecycle in rows.all():
            await publish(
                self.session,
                StreamEvent(
                    type="entity.updated",
                    universe_id=universe_id,
                    data={"entity_id": str(entity_id), "lifecycle": lifecycle},
                ),
            )

    # ------------------------------------------------------------ lifecycle
    async def propose(
        self,
        universe_id: UUID,
        branch: str,
        ops: Sequence[EventOp | Mapping[str, Any]],
        *,
        author_kind: AuthorKind,
        author: str,
        summary: str,
        base_seq: int | None = None,
        auto_apply: bool = True,
        hold: bool = False,
    ) -> models.ChangeSet:
        """Record the proposal, validate it, and apply it at once if no approval is needed.

        A human's proposal approves itself; with `hold` it waits for an explicit approval
        when it needs one, so the person sees the diff first (canon entry, step 13)."""
        if not ops:
            raise InvalidInput("a change set needs at least one op")
        head = await self.store.head_seq(universe_id, branch)
        if base_seq is None:
            base_seq = head
        elif base_seq > head:
            raise InvalidInput(f"base_seq {base_seq} is ahead of the branch head {head}")
        cs = models.ChangeSet(
            universe_id=universe_id,
            branch=branch,
            base_seq=base_seq,
            author_kind=author_kind,
            author=author,
            summary=summary,
            ops=[op_json(op) for op in ops],
            status="proposed",
            validation={},
        )
        self.session.add(cs)
        await self.session.flush()
        await self.validate(cs.id, hold=hold)
        if auto_apply and cs.status == "approved":
            await self.apply(cs.id)
        return cs

    async def validate(self, change_set_id: UUID, *, hold: bool = False) -> models.ChangeSet:
        cs = await self._lock(change_set_id)
        if cs.status != "proposed":
            raise InvalidStateTransition(f"change set {cs.id} is {cs.status}, not proposed")
        report = ValidationReport(checked_at=datetime.now(UTC))
        ops = self._parse(cs.ops, report)
        if not report.errors:
            await self._check_references(cs, ops, report)
        if not report.errors:
            await self._check_lint(cs, ops, report)
        if not report.errors:
            head = await self.store.head_seq(cs.universe_id, cs.branch)
            report.head_seq = head
            if head > cs.base_seq:
                later = await self.store.read(
                    cs.universe_id, cs.branch, after_seq=cs.base_seq, order="seq"
                )
                report.conflicts = find_conflicts(ops, later)
        if report.ok:
            report.approval_reasons = self._approval_reasons(cs, ops, report)
        if not report.ok:
            status: ChangeSetStatus = "invalid"
        elif report.approval_reasons and (cs.author_kind != "human" or hold):
            status = "awaiting_approval"
        else:
            status = "approved"
            if report.approval_reasons:
                report.auto_approved_by = cs.author
        cs.validation = report.model_dump(mode="json")
        self._move(cs, status)
        if status != "invalid":
            await self._set_lifecycle(ops, "draft", "candidate")
        await self.session.flush()
        log.info(
            "change_set.validated",
            change_set_id=str(cs.id),
            status=cs.status,
            errors=len(report.errors),
            conflicts=len(report.conflicts),
        )
        return cs

    async def approve(
        self, change_set_id: UUID, *, reviewer: str, note: str | None = None, apply: bool = True
    ) -> models.ChangeSet:
        cs = await self._lock(change_set_id)
        if cs.status != "awaiting_approval":
            raise InvalidStateTransition(
                f"change set {cs.id} is {cs.status}, not awaiting_approval",
                change_set_id=str(cs.id),
                status=cs.status,
            )
        self._move(cs, "approved")
        self._review(cs, "accept", reviewer, [], note)
        await self.session.flush()
        if apply:
            await self.apply(cs.id)
        return cs

    async def reject(self, change_set_id: UUID, *, reviewer: str, reason: str) -> models.ChangeSet:
        if not reason.strip():
            raise InvalidInput("a rejection needs a reason")
        cs = await self._lock(change_set_id)
        self._move(cs, "rejected")
        self._review(cs, "reject", reviewer, [reason], None)
        await self._set_lifecycle(self.ops_of(cs), "candidate", "draft")
        await self.session.flush()
        log.info("change_set.rejected", change_set_id=str(cs.id), reviewer=reviewer)
        return cs

    async def apply(self, change_set_id: UUID) -> models.ChangeSet:
        """Write the events, or mark the change set `conflicted` (the caller commits either way)."""
        cs = await self._lock(change_set_id)
        if cs.status != "approved":
            raise InvalidStateTransition(
                f"change set {cs.id} is {cs.status}, not approved",
                change_set_id=str(cs.id),
                status=cs.status,
            )
        ops = self.ops_of(cs)
        branch = await self.store.lock_branch(cs.universe_id, cs.branch)
        if branch.status != "open":
            raise InvalidStateTransition(f"branch '{cs.branch}' is {branch.status}")
        head = await self.store.head_seq(cs.universe_id, cs.branch)
        report = self.report_of(cs)
        if head > cs.base_seq:
            later = await self.store.read(
                cs.universe_id, cs.branch, after_seq=cs.base_seq, order="seq"
            )
            conflicts = find_conflicts(ops, later)
            if conflicts:
                report.conflicts = conflicts
                report.head_seq = head
                cs.validation = report.model_dump(mode="json")
                self._move(cs, "conflicted")
                await self._set_lifecycle(ops, "candidate", "draft")
                await self.session.flush()
                log.info(
                    "change_set.conflicted", change_set_id=str(cs.id), conflicts=len(conflicts)
                )
                return cs
        await self.store.append(
            cs.universe_id,
            cs.branch,
            ops,
            source={"kind": cs.author_kind, "ref": cs.author, "change_set": str(cs.id)},
            change_set_id=cs.id,
        )
        self._move(cs, "applied")
        await self.session.flush()
        await self._notify([op.subject_id for op in ops if isinstance(op.event, EntityCreated)])
        log.info("change_set.applied", change_set_id=str(cs.id), events=len(ops))
        return cs

    # ------------------------------------------------------------ checks
    @staticmethod
    def _parse(raw_ops: Sequence[Mapping[str, Any]], report: ValidationReport) -> list[EventOp]:
        ops: list[EventOp] = []
        for i, raw in enumerate(raw_ops):
            try:
                ops.append(EventOp.model_validate(raw))
            except ValidationError as exc:
                for err in exc.errors(include_url=False):
                    loc = ".".join(str(p) for p in err["loc"])
                    report.errors.append(
                        Issue(op_index=i, code="schema", message=f"{loc}: {err['msg']}")
                    )
        return ops

    async def _check_references(
        self, cs: models.ChangeSet, ops: Sequence[EventOp], report: ValidationReport
    ) -> None:
        created: dict[UUID, int] = {}
        slugs: dict[str, int] = {}
        for i, op in enumerate(ops):
            ev = op.event
            if isinstance(ev, EntityCreated):
                assert op.subject_id is not None
                if op.subject_id in created:
                    report.errors.append(
                        Issue(op_index=i, code="entity_exists", message="entity created twice")
                    )
                if ev.slug in slugs:
                    report.errors.append(
                        Issue(op_index=i, code="slug_taken", message=f"slug '{ev.slug}' twice")
                    )
                created[op.subject_id] = i
                slugs[ev.slug] = i
            elif isinstance(ev, EpisodePublished):
                report.errors.append(
                    Issue(
                        op_index=i,
                        code="reserved_event",
                        message="EpisodePublished is emitted by the publication merge only",
                    )
                )

        # Entities created by this change set must be new, universe-wide, or drafts of the
        # same kind that this EntityCreated promotes (revision 2, same id up to the canon).
        if created:
            rows = await self.session.execute(
                select(
                    models.Entity.id,
                    models.Entity.slug,
                    models.Entity.kind,
                    models.Entity.lifecycle,
                ).where(
                    models.Entity.universe_id == cs.universe_id,
                    (models.Entity.id.in_(list(created)))
                    # an archived entity frees its slug
                    | (
                        models.Entity.slug.in_(list(slugs))
                        & (models.Entity.lifecycle != "archived")
                    ),
                )
            )
            for entity_id, slug, kind, lifecycle in rows.all():
                if entity_id in created:
                    index = created[entity_id]
                    event = ops[index].event
                    assert isinstance(event, EntityCreated)
                    if lifecycle != "draft":
                        report.errors.append(
                            Issue(
                                op_index=index,
                                code="entity_exists",
                                message=f"entity {entity_id} already exists ({lifecycle})",
                            )
                        )
                    elif kind != event.kind:
                        report.errors.append(
                            Issue(
                                op_index=index,
                                code="kind_mismatch",
                                message=f"entity {entity_id} is a {kind} draft, not a {event.kind}",
                            )
                        )
                elif slug in slugs:
                    report.errors.append(
                        Issue(
                            op_index=slugs[slug],
                            code="slug_taken",
                            message=f"an entity with slug '{slug}' already exists",
                        )
                    )
            # an id may also exist in another universe
            other = await self.session.execute(
                select(models.Entity.id).where(
                    models.Entity.id.in_(list(created)),
                    models.Entity.universe_id != cs.universe_id,
                )
            )
            for (entity_id,) in other.all():
                report.errors.append(
                    Issue(
                        op_index=created[entity_id],
                        code="entity_exists",
                        message=f"entity {entity_id} already exists",
                    )
                )

        needed: dict[UUID, list[int]] = {}
        for i, op in enumerate(ops):
            refs = set(referenced_entities(op.event))
            if op.subject_id is not None:
                refs.add(op.subject_id)
            for ref in refs:
                if ref in created:
                    if created[ref] > i:
                        report.errors.append(
                            Issue(
                                op_index=i,
                                code="unknown_entity",
                                message=f"entity {ref} is created by a later op "
                                f"({created[ref]}); put its EntityCreated first",
                            )
                        )
                    continue
                needed.setdefault(ref, []).append(i)
        visible = await self.store.visible_entity_ids(cs.universe_id, cs.branch, needed)
        for ref, indexes in needed.items():
            if ref not in visible:
                for i in indexes:
                    report.errors.append(
                        Issue(
                            op_index=i,
                            code="unknown_entity",
                            message=f"entity {ref} does not exist on branch '{cs.branch}'",
                        )
                    )

        for i, op in enumerate(ops):
            if isinstance(op.event, Retcon):
                await self._check_retcon(cs, i, op.event, report)

    async def _check_retcon(
        self, cs: models.ChangeSet, index: int, ev: Retcon, report: ValidationReport
    ) -> None:
        target = await self.store.visible_event(cs.universe_id, cs.branch, ev.supersedes)
        if target is None:
            report.errors.append(
                Issue(
                    op_index=index,
                    code="unknown_event",
                    message=f"event {ev.supersedes} is not visible on branch '{cs.branch}'",
                )
            )
            return
        already = target.superseded_by is not None
        if not already:
            retcons = await self.store.read(cs.universe_id, cs.branch, types=["Retcon"])
            already = any(
                isinstance(r.event, Retcon) and r.event.supersedes == ev.supersedes for r in retcons
            )
        if already:
            report.errors.append(
                Issue(
                    op_index=index,
                    code="already_superseded",
                    message=f"event {ev.supersedes} is already superseded",
                )
            )

    async def _check_lint(
        self, cs: models.ChangeSet, ops: Sequence[EventOp], report: ValidationReport
    ) -> None:
        assumed = sorted({op.event.rule_id for op in ops if isinstance(op.event, AnomalyRecorded)})
        entity_ids = frozenset(op.subject_id for op in ops if op.subject_id is not None)
        subject = LintSubject(
            universe_id=cs.universe_id,
            branch=cs.branch,
            ops=tuple(ops),
            text=cs.summary,
            entity_ids=entity_ids,
            at=min(op.pos for op in ops),
        )
        findings = await self.linter.lint(subject)
        report.lint = list(findings)
        report.assumed_rules = [r for r in assumed if any(f.rule_id == r for f in findings)]
        for f in findings:
            if f.severity == "blocker" and f.rule_id not in assumed:
                report.errors.append(
                    Issue(
                        op_index=f.op_index,
                        code="lint_blocker",
                        message=f"rule {f.rule_id}: {f.message}"
                        " (assume it with an AnomalyRecorded op to ask for approval)",
                    )
                )

    @staticmethod
    def _approval_reasons(
        cs: models.ChangeSet, ops: Sequence[EventOp], report: ValidationReport
    ) -> list[str]:
        reasons: list[str] = []
        if cs.branch == MAIN:
            reasons.append("writes to the published canon (main)")
        for i, op in enumerate(ops):
            if touches_core(op.event):
                reasons.append(f"op {i} changes an identity core ({op.event.type})")
            # Canon entry and official references are human decisions in every mode.
            if isinstance(op.event, EntityCreated):
                reasons.append(f"op {i} brings {op.event.slug} into the canon")
            elif isinstance(op.event, CapsuleVersionPublished):
                reasons.append(f"op {i} publishes capsule version {op.event.version}")
        for rule in report.assumed_rules:
            reasons.append(f"assumes an exception to blocker rule {rule}")
        return reasons

    def _review(
        self,
        cs: models.ChangeSet,
        verdict: Literal["accept", "reject"],
        reviewer: str,
        reasons: list[str],
        note: str | None,
    ) -> None:
        self.session.add(
            models.Review(
                item_type="change_set",
                item_id=cs.id,
                verdict=verdict,
                reasons=reasons,
                note=note,
                reviewer=reviewer,
            )
        )
