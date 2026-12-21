"""ST-14: composition checks of a sheet image (ADR 0008), on synthetic pictures (pure)."""

from __future__ import annotations

from collections.abc import Callable

from studio_core.config import SheetChecksConfig
from studio_core.lab.sheet_checks import Raster, analyse, duplicates, fit
from studio_core.media.fingerprint import band_cells, grey

CONFIG = SheetChecksConfig()
W = H = 96
LIGHT, INK = (235, 235, 230), (40, 50, 70)

Paint = Callable[[int, int], tuple[int, int, int]]


def picture(paint: Paint, width: int = W, height: int = H) -> Raster:
    return Raster(
        width, height, bytes(c for y in range(height) for x in range(width) for c in paint(x, y))
    )


def figure(cx: float, top: float, bottom: float, half: float) -> Callable[[int, int], bool]:
    """A standing silhouette: a head and a body, in fractions of the picture."""

    def inside(x: int, y: int) -> bool:
        fx, fy = x / W, y / H
        head = (fx - cx) ** 2 + (fy - top - 0.07) ** 2 < 0.06**2
        body = abs(fx - cx) < half and top + 0.13 <= fy <= bottom
        return head or body

    return inside


def scene(*shapes: Callable[[int, int], bool]) -> Raster:
    return picture(lambda x, y: INK if any(s(x, y) for s in shapes) else LIGHT)


def test_one_character_on_a_plain_background_is_one_subject() -> None:
    found = analyse(scene(figure(0.5, 0.1, 0.92, 0.12)), CONFIG)
    assert (found.columns, found.rows, found.suspect) == (1, 1, None)


def test_two_characters_side_by_side_are_several() -> None:
    found = analyse(scene(figure(0.27, 0.1, 0.9, 0.09), figure(0.73, 0.1, 0.9, 0.09)), CONFIG)
    assert (found.columns, found.rows, found.suspect) == (2, 1, "several")


def test_a_grid_of_panels_is_a_grid() -> None:
    shapes = [
        figure(cx, top, top + 0.36, 0.05) for cx in (1 / 6, 0.5, 5 / 6) for top in (0.04, 0.54)
    ]
    found = analyse(scene(*shapes), CONFIG)
    assert (found.columns, found.rows, found.suspect) == (3, 2, "grid")


def test_a_fake_picture_with_its_band_is_not_suspect() -> None:
    """The fakes are one colour with a band of greys at the bottom: never several subjects."""
    cells = band_cells(W, H)
    band = [0, 3, 15, 7, 1, 9, 0, 15]

    def paint(x: int, y: int) -> tuple[int, int, int]:
        for value, (cx, cy, cw, ch) in zip(band, cells, strict=True):
            if cx <= x < cx + cw and cy <= y < cy + ch:
                return grey(value)
        return (120, 128, 136)

    assert analyse(picture(paint), CONFIG).suspect is None
    assert analyse(picture(lambda x, y: (200, 30, 30)), CONFIG).suspect is None


def test_near_copies_are_duplicates_and_other_pictures_are_not() -> None:
    one = analyse(scene(figure(0.5, 0.1, 0.92, 0.12)), CONFIG).to_json()
    shifted = analyse(scene(figure(0.51, 0.1, 0.92, 0.12)), CONFIG).to_json()
    other = analyse(scene(figure(0.3, 0.3, 0.7, 0.2)), CONFIG).to_json()
    red = analyse(picture(lambda x, y: (200, 30, 30)), CONFIG).to_json()
    blue = analyse(picture(lambda x, y: (30, 30, 200)), CONFIG).to_json()
    assert duplicates(one, shifted, CONFIG)
    assert not duplicates(one, other, CONFIG)
    assert not duplicates(red, blue, CONFIG)  # same (flat) dHash, other colours
    assert not duplicates(one, {}, CONFIG)


def test_a_copy_keeps_the_ratio_in_its_square() -> None:
    assert fit(1024, 1536, 96) == (64, 96)
    assert fit(1920, 1080, 96) == (96, 54)
    assert fit(4, 4000, 96) == (1, 96)
