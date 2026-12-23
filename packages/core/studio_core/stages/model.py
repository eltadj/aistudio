"""The stage of a place (docs/plan.md 17.12, ADR 0018): a grey model of it in metres, with
named marks people stand on and the cameras of its shots.

The frame of reference is that of the screen: x to the right, y up from the floor, z towards
whoever looks at the open side of the room; the origin is the middle of the floor.
"""

from __future__ import annotations

from collections import Counter
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Metres = Annotated[float, Field(ge=-100, le=100, allow_inf_nan=False)]
Size = Annotated[float, Field(gt=0, le=100, allow_inf_nan=False)]
Point = tuple[Metres, Metres, Metres]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
Key = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")]


class _Part(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Room(_Part):
    """The floor and the walls; the side towards z > 0 is open, for the camera."""

    width: Size = 8
    depth: Size = 6
    height: Size = 3
    walls: bool = True  # none: outdoors


class Block(_Part):
    """A piece of furniture, a machine, a door: a grey volume standing on the floor."""

    id: Key
    name: Name
    shape: Literal["box", "cylinder"] = "box"
    x: Metres = 0
    z: Metres = 0
    y: Metres = 0  # of its underside: 0 stands on the floor
    width: Size = 1
    height: Size = 1
    depth: Size = 1
    turn_deg: float = Field(default=0, ge=-360, le=360, allow_inf_nan=False)


class Scenery(_Part):
    room: Room = Field(default_factory=Room)
    blocks: list[Block] = Field(default_factory=list, max_length=80)


class Mark(_Part):
    """Where somebody stands or something lies. Shots name it (`Placement.mark`)."""

    name: Name
    x: Metres = 0
    y: Metres = 0
    z: Metres = 0

    @property
    def point(self) -> Point:
        return (self.x, self.y, self.z)


class Placed(_Part):
    """Somebody in a view: which part of the picture they take. Out of it counts too."""

    entity_id: UUID
    slug: str
    mark: str
    x: float  # of the middle of the body, 0 at the left edge
    top: float  # of the head, 0 at the top edge
    bottom: float


class Plate(_Part):
    """The view a person gave to a shot, and what it shows: both stay as they were that day,
    whatever moves on the stage since."""

    asset_id: UUID
    key: str  # of what it was drawn from (`geometry.view_key`)
    placed: list[Placed] = Field(default_factory=list, max_length=40)


class StageCamera(_Part):
    """`CameraSpec.stage_camera_id` names it. One made for a shot may have its plate: the image
    this very camera gives of the grey model, with whoever the shot places."""

    id: Key
    name: Name
    position: Point
    target: Point
    lens_mm: float = Field(default=35, ge=8, le=200)
    shot_id: UUID | None = None
    plate: Plate | None = None

    @model_validator(mode="after")
    def _looks_somewhere(self) -> Self:
        if sum((a - b) ** 2 for a, b in zip(self.position, self.target, strict=True)) < 1e-6:
            raise ValueError("a camera looks at a point away from itself")
        return self


class StageContent(_Part):
    """What a person edits of a stage. The cameras of shots are kept apart: they change with
    the framing of their shot."""

    scenery: Scenery = Field(default_factory=Scenery)
    marks: list[Mark] = Field(default_factory=list, max_length=40)
    cameras: list[StageCamera] = Field(default_factory=list, max_length=200)

    @model_validator(mode="after")
    def _named_once(self) -> Self:
        for what, names in (
            ("mark", [m.name.casefold() for m in self.marks]),
            ("camera", [c.id for c in self.cameras]),
            ("block", [b.id for b in self.scenery.blocks]),
        ):
            twice = [n for n, count in Counter(names).items() if count > 1]
            if twice:
                raise ValueError(f"{what} {twice[0]!r} is there twice")
        return self

    def mark(self, name: str | None) -> Mark | None:
        """By its name, whatever the case: the shot list writes it by hand."""
        wanted = (name or "").strip().casefold()
        return next((m for m in self.marks if m.name.casefold() == wanted), None)

    def camera(self, camera_id: str | None) -> StageCamera | None:
        return next((c for c in self.cameras if c.id == camera_id), None)


__all__ = [
    "Block",
    "Mark",
    "Placed",
    "Plate",
    "Point",
    "Room",
    "Scenery",
    "StageCamera",
    "StageContent",
]
