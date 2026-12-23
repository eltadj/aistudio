"""The view of a camera of the stage, given to a shot: its image is drawn on it (ticket M9-02,
docs/plan.md 17.12)."""

from __future__ import annotations

import hashlib
import uuid
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from studio_core.db import models
from studio_core.media.synth import solid_png
from tests.integration.test_episode_compiler import studio as studio
from tests.integration.test_episodes_api import Desk
from tests.integration.test_episodes_api import desk as desk
from tests.integration.test_stages import CAMERA, DRYER, MARKS, built

pytestmark = pytest.mark.integration


async def upload(desk: Desk, width: int = 72, height: int = 128) -> str:
    """What the page draws, sent to storage as the browser does."""
    data = solid_png(width, height, (128, 128, 128))
    digest = hashlib.sha256(data).hexdigest()
    ticket = await desk.ok(
        "POST", "/assets/uploads", sha256=digest, mime="image/png", bytes=len(data), kind="image"
    )
    if ticket["asset"] is not None:
        return str(ticket["asset"]["id"])
    sent = ticket["upload"]
    async with httpx.AsyncClient() as storage:
        put = await storage.put(sent["url"], content=data, headers=sent["headers"])
    assert put.status_code == 200, put.text
    done = await desk.ok("POST", f"/assets/uploads/{ticket['upload_id']}/complete")
    return str(done["asset"]["id"])


async def test_the_view_given_to_a_shot_is_what_its_image_is_drawn_on(desk: Desk) -> None:
    await desk.to_storyboard()
    view = await built(desk)
    stage, [first, _] = view["stage"], view["shots"]
    gus = first["figures"][0]["entity_id"]
    await desk.ok("PATCH", f"/shots/{first['id']}", marks={gus: "Bac"})
    before = (await desk.ok("GET", "/episodes/{id}/storyboard"))["shots"]

    camera = {"id": first["key"], "name": "Plan 1", "shot_id": first["id"], **CAMERA}
    path = f"/stages/{stage['id']}"
    content = {k: stage[k] for k in ("scenery", "marks")}
    view = await desk.ok("PUT", path, **content, cameras=[camera])
    assert view["shots"][0]["view"] is None  # placing a camera changes nothing to the shot
    assert (await desk.ok("GET", "/episodes/{id}/storyboard"))["shots"] == before

    r = await desk.call(
        "POST", f"{path}/plates", camera_id=first["key"], asset_id=await upload(desk, 128, 72)
    )
    assert r.status_code == 422 and "9:16" in r.json()["detail"]
    plate = await upload(desk)
    view = await desk.ok("POST", f"{path}/plates", camera_id=first["key"], asset_id=plate)
    given = view["shots"][0]
    assert given["view"] == {"camera_id": first["key"], "asset_id": plate, "fresh": True}
    # The shot takes the camera's lens, its height and its framing.
    assert (given["framing"], given["lens_mm"], given["pitch_deg"]) == ("wide", 35, -9)
    [kept] = view["stage"]["cameras"]
    assert [(p["slug"], p["mark"]) for p in kept["plate"]["placed"]] == [("gus", "Bac")]

    board = (await desk.ok("GET", "/episodes/{id}/storyboard"))["shots"]
    assert board[0]["shot"]["camera"]["stage_camera_id"] == first["key"]
    sent = {r["asset"]["id"]: r["reference"]["item"] for r in board[0]["references"]}
    assert sent[plate]["role"] == "location_plate"
    assert board[1] == before[1]  # the other shot is not touched

    await desk.launch("storyboard")
    await desk.play()
    asked = [g for g in await _generations(desk, "storyboard") if g.shot_id == _id(first["id"])]
    [drawn] = asked
    tags = [r["item"]["asset_id"] for r in drawn.spec["references"]]
    at = tags.index(plate)
    assert f"@Image{at + 1} is a grey mock-up of this very frame" in drawn.spec["prompt"]
    # The clip is composed on the image drawn, no longer on the grey view.
    await desk.gate("animatic")
    await desk.play()
    unit = (await desk.ok("GET", "/episodes/{id}/clips"))["clips"][0]["unit"]
    ids = [r["asset"]["id"] for r in unit["references"]]
    image = (await desk.ok("GET", "/episodes/{id}/storyboard"))["shots"][0]["image"]["id"]
    assert image in ids and plate not in ids

    # A mark and a machine change name: Gus stands where he stood, and nothing is made again.
    named = [{**MARKS[0], "name": "Grand bac"}, MARKS[1]]
    scenery = {**content["scenery"], "blocks": [{**DRYER, "name": "Sèche-linge"}]}
    view = await desk.ok(
        "PUT", path, scenery=scenery, marks=named, cameras=view["stage"]["cameras"]
    )
    assert view["shots"][0]["figures"][0]["mark"] == "Grand bac"
    assert view["shots"][0]["view"]["fresh"] is True
    [kept] = view["stage"]["cameras"]
    assert [p["mark"] for p in kept["plate"]["placed"]] == ["Grand bac"]
    assert (await desk.ok("GET", "/episodes/{id}/storyboard"))["shots"][0]["fresh"] is True
    content["marks"] = named

    # The dryer moves: the shot keeps the view it was given, and the screen says it.
    moved = {**content["scenery"], "blocks": [{**DRYER, "x": 1}]}
    view = await desk.ok(
        "PUT", path, scenery=moved, marks=content["marks"], cameras=view["stage"]["cameras"]
    )
    assert view["shots"][0]["view"]["fresh"] is False
    assert view["shots"][0]["view"]["asset_id"] == plate


async def test_a_shot_leaves_the_camera_of_the_stage(desk: Desk) -> None:
    await desk.to_storyboard()
    view = await built(desk)
    stage, first = view["stage"], view["shots"][0]
    path = f"/stages/{stage['id']}"
    content = {k: stage[k] for k in ("scenery", "marks")}
    camera = {"id": first["key"], "name": "Plan 1", "shot_id": first["id"], **CAMERA}

    async def give() -> dict[str, Any]:
        await desk.ok("PUT", path, **content, cameras=[camera])
        plate = await upload(desk)
        found = await desk.ok("POST", f"{path}/plates", camera_id=first["key"], asset_id=plate)
        shot: dict[str, Any] = found["shots"][0]
        assert shot["view"] is not None
        return shot

    async def shown() -> Any:
        return (await desk.ok("GET", path))["shots"][0]["view"]

    await give()
    # What the camera does not decide may change; its framing may not.
    await desk.ok("PATCH", f"/shots/{first['id']}", move="push_in", description="Gus waits.")
    assert await shown() is not None
    await desk.ok("PATCH", f"/shots/{first['id']}", framing="close_up")
    assert await shown() is None

    given = await give()  # the same camera again
    assert given["framing"] == "close_up"  # nobody stands on a mark: the framing is the shot's
    await desk.ok("PUT", path, **content, cameras=[])
    assert await shown() is None
    board = (await desk.ok("GET", "/episodes/{id}/storyboard"))["shots"]
    assert board[0]["shot"]["camera"]["stage_camera_id"] is None
    assert board[0]["shot"]["camera"]["lens_mm"] == 35


def _id(value: str) -> uuid.UUID:
    return uuid.UUID(value)


async def _generations(desk: Desk, kind: str) -> list[models.Generation]:
    g = models.Generation
    async with desk.studio.db.session() as s:
        return list(
            await s.scalars(
                select(g).where(g.episode_id == uuid.UUID(desk.id), g.sheet["set"].astext == kind)
            )
        )
