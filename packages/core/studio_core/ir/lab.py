"""Creative Lab objects and the generation spec (docs/plan.md, section 9, revision 2).

`GenerationSpec` is the single input of every adapter (ADR 0004, D6): the production
compiler and the Lab composer both produce one, and `build(spec, refs)` turns it into the
exact provider request. A spec holds no URL: references are resolved just before `build`.
"""

from __future__ import annotations

import re
from typing import Any, Literal
from uuid import UUID

from pydantic import Field, field_validator, model_validator

from studio_core.ir.base import EntityRef, IRModel
from studio_core.ir.generation import ReferenceItem
from studio_core.ir.prompt import PromptDoc
from studio_core.ir.shot import Framing

EntityKind = Literal["character", "location", "prop", "outfit", "voice", "creature", "faction"]
Media = Literal["image", "video", "audio"]
Operator = Literal["generate", "edit", "continue", "variation", "tts", "voice_design", "upscale"]

# Which operators exist for which media, and which start from a source asset.
OPERATORS: dict[str, frozenset[str]] = {
    "image": frozenset({"generate", "edit", "variation", "upscale"}),
    "video": frozenset({"generate", "edit", "continue", "upscale"}),
    "audio": frozenset({"tts", "voice_design"}),
}
NEEDS_SOURCE = frozenset({"edit", "continue", "variation", "upscale"})
NEEDS_PROMPT = frozenset({"generate", "tts", "voice_design"})
_HEX_COLOUR = r"^#[0-9A-Fa-f]{6}$"


class EntityProfile(IRModel):
    """Structured description of a draft; becomes events when it enters the canon."""

    kind: EntityKind
    name: str = Field(min_length=1)
    logline: str = ""
    core: dict[str, str] = {}  # proposed identity core: silhouette, face, palette, proportions
    surface: dict[str, str] = {}  # default outfit, hair, accessories
    palette: list[str] = []  # hex colours
    personality: str = ""
    voice_brief: str = ""
    donts: list[str] = []  # visual prohibitions ("never glasses")
    tags: list[str] = []
    generation_prompt: PromptDoc  # base prompt, in English, ready for the dialect

    @field_validator("palette")
    @classmethod
    def _hex_colours(cls, palette: list[str]) -> list[str]:
        bad = [c for c in palette if not re.match(_HEX_COLOUR, c)]
        if bad:
            raise ValueError(f"palette colours must be #RRGGBB, got {bad}")
        return palette


class ReferenceAttrs(IRModel):
    """Structured metadata of a reference, used by the planner. Known by construction (the
    preset that produced it) or detected (archivist), then validated by a person."""

    view_yaw: int | None = Field(default=None, ge=-180, le=180)  # 0 = facing the camera
    expression: str | None = None  # neutral, joy, anger, sadness, surprise, fear, or free text
    pose: str | None = None  # idle, walk, run, sit, point, or free text
    framing: Framing | None = None
    lighting: Literal["day", "night", "dusk", "interior", "neutral"] | None = None
    preset: str | None = None  # entry of config/lab_presets.yaml that produced it


class Region(IRModel):
    """Area targeted by an edit: a normalised box or a mask, and a time range for a video."""

    box: tuple[float, float, float, float] | None = None  # x, y, w, h in [0, 1]
    mask_asset_id: UUID | None = None  # black-and-white PNG at the size of the source
    t_start_ms: int | None = Field(default=None, ge=0)
    t_end_ms: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _consistent(self) -> Region:
        if self.box is None and self.mask_asset_id is None and self.t_start_ms is None:
            raise ValueError("a region needs a box, a mask or a time range")
        if self.box is not None:
            x, y, w, h = self.box
            if not (0 <= x < 1 and 0 <= y < 1 and 0 < w <= 1 and 0 < h <= 1):
                raise ValueError("box values must be in [0, 1] with a positive size")
            if x + w > 1 + 1e-9 or y + h > 1 + 1e-9:
                raise ValueError("the box goes past the edge of the picture")
        if (self.t_start_ms is None) != (self.t_end_ms is None):
            raise ValueError("a time range needs both t_start_ms and t_end_ms")
        if (
            self.t_start_ms is not None
            and self.t_end_ms is not None
            and self.t_end_ms <= self.t_start_ms
        ):
            raise ValueError("t_end_ms must be after t_start_ms")
        return self


