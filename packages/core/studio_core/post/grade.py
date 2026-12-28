"""The colours of a piece, as one matrix (ADR 0026, TM-06).

Five settings make a 3 x 4 matrix on the red, green and blue of the image, from 0 to 1: the
renderer gives it to FFmpeg, the browser to an SVG filter (`apps/web/lib/grade.ts`), and both show
the same colours. Both read `tests/fixtures/film-edit.json`.
"""

from __future__ import annotations

from studio_core.ir.edit import Grade

BALANCE = 0.2  # how much red and blue (or green) a setting pushed to its end adds
LUMA = (0.2126, 0.7152, 0.0722)  # BT.709

Matrix = tuple[tuple[float, float, float, float], ...]


def matrix(grade: Grade) -> Matrix:
    """Exposure and balance, then contrast around the middle grey, then saturation."""
    exposure = 2**grade.exposure
    gains = (
        exposure * (1 + BALANCE * grade.warmth),
        exposure * (1 - BALANCE * grade.tint),
        exposure * (1 - BALANCE * grade.warmth),
    )
    contrast = 2**grade.contrast
    offset = 0.5 * (1 - contrast)
    kept = 1 + grade.saturation
    rows = []
    for row in range(3):
        weights = [
            (LUMA[column] * (1 - kept) + (kept if row == column else 0)) for column in range(3)
        ]
        # The offset is the same for the three: whatever the saturation, it stays as it is.
        r, g, b = (w * contrast * gain for w, gain in zip(weights, gains, strict=True))
        rows.append((r, g, b, offset))
    return tuple(rows)


def filters(grade: Grade) -> list[str]:
    """The FFmpeg filters, on images already in the BT.709 of the film; none: as filmed."""
    if grade == Grade():
        return []
    names = ("r", "g", "b")
    values = [
        f"{name}{column}={value:.6f}"
        for name, row in zip(names, matrix(grade), strict=True)
        for column, value in zip("rgba", row, strict=True)
    ]
    return [
        "scale=in_color_matrix=bt709:in_range=tv",
        "format=rgba",
        f"colorchannelmixer={':'.join(values)}",
        "scale=out_color_matrix=bt709:out_range=tv",
        "format=yuv420p",
    ]


__all__ = ["BALANCE", "LUMA", "Matrix", "filters", "matrix"]
