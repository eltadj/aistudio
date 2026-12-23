"""What a camera of the stage sees (docs/plan.md 17.12; tickets M9-02, M9-03).

A lens is that of a full-frame camera held the way the picture is: 36 mm along its long side.
Pure functions: the console draws the same picture with three.js (`apps/web/lib/stage.ts`).
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID

from studio_core.config import StageConfig
from studio_core.ir.shot import Framing, Placement
from studio_core.stages.model import Mark, Placed, Point, StageCamera, StageContent

SENSOR_LONG_SIDE_MM = 36.0
_NEAR_M = 0.05  # nearer than this is behind the lens


@dataclass(frozen=True)
class Seen:
    """A point in the picture: 0, 0 is its top left corner, 1, 1 its bottom right one."""

    x: float
    y: float
    depth: float  # metres in front of the lens


def half_angles(lens_mm: float, aspect: str) -> tuple[float, float]:
    """The tangent of half the angle seen, across and up."""
    w, h = (float(n) for n in aspect.split(":"))
    long_side = SENSOR_LONG_SIDE_MM / 2 / lens_mm
    return (long_side, long_side * h / w) if w >= h else (long_side * w / h, long_side)


def _axes(camera: StageCamera) -> tuple[Point, Point, Point]:
    """Where it looks, its right and its up."""
    fx, fy, fz = (t - p for t, p in zip(camera.target, camera.position, strict=True))
    length = math.sqrt(fx * fx + fy * fy + fz * fz)
    f = (fx / length, fy / length, fz / length)
    flat = math.hypot(f[0], f[2])
    # Straight up or down there is no horizon: the right of the room is the right of the image.
    r = (-f[2] / flat, 0.0, f[0] / flat) if flat > 1e-6 else (1.0, 0.0, 0.0)
    u = (r[1] * f[2] - r[2] * f[1], r[2] * f[0] - r[0] * f[2], r[0] * f[1] - r[1] * f[0])
    return f, r, u


def project(camera: StageCamera, aspect: str, point: Point) -> Seen | None:
    """Where a point falls in the picture; None behind the camera."""
    f, r, u = _axes(camera)
    v = tuple(p - c for p, c in zip(point, camera.position, strict=True))
    depth = sum(a * b for a, b in zip(v, f, strict=True))
    if depth < _NEAR_M:
        return None
    across, up = half_angles(camera.lens_mm, aspect)
    return Seen(
        x=0.5 + sum(a * b for a, b in zip(v, r, strict=True)) / (2 * across * depth),
        y=0.5 - sum(a * b for a, b in zip(v, u, strict=True)) / (2 * up * depth),
        depth=depth,
    )


def place(
    camera: StageCamera, aspect: str, who: Placement, mark: Mark, height_m: float
) -> Placed | None:
    """Somebody of that height standing on a mark; None behind the camera."""
    middle = (mark.x, mark.y + height_m / 2, mark.z)
    seen = project(camera, aspect, middle)
    if seen is None:
        return None
    head = project(camera, aspect, (mark.x, mark.y + height_m, mark.z))
    feet = project(camera, aspect, mark.point)
    _, up = half_angles(camera.lens_mm, aspect)
    half = height_m / (4 * up * seen.depth)  # when the head or the feet pass behind the lens
    return Placed(
        entity_id=who.entity.entity_id,
        slug=who.entity.slug,
        mark=mark.name,
        x=round(seen.x, 4),
        top=round(head.y if head else seen.y - half, 4),
        bottom=round(feet.y if feet else seen.y + half, 4),
    )


def placed_in(
    content: StageContent,
    camera: StageCamera,
    aspect: str,
    placements: Sequence[Placement],
    heights: Mapping[UUID, float],
) -> list[Placed]:
    """Everybody of a shot who has a mark here, as this camera sees them, left to right."""
    out = [
        found
        for p in {p.entity.entity_id: p for p in placements}.values()
        if (mark := content.mark(p.mark)) is not None
        and (height := heights.get(p.entity.entity_id)) is not None
        and (found := place(camera, aspect, p, mark, height)) is not None
    ]
    return sorted(out, key=lambda f: (f.x, f.slug))


def on_screen(f: Placed) -> bool:
    return 0 <= f.x <= 1 and f.bottom > 0 and f.top < 1


def framing_of(placed: Sequence[Placed], config: StageConfig) -> Framing:
    """The name of a framing: how much of the nearest body the picture could hold."""
    tall = max((f.bottom - f.top for f in placed if on_screen(f)), default=0.0)
    return next((f for f, most in config.framings.items() if tall <= most), Framing.ECU)


def view_key(
    content: StageContent,
    camera: StageCamera,
    aspect: str,
    placements: Sequence[Placement],
    heights: Mapping[UUID, float],
) -> str:
    """What a view is drawn from: the same key, the same picture."""
    seen = {
        "aspect": aspect,
        "room": content.scenery.room.model_dump(mode="json"),
        "blocks": [
            b.model_dump(mode="json", exclude={"id", "name"}) for b in content.scenery.blocks
        ],
        "camera": [camera.position, camera.target, camera.lens_mm],
        "people": [
            [str(p.entity.entity_id), mark.point, heights.get(p.entity.entity_id), p.facing]
            for p in placements
            if (mark := content.mark(p.mark)) is not None
        ],
    }
    return hashlib.sha256(json.dumps(seen, sort_keys=True).encode()).hexdigest()


def pitch_of(camera: StageCamera) -> int:
    """Degrees; negative looks down, as `CameraSpec.pitch_deg`."""
    f, _, _ = _axes(camera)
    return round(math.degrees(math.asin(max(-1.0, min(1.0, f[1])))))


__all__ = [
    "Seen",
    "framing_of",
    "half_angles",
    "on_screen",
    "pitch_of",
    "place",
    "placed_in",
    "project",
    "view_key",
]