class ReferenceOverride(IRModel):
    """Manual change to the package proposed by the reference planner."""

    op: Literal["add", "remove", "replace", "pin"]
    target_asset_id: UUID | None = None  # for remove, replace
    item: ReferenceItem | None = None  # for add, replace, pin
    note: str = ""

    @model_validator(mode="after")
    def _operands(self) -> ReferenceOverride:
        needs_target = self.op in ("remove", "replace")
        needs_item = self.op in ("add", "replace", "pin")
        if needs_target != (self.target_asset_id is not None):
            raise ValueError(f"{self.op} {'needs' if needs_target else 'takes no'} target_asset_id")
        if needs_item != (self.item is not None):
            raise ValueError(f"{self.op} {'needs' if needs_item else 'takes no'} item")
        return self


class SpecReference(IRModel):
    item: ReferenceItem  # asset, sha256, role, entity, label, reason
    source: Literal["auto", "manual", "pinned"]  # planner, person, pinned by a person
    scope: Literal["canonical", "approved", "candidate", "temporary"]


class GenerationSpec(IRModel):
    """Single adapter input. No URL: they are resolved just before build()."""

    media: Media
    operator: Operator
    backend_id: str = Field(min_length=1)
    prompt: str = ""  # final text, @ImageN tags already placed
    references: list[SpecReference] = []  # the order fixes @Image1, @Video1, @Audio1
    params: dict[str, Any] = {}  # checked against capabilities.yaml (params, M3-11)
    n_outputs: int = Field(default=1, ge=1, le=10)
    source_asset_id: UUID | None = None  # edit, continue, variation, upscale
    region: Region | None = None
    instruction: str = ""  # edit instruction, when distinct from the prompt
    dialect: str | None = None  # template used, for traceability
    planner_version: str | None = None

    @model_validator(mode="after")
    def _coherent(self) -> GenerationSpec:
        if self.operator not in OPERATORS[self.media]:
            raise ValueError(f"operator {self.operator} does not apply to {self.media}")
        if (self.operator in NEEDS_SOURCE) != (self.source_asset_id is not None):
            raise ValueError(
                f"{self.operator} {'needs' if self.operator in NEEDS_SOURCE else 'takes no'}"
                " source_asset_id"
            )
        if self.region is not None and self.operator != "edit":
            raise ValueError("only an edit targets a region")
        if self.operator in NEEDS_PROMPT and not self.prompt.strip():
            raise ValueError(f"{self.operator} needs a prompt")
        if self.operator == "edit" and not (self.prompt.strip() or self.instruction.strip()):
            raise ValueError("an edit needs a prompt or an instruction")
        ids = [r.item.asset_id for r in self.references]
        if len(ids) != len(set(ids)):
            raise ValueError("the same asset is referenced twice")
        return self

    def reference_items(self) -> list[ReferenceItem]:
        return [r.item for r in self.references]


class CapsuleManifest(IRModel):
    """Content of one capsule version, stored as a content-addressed JSON asset."""

    entity: EntityRef
    version: int = Field(ge=1)
    items: list[ReferenceItem]  # approved items only
    anchors: list[UUID]  # asset_id of the anchors
    voice_asset_id: UUID | None = None
    voice_settings: dict[str, Any] = {}  # provider, voice_id, settings
    embedding_model: str | None = None

    @model_validator(mode="after")
    def _anchors_are_items(self) -> CapsuleManifest:
        ids = {i.asset_id for i in self.items}
        if missing := [a for a in self.anchors if a not in ids]:
            raise ValueError(f"anchors not in the manifest items: {missing}")
        if self.voice_asset_id is not None and self.voice_asset_id not in ids:
            raise ValueError("the voice asset is not in the manifest items")
        return self
