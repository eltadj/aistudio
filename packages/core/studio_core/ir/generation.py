"""Generation level: units sent to a back end and the references that go with them."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import Field

from studio_core.ir.base import EntityRef, IRModel
from studio_core.ir.shot import ShotIR


class RefRole(StrEnum):
    IDENTITY = "identity"
    OUTFIT = "outfit"
    DETAIL = "detail"
    PROP = "prop"
    LOCATION_PLATE = "location_plate"
    KEYFRAME = "keyframe"
    STYLE = "style"
    CONTINUITY = "continuity"
    VOICE = "voice"
    MOTION = "motion"


class ReferenceItem(IRModel):
    asset_id: UUID
    sha256: str
    media: Literal["image", "video", "audio"]
    role: RefRole
    entity: EntityRef | None = None
    label: str  # text injected in the prompt ("Mira, three-quarter left")
    reason: str  # why the planner picked it (traceability)


class ReferencePackage(IRModel):
    items: list[ReferenceItem]  # the order fixes @Image1, @Image2…
    planner_version: str
    dropped: list[str] = []  # discarded candidates and why, for debugging


Aspect = Literal["9:16", "16:9", "1:1", "4:3", "3:4", "21:9"]


class GenerationUnitIR(IRModel):
    unit_id: str  # "ep14.uA"
    shot_ids: list[str]
    duration_s: int = Field(ge=4, le=30)
    aspect: Aspect
    shots: list[ShotIR]
    previous_unit_id: str | None = None  # for a continuation
