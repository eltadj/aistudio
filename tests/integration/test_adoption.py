"""M7-03, API side: what the studio read in a take, and a video of the Lab adopted as a take of
a clip (docs/plan.md 13, 16 and 17.5)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

import pytest

from scripts.fake_showrunner import judge_clip
from studio_core.db import models
from tests.conductor import make_generation
from tests.integration.test_episode_compiler import studio as studio
from tests.integration.test_episodes_api import AGENT, Desk, key
from tests.integration.test_episodes_api import desk as desk

pytestmark = pytest.mark.integration


async def film(
    desk: Desk, exploration_id: str, *, seconds: int, ratio: str = "9:16", prompt: str = "Gus rit"
) -> dict[str, Any]:
    """A video made in the Lab, to the end."""
    spec = {
        "media": "video",
        "operator": "generate",
        "backend_id": "fake.video",
        "prompt": prompt,
        "params": {"duration": seconds, "ratio": ratio},
    }
    made: dict[str, Any] = await desk.ok(
        "POST", "/generations", exploration_id=exploration_id, spec_draft=spec, confirm_usd=5
    )
    await make_generation(desk.deps, UUID(made["id"]))
    return made


async def test_what_the_studio_read_is_on_the_time_of_the_clip(desk: Desk) -> None:
    desk.llm.on(
        purpose="production.judge_clip",
        respond=lambda call: judge_clip(
            call,
            lambda depth, question: (
                ("Gus a trois mains.", "Gus has two hands.", [2])
                if "free of visible faults" in question
                else None
            ),
        ),
    )
    await desk.to_clips()
    await desk.launch("clips")
    await desk.play()
    [clip, *_] = (await desk.ok("GET", "/episodes/{id}/clips"))["clips"]
    [take] = clip["takes"]
    gus = desk.studio.refs["gus"].entity_id
    async with desk.deps.db.session() as s:  # as the GPU service measures it, when there is one
        s.add(
            models.QcCheck(
                take_id=UUID(take["id"]),
                check_type="identity",
                entity_id=gus,
                score=0.7,
                passed=False,
                details={"curve": [[0.5, 0.92], [1.0, 0.9], [1.5, 0.48]]},
            )
        )
    read = await desk.ok("GET", f"/takes/{take['id']}/reading")
    assert [w["shot"] for w in read["shots"]] == clip["unit"]["shots"]
    assert read["shots"][0]["start_s"] == 0 and read["shots"][-1]["end_s"] > 1
    [likeness] = read["likeness"]
    assert likeness["entity"]["id"] == str(gus) and likeness["mean"] == pytest.approx(0.7)
    assert [p["value"] for p in likeness["curve"]] == [0.92, 0.9, 0.48]
    assert 0 < read["drift_below"] < 1
    of = {(c["kind"], c["code"]): c for c in read["looked_at"]}
    assert of["duration", "DURATION_MISMATCH"]["right"] is True
    fault = of["judge", "ARTIFACT"]
    assert (fault["right"], fault["seen"]) == (False, "Gus a trois mains.")
    assert "free of visible faults" in fault["question"]
    assert of["judge", "MISSING_ENTITY"]["right"] is True
    assert of["judge", "MISSING_ENTITY"]["seen"] is None


async def test_a_video_of_the_lab_becomes_a_take(desk: Desk) -> None:
    desk.llm.on(purpose="production.judge_clip", respond=judge_clip)
    await desk.to_clips()
    clips = (await desk.ok("GET", "/episodes/{id}/clips"))["clips"]
    unit = clips[0]["unit"]
    board = await desk.ok("GET", "/episodes/{id}/storyboard")
    shot = next(s for s in board["shots"] if s["key"] == unit["shots"][0])

    # From the shot to the Lab: two tries there, one of them too long.
    scene = await desk.ok("POST", f"/shots/{shot['id']}/lab")
    assert scene["brief"]["shot_id"] == shot["id"]
    elsewhere = await desk.ok(
        "POST", f"/universes/{desk.studio.universe_id}/explorations", kind="free", title="Essais"
    )
    length = unit["duration_s"]
    other = await film(desk, elsewhere["id"], seconds=length, prompt="Gus dort")
    long = await film(desk, scene["id"], seconds=length + 3)
    wide = await film(desk, elsewhere["id"], seconds=length, ratio="16:9")
    good = await film(desk, scene["id"], seconds=length, prompt="Gus rit dans la laverie")

    path = f"/generation-units/{unit['id']}/lab-videos"
    offer = await desk.ok("GET", path)
    assert (offer["aspect"], offer["duration_s"]) == ("9:16", length)
    assert [(v["generation_id"], v["misfit"], v["from_here"]) for v in offer["videos"]] == [
        (good["id"], None, True),
        (other["id"], None, False),
        (long["id"], "length", True),
        (wide["id"], "shape", False),
    ]
    assert offer["videos"][0]["prompt"] == "Gus rit dans la laverie"
    assert offer["videos"][0]["exploration"] == {"id": scene["id"], "title": scene["title"]}
    assert offer["estimated_usd"] > 0  # only its checks

    body = {"unit_id": unit["id"], "generation_id": good["id"]}
    price = {"confirm_usd": offer["estimated_usd"]}
    r = await desk.api.request("POST", "/takes/adopt", json=body, headers={**key(), **AGENT})
    assert r.status_code == 403
    for bad in (long, wide):
        r = await desk.call("POST", "/takes/adopt", **{**body, "generation_id": bad["id"]}, **price)
        assert (r.status_code, r.json()["field"]) == (422, "generation_id")

    headers = key()
    r = await desk.api.request("POST", "/takes/adopt", json={**body, **price}, headers=headers)
    assert r.status_code == 202, r.text
    take = r.json()
    assert (take["operator"], take["status"], take["current"]) == ("adopt", "stored", True)
    assert take["adopted_from"] == {"id": scene["id"], "title": scene["title"]}
    again = await desk.api.request("POST", "/takes/adopt", json={**body, **price}, headers=headers)
    assert again.json()["id"] == take["id"]
    r = await desk.call("POST", "/takes/adopt", **body, **price)  # one video, one take
    assert r.status_code == 404
    r = await desk.call(
        "POST", "/takes/adopt", unit_id=unit["id"], generation_id=other["id"], **price
    )
    assert r.status_code == 409  # one version at a time
    assert (await desk.ok("GET", "/episodes/{id}"))["doing"] == "clips"

    # It is read like any clip, and nothing was filmed for it.
    filmed = len(desk.studio.lab.video.submitted)
    await desk.play()
    assert len(desk.studio.lab.video.submitted) == filmed
    take = await desk.ok("GET", f"/takes/{take['id']}")
    assert (take["status"], take["checked"]) == ("needs_review", True)
    assert take["confidence"] > 0.9 and take["clip"]["kind"] == "video"
    assert len(desk.llm.calls_for("production.judge_clip")) == 1

    # Its request and its references are those of the Lab, with the exploration they come from.
    generation = await desk.ok("GET", f"/generations/{take['generation_id']}")
    assert generation["exploration_id"] == scene["id"] and generation["request_hash"]
    assert generation["episode_id"] is None

    kept = {"item_type": "take", "item_id": take["id"], "verdict": "accept"}
    assert (await desk.ok("POST", "/reviews", **kept))["status"] == "accepted"
    now = await desk.ok("GET", "/episodes/{id}/clips")
    assert now["clips"][0]["unit"]["status"] == "approved"
    # Setting the video aside in the Lab takes nothing from the episode.
    async with desk.deps.db.session() as s:
        found = await s.get_one(models.Take, UUID(take["id"]))
        assert found.clip_asset_id == UUID(take["clip"]["id"])
