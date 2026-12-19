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
from studio_core.ir.lab import (
    CapsuleManifest,
    EntityProfile,
    GenerationSpec,
    ReferenceAttrs,
    ReferenceOverride,
    Region,
    SpecReference,
)
from studio_core.ir.prompt import MentionSegment, PromptDoc, RefSegment, TextSegment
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
    # Revision 2 (ADR 0004): Creative Lab and generation spec.
    PromptDoc,
    EntityProfile,
    GenerationSpec,
    ReferenceOverride,
    CapsuleManifest,
)

__all__ = [
    "EXPORTED_MODELS",
    "IR_VERSION",
    "BeatIR",
    "CameraSpec",
    "CapsuleManifest",
    "Defect",
    "DefectCode",
    "DialogueLine",
    "EntityProfile",
    "EntityRef",
    "Framing",
    "GenerationSpec",
    "GenerationUnitIR",
    "IRModel",
    "MentionSegment",
    "Placement",
    "Predicate",
    "PromptDoc",
    "RefRole",
    "RefSegment",
    "ReferenceAttrs",
    "ReferenceItem",
    "ReferenceOverride",
    "ReferencePackage",
    "Region",
    "RepairPlan",
    "RepairStep",
    "SceneIR",
    "ShotContract",
    "ShotIR",
    "SpecReference",
    "StoryIR",
    "StoryTime",
    "TextSegment",
    "end_of_episode",
    "split_story_pos",
    "story_pos",
]
