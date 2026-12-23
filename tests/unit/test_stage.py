"""The stage of a place: its geometry, and what a view shows (tickets M9-01 and M9-02)."""

from __future__ import annotations

import json
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from studio_core.config import load_production_config
from studio_core.ir.base import EntityRef
from studio_core.ir.shot import Framing, Placement
from studio_core.stages.geometry import (
    framing_of,
    on_screen,
    pitch_of,
    placed_in,
    project,
    view_key,
)
from studio_core.stages.model import Block, Mark, Room, Scenery, StageCamera, StageContent

ROOT = Path(__file__).resolve().parents[2]
VIEWS = json.loads((ROOT / "tests/fixtures/stage-views.json").read_text())
CONFIG = load_production_config(ROOT / "config").stage
MIRA, GUS = uuid4(), uuid4()


def camera(**kw: object) -> StageCamera:
    given = {"id": "cam", "name": "Cam", "position": (0, 1.2, 4), "target": (0, 1.2, 0)} | kw
    return StageCamera.model_validate(given)


def who(entity_id: UUID, slug: str, mark: str | None) -> Placement:
    return Placement(entity=EntityRef(entity_id=entity_id, slug=slug), mark=mark)


@pytest.mark.parametrize("case", VIEWS, ids=lambda c: c["name"])
def test_a_point_falls_where_the_browser_draws_it(case: dict[str, object]) -> None:
    """The same cases are read by `apps/web/lib/stage.test.ts`."""
    seen = project(
        camera(**case["camera"]),  # type: ignore[arg-type]
        str(case["aspect"]),
        tuple(case["point"]),  # type: ignore[arg-type]
    )
    if case["seen"] is None:
        assert seen is None
    else:
        assert seen is not None
        assert [seen.x, seen.y, seen.depth] == pytest.approx(case["seen"], abs=1e-4)


def test_everybody_of_a_shot_is_read_left_to_right() -> None:
    content = StageContent(
        marks=[Mark(name="Porte", x=-0.5), Mark(name="Comptoir", x=0.6, z=-0.5)],
        cameras=[camera()],
    )
    people = [who(GUS, "gus", "comptoir"), who(MIRA, "mira", "Porte"), who(uuid4(), "sock", None)]
    heights = {MIRA: 1.45, GUS: 0.87}
    found = placed_in(content, camera(), "9:16", people, heights)
    assert [(p.slug, p.mark) for p in found] == [("mira", "Porte"), ("gus", "Comptoir")]
    assert found[0].x < 0.5 < found[1].x
    assert found[0].bottom > found[0].top  # the feet are below the head
    assert all(on_screen(p) for p in found)
    # Seen from the other side of the room, they change sides.
    behind = camera(position=(0, 1.2, -6), target=(0, 1.2, 0))
    assert [p.slug for p in placed_in(content, behind, "9:16", people, heights)] == ["gus", "mira"]


@pytest.mark.parametrize(
    ("away", "framing"),
    [
        (2.5, Framing.WS),
        (1.5, Framing.MWS),
        (1.0, Framing.MS),
        (0.6, Framing.MCU),
        (0.35, Framing.CU),
        (0.2, Framing.ECU),
    ],
)
def test_a_framing_is_how_much_of_a_body_the_picture_holds(away: float, framing: Framing) -> None:
    content = StageContent(marks=[Mark(name="Ici")])
    seen = camera(position=(0, 0.8, away), target=(0, 0.8, 0), lens_mm=50)
    placed = placed_in(content, seen, "9:16", [who(MIRA, "mira", "Ici")], {MIRA: 1.45})
    assert framing_of(placed, CONFIG) == framing


def test_a_camera_that_looks_down_has_a_negative_pitch() -> None:
    assert pitch_of(camera(position=(0, 3, 3), target=(0, 0, 0))) == -45
    assert pitch_of(camera(position=(0, 0, 3), target=(0, 3, 0))) == 45
    assert pitch_of(camera(position=(0, 3, 0), target=(0, 0, 0))) == -90


def test_a_view_has_the_key_of_what_it_is_drawn_from() -> None:
    content = StageContent(marks=[Mark(name="Porte", x=-1), Mark(name="Comptoir", x=1)])
    people = [who(MIRA, "mira", "Porte")]
    key = view_key(content, camera(), "9:16", people, {MIRA: 1.45})
    assert key == view_key(content, camera(name="Autre"), "9:16", people, {MIRA: 1.45})
    # A name draws nothing, and a mark nobody of the shot stands on may move.
    table = Block(id="table", name="Table")
    furnished = content.model_copy(update={"scenery": Scenery(blocks=[table])})
    named = Scenery(blocks=[table.model_copy(update={"name": "Établi"})])
    assert view_key(furnished, camera(), "9:16", people, {}) == view_key(
        furnished.model_copy(update={"scenery": named}), camera(), "9:16", people, {}
    )
    moved = content.model_copy(update={"marks": [content.marks[0], Mark(name="Comptoir", x=2)]})
    assert key == view_key(moved, camera(), "9:16", people, {MIRA: 1.45})
    block = Scenery(blocks=[Block(id="table", name="Table")])
    for other in (
        view_key(content.model_copy(update={"scenery": block}), camera(), "9:16", people, {}),
        view_key(content, camera(lens_mm=50), "9:16", people, {MIRA: 1.45}),
        view_key(content, camera(), "9:16", [who(MIRA, "mira", "Comptoir")], {MIRA: 1.45}),
        view_key(content, camera(), "9:16", people, {MIRA: 1.6}),
    ):
        assert other != key


@pytest.mark.parametrize(
    "given",
    [
        {"marks": [{"name": "Porte"}, {"name": "porte"}]},
        {"scenery": {"blocks": [{"id": "a", "name": "A"}, {"id": "a", "name": "B"}]}},
        {"cameras": [{"id": "c", "name": "C", "position": [0, 1, 0], "target": [0, 1, 0]}]},
        {"scenery": {"room": {"width": 0}}},
        {"marks": [{"name": "  "}]},
        {"marks": [{"name": "Loin", "x": float("nan")}]},
        {"lights": []},
    ],
)
def test_a_stage_that_means_nothing_is_refused(given: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        StageContent.model_validate(given)


def test_an_empty_stage_is_a_room() -> None:
    empty = StageContent.model_validate({"scenery": {}, "marks": [], "cameras": []})
    assert empty.scenery.room == Room()
    assert empty.mark("Porte") is None and empty.camera(None) is None
