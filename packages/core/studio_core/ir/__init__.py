"""Intermediate representation (docs/plan.md, section 9).

The only objects agents produce, the compiler consumes and the console displays.
Exported to JSON Schema and TypeScript by scripts/export_schemas.py.
"""

from studio_core.ir.base import (
    IR_VERSION,
    EntityRef,
    IRModel,
    StoryTime,
    end_of_episode,
    split_story_pos,
    story_pos,
)
from studio_core.ir.generation import (
    GenerationUnitIR,
    ReferenceItem,
    ReferencePackage,
    RefRole,
)
from studio_core.ir.qc import Defect, DefectCode, RepairPlan, RepairStep
from studio_core.ir.shot import CameraSpec, Framing, Placement, Predicate, ShotContract, ShotIR
from studio_core.ir.story import BeatIR, DialogueLine, SceneIR, StoryIR

# Top-level models exported to JSON Schema / TypeScript (nested ones follow via $defs).
EXPORTED_MODELS: tuple[type[IRModel], ...] = (
    StoryIR,
    ShotIR,
    GenerationUnitIR,
    ReferencePackage,
    Defect,
    RepairPlan,
)

__all__ = [
    "EXPORTED_MODELS",
    "IR_VERSION",
    "BeatIR",
    "CameraSpec",
    "Defect",
    "DefectCode",
    "DialogueLine",
    "EntityRef",
    "Framing",
    "GenerationUnitIR",
    "IRModel",
    "Placement",
    "Predicate",
    "RefRole",
    "ReferenceItem",
    "ReferencePackage",
    "RepairPlan",
    "RepairStep",
    "SceneIR",
    "ShotContract",
    "ShotIR",
    "StoryIR",
    "StoryTime",
    "end_of_episode",
    "split_story_pos",
    "story_pos",
]
