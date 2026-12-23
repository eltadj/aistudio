"""The stage of a place, from an empty room to people on their marks (ticket M9-01, docs/plan.md
17.12)."""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from tests.integration.test_episode_compiler import studio as studio
from tests.integration.test_episodes_api import AGENT, Desk, shot_list
from tests.integration.test_episodes_api import desk as desk

pytestmark = pytest.mark.integration

ROOM = {"width": 6, "depth": 4, "height": 2.8, "walls": True}
DRYER = {"id": "sechoir", "name": "Séchoir", "x": -1.2, "z": -1.5, "width": 0.7, "height": 1.8}
MARKS = [{"name": "Bac", "x": 0.6, "z": 0.2}, {"name": "Porte", "x": -1.5, "z": -1}]
CAMERA = {"position": [0, 1.4, 3], "target": [0, 0.9, 0], "lens_mm": 35}


async def built(desk: Desk, **content: Any) -> dict[str, Any]:
    """The stage of the laundromat, as a person builds it."""
    place = desk.studio.refs["laundromat"].entity_id
    made = await desk.ok("POST", f"/entities/{place}/stage")
    stage = made["stage"]["id"]
    body = {"scenery": {"room": ROOM, "blocks": [DRYER]}, "marks": MARKS, "cameras": []}
    view: dict[str, Any] = await desk.ok("PUT", f"/stages/{stage}", **(body | content))
    return view


async def test_marks_and_cameras_are_saved_and_read_again(desk: Desk) -> None:
    place = desk.studio.refs["laundromat"].entity_id
    empty = await desk.ok("GET", f"/entities/{place}/stage")
    assert empty["stage"] is None and empty["shots"] == []
    assert {b["slug"]: b["kind"] for b in empty["bodies"]} == {
        "mira": "character",
        "gus": "creature",
    }
    r = await desk.call("GET", f"/entities/{desk.studio.refs['mira'].entity_id}/stage")
    assert r.status_code == 422 and "lieu" in r.json()["detail"]

    made = await desk.ok("POST", f"/entities/{place}/stage")
    assert made["stage"]["scenery"]["room"] == {"width": 8, "depth": 6, "height": 3, "walls": True}
    again = await desk.ok("POST", f"/entities/{place}/stage")
    assert again["stage"]["id"] == made["stage"]["id"]

    camera = {"id": "large", "name": "Vue large", **CAMERA}
    saved = await built(desk, cameras=[camera])
    read = await desk.ok("GET", f"/stages/{saved['stage']['id']}")
    assert read == saved
    stage = read["stage"]
    assert [(m["name"], m["x"], m["z"]) for m in stage["marks"]] == [
        ("Bac", 0.6, 0.2),
        ("Porte", -1.5, -1),
    ]
    assert stage["scenery"]["blocks"][0]["name"] == "Séchoir"
    [kept] = stage["cameras"]
    assert (kept["position"], kept["target"], kept["lens_mm"]) == ([0, 1.4, 3], [0, 0.9, 0], 35)
    assert kept["shot_id"] is None and kept["plate"] is None

    # A mark named twice, a camera for a shot that is not here: nothing is written.
    path = f"/stages/{stage['id']}"
    twice = [MARKS[0], {**MARKS[1], "name": "bac"}]
    r = await desk.call("PUT", path, scenery=stage["scenery"], marks=twice, cameras=[])
    assert r.status_code == 422
    other = [{**camera, "shot_id": str(uuid.uuid4())}]
    r = await desk.call("PUT", path, scenery=stage["scenery"], marks=MARKS, cameras=other)
    assert r.status_code == 422
    assert (await desk.ok("GET", path)) == saved
    r = await desk.api.put(path, json={"marks": []}, headers=AGENT)
    assert r.status_code == 403  # a stage is a person's to arrange


async def test_claude_knows_the_marks_and_puts_people_on_them(desk: Desk) -> None:
    await built(desk)

    def on_marks(call: Any) -> dict[str, Any]:
        made = shot_list(call)
        made["shots"][1]["placements"][0]["mark"] = "Porte"
        return made

    desk.llm.responders.pop()  # the shot list of `Desk`, on no mark
    desk.llm.on(purpose="production.lower_story", respond=on_marks)
    await desk.to_storyboard()
    [asked] = desk.llm.calls_for("production.lower_story")
    assert "Marks of the set: Bac, Porte" in asked.prompt

    place = desk.studio.refs["laundromat"].entity_id
    first, _ = (await desk.ok("GET", f"/entities/{place}/stage"))["shots"]
    assert (first["episode_number"], first["ordinal"], first["aspect"]) == (13, 1, "9:16")
    assert first["editable"] is True and first["view"] is None
    # A person says where Gus stands.
    [gus] = first["figures"]
    assert (gus["name"], gus["mark"], gus["facing"]) == ("Gus", None, "camera")
    path = f"/shots/{first['id']}"
    r = await desk.call("PATCH", path, marks={gus["entity_id"]: "Comptoir"})
    assert r.status_code == 422 and "Comptoir" in r.json()["detail"]
    await desk.ok("PATCH", path, marks={gus["entity_id"]: "bac"})
    first = (await desk.ok("GET", f"/entities/{place}/stage"))["shots"][0]
    assert first["figures"][0]["mark"] == "Bac"
    await desk.ok("PATCH", path, marks={gus["entity_id"]: None})
    first = (await desk.ok("GET", f"/entities/{place}/stage"))["shots"][0]
    assert first["figures"][0]["mark"] is None
