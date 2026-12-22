"""Lint contracts shared by the change set service and the executors (docs/plan.md, section 8)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from studio_core.ir.shot import Severity
from studio_core.ledger.events import EventOp


class LintFinding(BaseModel):
    """One rule found violated. `op_index` points into the change set's ops (or the subject's
    `parts`), when known."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    rule_id: str
    severity: Severity
    message: str
    evidence: str = ""
    confidence: float = Field(default=1.0, ge=0, le=1)
    executor: Literal["structured", "llm", "perception"] = "structured"
    op_index: int | None = None


@dataclass(frozen=True)
class LintSubject:
    """What is linted: a change set's ops and/or free text (summary, script).

    `entity_ids` are the entities known to be in scope (cast, location, op subjects);
    entities named in the text are added by the linter. `at` is the story time the text
    happens at (derived rules read the canon there); None means the branch head. `parts` are
    texts a finding must be located in, as in an op (the shots of an episode).
    """

    universe_id: UUID
    branch: str
    ops: Sequence[EventOp] = ()
    text: str = ""
    parts: Sequence[str] = ()
    entity_ids: frozenset[UUID] = field(default_factory=frozenset)
    at: int | None = None


class CanonLinter(Protocol):
    async def lint(self, subject: LintSubject) -> list[LintFinding]: ...


class NoLint:
    """Linter used when lint is off (and in tests that do not exercise it)."""

    async def lint(self, subject: LintSubject) -> list[LintFinding]:
        return []
