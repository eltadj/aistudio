"""Shot level: the editing unit, with its contract on the state of the world."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import Field

from studio_core.ir.base import EntityRef, IRModel, StoryTime
from studio_core.ir.story import DialogueLine


class Framing(StrEnum):
    ECU = "extreme_close_up"
    CU = "close_up"
    MCU = "medium_close_up"
    MS = "medium"
    MWS = "medium_wide"
    WS = "wide"
    INSERT = "insert"


class CameraSpec(IRModel):
    framing: Framing
    yaw_deg: float = 0  # 0 = facing the main subject
    pitch_deg: float = 0  # negative = high angle
    lens_mm: float = 35
    move: Literal[
        "static",
        "push_in",
        "pull_out",
        "pan_left",
        "pan_right",
        "tilt_up",
        "tilt_down",
        "handheld",
        "orbit",
    ] = "static"
    stage_camera_id: str | None = None  # camera placed on the Stage


class Placement(IRModel):
    entity: EntityRef
    mark: str | None = None  # Stage mark name
    facing: Literal["camera", "left", "right", "away", "other"] = "camera"
    action: str = ""


PredicateKind = Literal[
    "present",
    "absent",
    "wears",
    "holds",
    "condition",
    "at_mark",
    "left_of",
    "says",
    "expression",
]
Severity = Literal["low", "medium", "high", "blocker"]


class Predicate(IRModel):
    """Checkable assertion on the picture or the sound."""

    predicate_id: str
    subject: EntityRef
    kind: PredicateKind
    value: str = ""  # "left_hand", "rain_outfit", "That's the sock…"
    severity: Severity = "high"


class ShotContract(IRModel):
    pre: list[Predicate] = []
    post: list[Predicate] = []
    invariants: list[Predicate] = []  # true during the whole shot


class ShotIR(IRModel):
    shot_id: str  # "ep14.sh04"
    time: StoryTime
    duration_s: float = Field(gt=0.5, le=30)
    camera: CameraSpec
    location: EntityRef
    placements: list[Placement]
    dialogue: list[DialogueLine] = []
    description: str  # visible action, one or two sentences
    intent: str = ""  # what the viewer must feel, or must not see
    contract: ShotContract = Field(default_factory=ShotContract)
    continuous_with_previous: bool = False
