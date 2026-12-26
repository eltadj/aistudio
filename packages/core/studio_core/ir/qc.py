"""QC level: typed defects found by perception, and repair plans."""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal
from uuid import UUID

from pydantic import Field

from studio_core.ir.base import EntityRef, IRModel
from studio_core.ir.shot import Severity


class DefectCode(StrEnum):
    ID_DRIFT = "ID_DRIFT"
    ID_SWAP = "ID_SWAP"
    MISSING_ENTITY = "MISSING_ENTITY"
    EXTRA_ENTITY = "EXTRA_ENTITY"
    OUTFIT_MISMATCH = "OUTFIT_MISMATCH"
    CONTRACT_VIOLATION = "CONTRACT_VIOLATION"
    PROP_WRONG = "PROP_WRONG"
    SPATIAL_MISMATCH = "SPATIAL_MISMATCH"
    DIALOGUE_MISMATCH = "DIALOGUE_MISMATCH"
    WRONG_SPEAKER = "WRONG_SPEAKER"
    LIPSYNC_OFFSET = "LIPSYNC_OFFSET"
    STYLE_DRIFT = "STYLE_DRIFT"
    COMPOSITE_LOOK = "COMPOSITE_LOOK"  # somebody looks pasted on their set (ST-40, ADR 0022)
    CONTINUITY_BREAK = "CONTINUITY_BREAK"  # does not follow the sheet or a neighbour (ADR 0023)
    INTENT_MISMATCH = "INTENT_MISMATCH"
    ARTIFACT = "ARTIFACT"
    DURATION_MISMATCH = "DURATION_MISMATCH"


class Defect(IRModel):
    code: DefectCode
    shot_id: str
    entity: EntityRef | None = None
    predicate_id: str | None = None
    t_start_ms: int
    t_end_ms: int
    severity: Severity
    confidence: float = Field(ge=0, le=1)
    evidence: dict[str, Any]  # frames, scores, transcript, VLM answer
    description: str  # readable sentence, also used in the edit prompt


RepairOperatorName = Literal[
    "edit", "trim_continue", "redub", "regenerate_shot", "regenerate_unit", "accept"
]


class RepairStep(IRModel):
    operator: RepairOperatorName
    defect_codes: list[DefectCode]
    instruction: str  # e.g. "Move the bandage to her left hand. Change nothing else."
    expected_cost_usd: float
    predicted_success: float


class RepairPlan(IRModel):
    take_id: UUID
    steps: list[RepairStep]
