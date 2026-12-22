"""Composition checks of a sheet image (ADR 0008, ticket ST-14).

A sheet cell is one picture of one character. Before a person gives an image a cell, the studio
says when it looks like something else: several silhouettes side by side, a grid of panels (an
old sheet made in one call), or a near copy of another image of the same exploration. These are
warnings shown next to the image; the person decides.

The reading is done on a small RGB copy made by FFmpeg (`MediaTools.raster`), here in pure
Python: the background is the median grey of the border; a column (a row) is drawn when enough
of it differs from the background; drawn runs separated by an empty band, each wide enough and
tall enough, are separate subjects. Subjects one above the other in a single column are one
figure whose light clothes merge with the background: only subjects side by side are several.
Duplicates compare an 8x8 colour copy, then a 32x32 grey copy, since the colours alone cannot
tell two expressions of the same face apart (ST-25).
Thresholds: `sheet_checks` in config/lab_presets.yaml.
"""

from __future__ import annotations

import statistics
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

from studio_core.config import SheetChecksConfig

Suspicion = Literal["grid", "several"]
DETAIL_SIDE = 32


@dataclass(frozen=True)
class Raster:
    """An RGB picture, row by row, 3 bytes a pixel."""

    width: int
    height: int
    rgb: bytes

    def __post_init__(self) -> None:
        if self.width < 1 or self.height < 1 or len(self.rgb) != self.width * self.height * 3:
            raise ValueError(f"{len(self.rgb)} bytes is not an RGB {self.width}x{self.height}")

    def grey(self) -> list[int]:
        """Luma (BT.601), one value a pixel."""
        b = self.rgb
        return [(299 * b[i] + 587 * b[i + 1] + 114 * b[i + 2]) // 1000 for i in range(0, len(b), 3)]


@dataclass(frozen=True)
class Composition:
    columns: int  # separate subjects across
    rows: int  # separate subjects down
    colour: str  # 8x8 RGB copy, hex
    detail: str = ""  # 32x32 grey copy, hex

    @property
    def suspect(self) -> Suspicion | None:
        if self.columns > 1 and self.rows > 1:
            return "grid"
        if self.columns > 1:
            return "several"
        return None

    def to_json(self) -> dict[str, Any]:
        return {
            "columns": self.columns,
            "rows": self.rows,
            "suspect": self.suspect,
            "colour": self.colour,
            "detail": self.detail,
        }


def fit(width: int, height: int, side: int) -> tuple[int, int]:
    """The size of a copy fitted in a `side` square (never 0)."""
    scale = side / max(width, height)
    return max(1, round(width * scale)), max(1, round(height * scale))


def _box(values: Sequence[int], width: int, height: int, cols: int, rows: int) -> list[float]:
    """Mean of each cell of a cols x rows grid laid over a width x height plane."""
    out = []
    for r in range(rows):
        y0, y1 = r * height // rows, max(r * height // rows + 1, (r + 1) * height // rows)
        for c in range(cols):
            x0, x1 = c * width // cols, max(c * width // cols + 1, (c + 1) * width // cols)
            cell = [values[y * width + x] for y in range(y0, y1) for x in range(x0, x1)]
            out.append(sum(cell) / len(cell))
    return out


def colour_copy(raster: Raster) -> str:
    """The picture as 8x8 mean colours, hex."""
    planes = [list(raster.rgb[k::3]) for k in range(3)]
    means = [_box(p, raster.width, raster.height, 8, 8) for p in planes]
    return bytes(round(means[k][i]) for i in range(64) for k in range(3)).hex()


def _subjects(drawn: list[list[bool]], length: int, across: int, config: SheetChecksConfig) -> int:
    """Separate subjects along one axis. `drawn[i]` is line i (a column or a row) of `across`
    pixels: a run of drawn lines, with gaps narrower than `gap_min` merged, counts when it is
    `run_min` wide and its drawing spans `extent_min` of the other axis."""
    occupied = [sum(line) > config.occupied_min * across for line in drawn]
    runs: list[tuple[int, int]] = []
    start: int | None = None
    for i, on in enumerate([*occupied, False]):
        if on and start is None:
            start = i
        elif not on and start is not None:
            runs.append((start, i))
            start = None
    merged: list[tuple[int, int]] = []
    for run in runs:
        if merged and run[0] - merged[-1][1] < config.gap_min * length:
            merged[-1] = (merged[-1][0], run[1])
        else:
            merged.append(run)
    count = 0
    for a, b in merged:
        if b - a < config.run_min * length:
            continue
        hits = [j for j in range(across) if any(drawn[i][j] for i in range(a, b))]
        if hits and hits[-1] - hits[0] + 1 >= config.extent_min * across:
            count += 1
    return count


def analyse(raster: Raster, config: SheetChecksConfig) -> Composition:
    w, h = raster.width, raster.height
    grey = raster.grey()
    border = grey[:w] + grey[-w:] + [grey[y * w] for y in range(h)]
    border += [grey[y * w + w - 1] for y in range(h)]
    background = statistics.median(border)
    mask = [abs(v - background) > config.background_delta for v in grey]
    columns = [[mask[y * w + x] for y in range(h)] for x in range(w)]
    rows = [[mask[y * w + x] for x in range(w)] for y in range(h)]
    return Composition(
        columns=_subjects(columns, w, h, config),
        rows=_subjects(rows, h, w, config),
        colour=colour_copy(raster),
        detail=bytes(round(v) for v in _box(grey, w, h, DETAIL_SIDE, DETAIL_SIDE)).hex(),
    )


def duplicates(a: dict[str, Any], b: dict[str, Any], config: SheetChecksConfig) -> bool:
    """Two stored compositions (`generation_outputs.scores["composition"]`) of near copies."""
    try:
        ca, cb = bytes.fromhex(a["colour"]), bytes.fromhex(b["colour"])
        da, db = bytes.fromhex(a["detail"]), bytes.fromhex(b["detail"])
    except (KeyError, TypeError, ValueError):
        return False
    if len(ca) != len(cb) or not ca:
        return False
    if sum(abs(x - y) for x, y in zip(ca, cb, strict=True)) / len(ca) > config.duplicate_colour_max:
        return False
    if len(da) != len(db) or not da:
        return False
    moved = sum(abs(x - y) > config.duplicate_detail_delta for x, y in zip(da, db, strict=True))
    return moved / len(da) <= config.duplicate_detail_max


def doubts(found: dict[str, Any]) -> tuple[Suspicion | None, str | None]:
    """What a stored composition leaves in doubt: its suspicion, and the image it copies.

    A composition read before ST-25 (no `detail`) was too quick to see copies between images of
    one character, and several figures in light clothes: only what still holds is said."""
    suspect = found.get("suspect")
    if suspect == "several" and int(found.get("columns") or 0) < 2:
        suspect = None
    copied = found.get("duplicate_of") if found.get("detail") else None
    return (suspect if suspect in ("grid", "several") else None), copied
