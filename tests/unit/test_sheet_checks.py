"""ST-14: composition checks of a sheet image (ADR 0008), on synthetic pictures (pure)."""

from __future__ import annotations

from collections.abc import Callable

from studio_core.config import SheetChecksConfig
from studio_core.lab.sheet_checks import Raster, analyse, doubts, duplicates, fit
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


def portrait(brow: float, mouth: tuple[float, float]) -> Raster:
    """A head on a plain background: only the brows' height and the mouth's box change."""
    wide, tall = mouth

    def paint(x: int, y: int) -> tuple[int, int, int]:
        fx, fy = x / W, y / H
        if abs(fx - 0.5) < wide and abs(fy - 0.62) < tall:
            return (130, 50, 45)
        if abs(abs(fx - 0.5) - 0.1) < 0.05 and abs(fy - brow) < 0.015:
            return (90, 60, 40)
        if ((fx - 0.5) / 0.22) ** 2 + ((fy - 0.48) / 0.3) ** 2 < 1:
            return (220, 170, 135)
        return LIGHT

    return picture(paint)


def test_expressions_of_one_face_are_not_copies() -> None:
    """ST-25: the creator's six expressions were each « presque identique » to another."""
    faces = [
        analyse(portrait(brow, mouth), CONFIG).to_json()
        for brow, mouth in (
            (0.37, (0.08, 0.012)),  # neutral
            (0.36, (0.11, 0.035)),  # joy
            (0.40, (0.07, 0.012)),  # anger
            (0.34, (0.04, 0.060)),  # surprise
        )
    ]
    quick = CONFIG.model_copy(update={"duplicate_detail_max": 1.0})
    for i, a in enumerate(faces):
        for b in faces[i + 1 :]:
            assert duplicates(a, b, quick)  # what the colours alone say
            assert not duplicates(a, b, CONFIG)


def test_light_clothes_on_a_light_background_are_one_figure() -> None:
    """A white coat leaves the head and the trousers apart, one above the other."""

    def paint(x: int, y: int) -> tuple[int, int, int]:
        fx, fy = x / W, y / H
        if abs(fx - 0.5) >= 0.12:
            return LIGHT
        if 0.08 <= fy < 0.25 or 0.6 <= fy < 0.92:
            return INK
        return (245, 245, 245) if 0.25 <= fy < 0.6 else LIGHT

    found = analyse(picture(paint), CONFIG)
    assert (found.columns, found.rows, found.suspect) == (1, 2, None)


def test_a_composition_read_before_st25_says_only_what_still_holds() -> None:
    old = {"columns": 1, "rows": 2, "suspect": "several", "duplicate_of": "x"}
    assert doubts(old) == (None, None)
    assert doubts({**old, "columns": 2, "rows": 1}) == ("several", None)
    assert doubts({**old, "columns": 3, "suspect": "grid"}) == ("grid", None)
    assert doubts({**old, "detail": "00"}) == (None, "x")
    assert doubts({}) == (None, None)


def test_near_copies_are_duplicates_and_other_pictures_are_not() -> None:
    figure_one = figure(0.5, 0.1, 0.92, 0.12)
    one = analyse(scene(figure_one), CONFIG).to_json()
    # The same picture compressed again: every pixel moves a little, none by much.
    noise = lambda x, y: (x * 7 + y * 13) % 5 - 2  # noqa: E731
    again = analyse(
        picture(
            lambda x, y: tuple(  # type: ignore[arg-type,return-value]
                c + noise(x, y) for c in (INK if figure_one(x, y) else LIGHT)
            )
        ),
        CONFIG,
    ).to_json()
    other = analyse(scene(figure(0.3, 0.3, 0.7, 0.2)), CONFIG).to_json()
    red = analyse(picture(lambda x, y: (200, 30, 30)), CONFIG).to_json()
    blue = analyse(picture(lambda x, y: (30, 30, 200)), CONFIG).to_json()
    assert duplicates(one, again, CONFIG)
    assert not duplicates(one, other, CONFIG)
    assert not duplicates(red, blue, CONFIG)  # the same grey or not, other colours
    assert not duplicates(one, {}, CONFIG)


def test_a_copy_keeps_the_ratio_in_its_square() -> None:
    assert fit(1024, 1536, 96) == (64, 96)
    assert fit(1920, 1080, 96) == (96, 54)
    assert fit(4, 4000, 96) == (1, 96)
