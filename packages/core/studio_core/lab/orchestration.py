"""What the API, the worker and LabGenerationWorkflow share (docs/plan.md, section 12).

Plain dataclasses: Temporal's default converter carries them, and the workflow sandbox can
import this module (no database, no network). The API starts a workflow by its name, so it
never imports the worker.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from studio_core.config import WorkflowsConfig
from studio_core.providers.explain import explain

LAB_GENERATION_WORKFLOW = "LabGenerationWorkflow"
CHARACTER_SHEET_WORKFLOW = "CharacterSheetWorkflow"
CANCEL_SIGNAL = "cancel"
PAUSE_SIGNAL = "pause"  # CharacterSheetWorkflow: no new set starts until `resume`
RESUME_SIGNAL = "resume"
SHEET_SIGNALS = (PAUSE_SIGNAL, RESUME_SIGNAL, CANCEL_SIGNAL)

# Activities of LabGenerationWorkflow, called by name.
LAB_PREPARE = "lab_prepare"  # resolve the references, build, write request + hash, reserve
LAB_SUBMIT = "lab_submit"  # video: submit the job, record provider_job_id
LAB_POLL = "lab_poll"  # video: one status read
LAB_COLLECT = "lab_collect"  # video: download, store, probe, thumbnail
LAB_RUN = "lab_run"  # image, audio: the synchronous call, outputs stored
LAB_SETTLE = "lab_settle"  # actual cost settled, status completed
LAB_FINISH = "lab_finish"  # failed, cancelled or budget_blocked: reservation closed

# Exception class names that end a generation at once (errors.py keeps these names). An
# activity also marks any error that is not worth retrying as non-retryable.
NON_RETRYABLE_ERRORS = (
    "BudgetExceeded",
    "ContentPolicyViolation",
    "InvalidIR",
    "InvalidInput",
    "InvalidStateTransition",
    "NotFound",
)


def lab_generation_workflow_id(generation_id: UUID | str) -> str:
    """Readable and unique: starting the same generation twice is refused by Temporal."""
    return f"lab-generation-{generation_id}"


def character_sheet_workflow_id(sheet_id: UUID | str) -> str:
    return f"character-sheet-{sheet_id}"


@dataclass(frozen=True)
class RetryInput:
    initial_interval_s: float
    backoff: float
    max_interval_s: float
    max_attempts: int


@dataclass(frozen=True)
class LabGenerationInput:
    generation_id: str
    retry: RetryInput
    step_timeout_s: float
    submit_timeout_s: float
    collect_timeout_s: float

    @classmethod
    def of(cls, generation_id: UUID | str, config: WorkflowsConfig) -> LabGenerationInput:
        lab = config.lab_generation
        return cls(
            generation_id=str(generation_id),
            retry=RetryInput(**config.retry.model_dump()),
            step_timeout_s=lab.step_timeout_s,
            submit_timeout_s=lab.submit_timeout_s,
            collect_timeout_s=lab.collect_timeout_s,
        )


@dataclass(frozen=True)
class CharacterSheetInput:
    """A sheet: its generations, one per set, run one after the other as children (each a
    LabGenerationWorkflow under its usual id, so cancelling one generation still works)."""

    sheet_id: str
    generation_ids: list[str]
    retry: RetryInput
    step_timeout_s: float
    submit_timeout_s: float
    collect_timeout_s: float

    @classmethod
    def of(
        cls, sheet_id: UUID | str, generation_ids: list[UUID], config: WorkflowsConfig
    ) -> CharacterSheetInput:
        lab = config.lab_generation
        return cls(
            sheet_id=str(sheet_id),
            generation_ids=[str(g) for g in generation_ids],
            retry=RetryInput(**config.retry.model_dump()),
            step_timeout_s=lab.step_timeout_s,
            submit_timeout_s=lab.submit_timeout_s,
            collect_timeout_s=lab.collect_timeout_s,
        )

    def child(self, generation_id: str) -> LabGenerationInput:
        return LabGenerationInput(
            generation_id=generation_id,
            retry=self.retry,
            step_timeout_s=self.step_timeout_s,
            submit_timeout_s=self.submit_timeout_s,
            collect_timeout_s=self.collect_timeout_s,
        )


@dataclass(frozen=True)
class PreparedGeneration:
    """What the workflow needs once the request is written and the cost reserved."""

    asynchronous: bool  # a job to submit and poll (video), else one synchronous call
    poll_interval_s: float
    timeout_s: float  # the synchronous call, or the whole wait for the job


@dataclass(frozen=True)
class GenerationFailure:
    """`generations.error`: a stable code, a readable message, whether a retry may help."""

    code: str
    message: str
    retryable: bool = False

    def to_json(self) -> dict[str, Any]:
        """With the creator's words and the fix to try when the message is known (ST-10)."""
        data: dict[str, Any] = {
            "code": self.code,
            "message": self.message,
            "retryable": self.retryable,
        }
        if explained := explain(self.message):
            data.update(explained.to_json())
        return data

    @classmethod
    def of(cls, data: Any, fallback: str) -> GenerationFailure:
        """From the details an activity attached to its error (a dict), else `fallback`."""
        if isinstance(data, dict) and isinstance(data.get("code"), str):
            return cls(
                code=data["code"],
                message=str(data.get("message") or fallback),
                retryable=bool(data.get("retryable", False)),
            )
        return cls(code="internal_error", message=fallback)
