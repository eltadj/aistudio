"""What the API, the worker and LabGenerationWorkflow share (docs/plan.md, section 12).

Plain dataclasses: Temporal's default converter carries them, and the workflow sandbox can
import this module (no database, no network). The API starts a workflow by its name, so it
never imports the worker.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal
from uuid import UUID

from studio_core.config import WorkflowsConfig
from studio_core.providers.explain import explain

LAB_GENERATION_WORKFLOW = "LabGenerationWorkflow"
CHARACTER_SHEET_WORKFLOW = "CharacterSheetWorkflow"
LAB_AUTOPILOT_WORKFLOW = "LabAutopilotWorkflow"
GENERATE_UNIT_WORKFLOW = "GenerateUnitWorkflow"
EPISODE_BUILD_WORKFLOW = "EpisodeBuildWorkflow"
NIGHTLY_WORKFLOW = "NightlyWorkflow"
MODEL_TRIALS_WORKFLOW = "ModelTrialsWorkflow"
WIDE_VERSION_WORKFLOW = "WideVersionWorkflow"
PUBLISH_WORKFLOW = "PublishWorkflow"
CANCEL_SIGNAL = "cancel"
PAUSE_SIGNAL = "pause"  # CharacterSheetWorkflow: no new set starts until `resume`
RESUME_SIGNAL = "resume"
AMEND_SIGNAL = "amend"  # an instruction for the next generations, never one under way
SET_MODE_SIGNAL = "set_mode"
# EpisodeBuildWorkflow: what changed is in the database, it reads it again.
WAKE_SIGNAL = "wake"
REPLACE_REFERENCE_SIGNAL = "replace_reference"
REGENERATE_SIGNAL = "regenerate"
STATUS_QUERY = "status"

# Activities of LabGenerationWorkflow, called by name.
LAB_PREPARE = "lab_prepare"  # resolve the references, build, write request + hash, reserve
LAB_SUBMIT = "lab_submit"  # video: submit the job, record provider_job_id
LAB_POLL = "lab_poll"  # video: one status read
LAB_COLLECT = "lab_collect"  # video: download, store, probe, thumbnail
LAB_RUN = "lab_run"  # image, audio: the synchronous call, outputs stored
LAB_SETTLE = "lab_settle"  # actual cost settled, status completed
LAB_FINISH = "lab_finish"  # failed, cancelled or budget_blocked: reservation closed
LAB_AMEND = "lab_amend"  # an instruction joins the words of generations not yet submitted
AUTOPILOT_DECIDE = "autopilot_decide"  # what happened → the next action, or a stop
AUTOPILOT_THINK = "autopilot_think"  # a step Claude does: the profile, the ranking
AUTOPILOT_FINISH = "autopilot_finish"  # cancelled, or taken over
UNIT_NEXT = "unit_next"  # what the clip needs now, read from its takes
UNIT_PERCEIVE = "unit_perceive"  # the clip is there: its last image, its checks
UNIT_REPAIR = "unit_repair"  # it failed them, in Autopilot: a repair, or a person
EPISODE_NEXT = "episode_next"  # what can start now, read from the database
EPISODE_THINK = "episode_think"  # a step Claude does: the script, the shot list
EPISODE_MAKE = "episode_make"  # a step the studio does: the animatic, the publication
EPISODE_STOP = "episode_stop"  # cancelled: what waits is given up
EPISODE_FAILED = "episode_failed"  # a step broke in a way it could not write itself
LEARN = "learn"  # what the night learns from the decisions of the day, free
TRIALS_OPEN = "trials_open"  # the trial clips of this night, within what a person allowed
DISTRIBUTION_WIDEN = "distribution_widen"  # the horizontal version of an episode, by FFmpeg
PUBLISH_NEXT = "publish_next"  # a post for a network: what it waits for
PUBLISH_SEND = "publish_send"
PUBLISH_LOOK = "publish_look"  # what became of it
PUBLISH_STOP = "publish_stop"
TRIAL_JUDGE = "trial_judge"  # a trial clip is there, or never will be: what it is worth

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


def lab_autopilot_workflow_id(run_id: UUID | str) -> str:
    return f"lab-autopilot-{run_id}"


def generate_unit_workflow_id(unit_id: UUID | str) -> str:
    return f"unit-{unit_id}"


def model_trials_workflow_id(launch_id: UUID | str) -> str:
    return f"model-trials-{launch_id}"


def wide_version_workflow_id(episode_id: UUID | str) -> str:
    return f"wide-version-{episode_id}"


def publish_workflow_id(publication_id: UUID | str) -> str:
    return f"publish-{publication_id}"


def episode_build_workflow_id(episode_id: UUID | str) -> str:
    return f"episode-{episode_id}"


# What each kind of workflow answers to (`POST /workflows/{id}/signal`).
WORKFLOW_SIGNALS: dict[str, tuple[str, ...]] = {
    "lab-generation-": (CANCEL_SIGNAL,),
    "character-sheet-": (PAUSE_SIGNAL, RESUME_SIGNAL, CANCEL_SIGNAL, AMEND_SIGNAL),
    "lab-autopilot-": (
        PAUSE_SIGNAL,
        RESUME_SIGNAL,
        CANCEL_SIGNAL,
        AMEND_SIGNAL,
        SET_MODE_SIGNAL,
    ),
    "episode-": (
        PAUSE_SIGNAL,
        RESUME_SIGNAL,
        CANCEL_SIGNAL,
        AMEND_SIGNAL,
        REPLACE_REFERENCE_SIGNAL,
        REGENERATE_SIGNAL,
        SET_MODE_SIGNAL,
    ),
}


def workflow_parts(workflow_id: str) -> tuple[str, UUID] | None:
    """The kind (its prefix) and the object of a workflow id; None when it is not one."""
    for prefix in WORKFLOW_SIGNALS:
        if workflow_id.startswith(prefix):
            try:
                return prefix, UUID(workflow_id.removeprefix(prefix))
            except ValueError:
                return None
    return None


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
    # Above 0, preparing may take as long as collecting (a clip of another model is cut to the
    # frame of this one first) and says that it goes on. 0: a set, whose steps are short.
    heartbeat_s: float = 0

    @classmethod
    def of(cls, generation_id: UUID | str, config: WorkflowsConfig) -> LabGenerationInput:
        lab = config.lab_generation
        return cls(
            generation_id=str(generation_id),
            retry=RetryInput(**config.retry.model_dump()),
            step_timeout_s=lab.step_timeout_s,
            submit_timeout_s=lab.submit_timeout_s,
            collect_timeout_s=lab.collect_timeout_s,
            heartbeat_s=config.heartbeat_s,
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
class LabAutopilotInput:
    """One run of the Autopilot; everything else is read from its row at each decision."""

    run_id: str
    retry: RetryInput
    step_timeout_s: float
    submit_timeout_s: float
    collect_timeout_s: float
    think_timeout_s: float

    @classmethod
    def of(cls, run_id: UUID | str, config: WorkflowsConfig) -> LabAutopilotInput:
        lab = config.lab_generation
        return cls(
            run_id=str(run_id),
            retry=RetryInput(**config.retry.model_dump()),
            step_timeout_s=lab.step_timeout_s,
            submit_timeout_s=lab.submit_timeout_s,
            collect_timeout_s=lab.collect_timeout_s,
            think_timeout_s=config.think_timeout_s,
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
class GenerateUnitInput:
    """One clip of an episode; what it needs is read from its takes at each step."""

    unit_id: str
    retry: RetryInput
    step_timeout_s: float
    submit_timeout_s: float
    collect_timeout_s: float
    perceive_timeout_s: float
    heartbeat_s: float = 0  # 0: a workflow started before ST-30, whose steps say nothing

    @classmethod
    def of(cls, unit_id: UUID | str, config: WorkflowsConfig) -> GenerateUnitInput:
        lab = config.lab_generation
        return cls(
            unit_id=str(unit_id),
            retry=RetryInput(**config.retry.model_dump()),
            step_timeout_s=lab.step_timeout_s,
            submit_timeout_s=lab.submit_timeout_s,
            collect_timeout_s=lab.collect_timeout_s,
            perceive_timeout_s=config.perceive_timeout_s,
            heartbeat_s=config.heartbeat_s,
        )

    def child(self, generation_id: str) -> LabGenerationInput:
        return LabGenerationInput(
            generation_id=generation_id,
            retry=self.retry,
            step_timeout_s=self.step_timeout_s,
            submit_timeout_s=self.submit_timeout_s,
            collect_timeout_s=self.collect_timeout_s,
            heartbeat_s=self.heartbeat_s,
        )


@dataclass(frozen=True)
class UnitStep:
    """What a clip needs now. `outcome` at the end: the state of its last take."""

    do: Literal["generate", "perceive", "repair", "end"]
    take_id: str | None = None
    generation_id: str | None = None
    outcome: str = ""


@dataclass(frozen=True)
class EpisodeBuildInput:
    """An episode; everything else is read from the database at each turn (ADR 0014)."""

    episode_id: str
    retry: RetryInput
    step_timeout_s: float
    submit_timeout_s: float
    collect_timeout_s: float
    perceive_timeout_s: float
    think_timeout_s: float
    make_timeout_s: float
    heartbeat_s: float = 0

    @classmethod
    def of(cls, episode_id: UUID | str, config: WorkflowsConfig) -> EpisodeBuildInput:
        lab = config.lab_generation
        return cls(
            episode_id=str(episode_id),
            retry=RetryInput(**config.retry.model_dump()),
            step_timeout_s=lab.step_timeout_s,
            submit_timeout_s=lab.submit_timeout_s,
            collect_timeout_s=lab.collect_timeout_s,
            perceive_timeout_s=config.perceive_timeout_s,
            think_timeout_s=config.episode_think_timeout_s,
            make_timeout_s=config.make_timeout_s,
            heartbeat_s=config.heartbeat_s,
        )

    def generation(self, generation_id: str) -> LabGenerationInput:
        return LabGenerationInput(
            generation_id=generation_id,
            retry=self.retry,
            step_timeout_s=self.step_timeout_s,
            submit_timeout_s=self.submit_timeout_s,
            collect_timeout_s=self.collect_timeout_s,
        )

    def unit(self, unit_id: str) -> GenerateUnitInput:
        return GenerateUnitInput(
            unit_id=unit_id,
            retry=self.retry,
            step_timeout_s=self.step_timeout_s,
            submit_timeout_s=self.submit_timeout_s,
            collect_timeout_s=self.collect_timeout_s,
            perceive_timeout_s=self.perceive_timeout_s,
            heartbeat_s=self.heartbeat_s,
        )


@dataclass(frozen=True)
class TrialClip:
    trial_id: str
    generation_id: str


@dataclass(frozen=True)
class ModelTrialsInput:
    """The clips that say what the video models are worth (M9-07, ADR 0020)."""

    clips: list[TrialClip]
    at_once: int
    retry: RetryInput
    step_timeout_s: float
    submit_timeout_s: float
    collect_timeout_s: float
    perceive_timeout_s: float
    heartbeat_s: float = 0

    @classmethod
    def of(cls, clips: list[TrialClip], at_once: int, config: WorkflowsConfig) -> ModelTrialsInput:
        lab = config.lab_generation
        return cls(
            clips=clips,
            at_once=at_once,
            retry=RetryInput(**config.retry.model_dump()),
            step_timeout_s=lab.step_timeout_s,
            submit_timeout_s=lab.submit_timeout_s,
            collect_timeout_s=lab.collect_timeout_s,
            perceive_timeout_s=config.perceive_timeout_s,
            heartbeat_s=config.heartbeat_s,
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
class NightlyInput:
    """What the studio does each night, on its own (M9-05, ADR 0019)."""

    retry: RetryInput
    learn_timeout_s: float
    # With no clip: how the night films those it opens (M9-07).
    trials: ModelTrialsInput

    @classmethod
    def of(cls, config: WorkflowsConfig, *, at_once: int) -> NightlyInput:
        return cls(
            retry=RetryInput(**config.retry.model_dump()),
            learn_timeout_s=config.learn_timeout_s,
            trials=ModelTrialsInput.of([], at_once, config),
        )


@dataclass(frozen=True)
class BuildJob:
    """Something an episode can start. `key` names it while it runs."""

    kind: Literal["generation", "clip", "think", "make"]
    key: str
    target: str  # a generation, a clip, or the name of the step


@dataclass(frozen=True)
class EpisodePlan:
    status: str
    paused: bool = False
    jobs: list[BuildJob] = field(default_factory=list)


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


@dataclass(frozen=True)
class AutopilotReport:
    """What happened since the last decision."""

    step: str = ""
    generation_id: str | None = None  # it ended, one way or another
    failure: GenerationFailure | None = None  # of a step Claude does
    instruction: str = ""


@dataclass(frozen=True)
class AutopilotDecision:
    do: Literal["think", "generate", "end"]
    step: str = ""
    generation_id: str | None = None


@dataclass
class WideVersionInput:
    """The horizontal version of a published episode (D-02)."""

    episode_id: str
    make_timeout_s: float
    heartbeat_s: float
    retry: RetryInput

    @classmethod
    def of(cls, episode_id: UUID, config: WorkflowsConfig) -> WideVersionInput:
        return cls(
            episode_id=str(episode_id),
            make_timeout_s=config.make_timeout_s,
            heartbeat_s=config.heartbeat_s,
            retry=RetryInput(**config.retry.model_dump()),
        )


@dataclass(frozen=True)
class PublishStep:
    """What a post for a network needs, and in how long."""

    do: Literal["send", "look", "end"]
    wait_s: float = 0


@dataclass
class PublishInput:
    """One post for one account (D-06); everything else is read from the database."""

    publication_id: str
    step_timeout_s: float
    send_timeout_s: float
    heartbeat_s: float
    retry: RetryInput

    @classmethod
    def of(cls, publication_id: UUID, config: WorkflowsConfig) -> PublishInput:
        return cls(
            publication_id=str(publication_id),
            step_timeout_s=config.lab_generation.submit_timeout_s,
            send_timeout_s=config.send_timeout_s,
            heartbeat_s=config.heartbeat_s,
            retry=RetryInput(**config.retry.model_dump()),
        )
