"""M6-07, API side: what the studio found in a clip, the ways to repair it with their price,
and the repair a person launches (docs/plan.md 15 and 16)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select

from scripts.fake_showrunner import judge_clip
from studio_core.db import models
from tests.integration.test_episode_compiler import studio as studio
from tests.integration.test_episodes_api import AGENT, Desk, key
from tests.integration.test_episodes_api import desk as desk

pytestmark = pytest.mark.integration


def faulty(depth: int, question: str) -> tuple[str, str, list[int]] | None:
    """The first clip has a fault; its repair has none."""
    if depth == 0 and "free of visible faults" in question:
        return ("Une troisième main apparaît.", "Every character has two hands.", [2])
    return None


async def test_a_defect_is_shown_priced_and_repaired(desk: Desk) -> None:
    desk.llm.on(purpose="production.judge_clip", respond=lambda call: judge_clip(call, faulty))
    await desk.to_clips()
    await desk.launch("clips")
    now = await desk.play()
    assert (now["waits"], now["done"]) == ("takes", 0)
    [clip, *_] = (await desk.ok("GET", "/episodes/{id}/clips"))["clips"]
    [take] = clip["takes"]
    assert (take["status"], take["checked"], take["unseen"]) == ("needs_review", True, [])
    assert 0 < take["confidence"] < 0.4 and take["kept_by"] is None
    [defect] = take["defects"]
    assert (defect["code"], defect["severity"], defect["sure"]) == ("ARTIFACT", "high", True)
    assert defect["description"] == "Une troisième main apparaît."
    assert (defect["origin"], defect["status"]) == ("perception", "open")
    assert 0 <= defect["start_s"] < defect["end_s"] <= take["clip"]["duration_ms"] / 1000

    path = f"/takes/{take['id']}/repairs"
    ways = await desk.ok("GET", path)
    [best] = [o for o in ways["options"] if o["recommended"]]
    assert (best["operator"], best["defects"]) == ("edit", [defect["id"]])
    assert best["estimated_usd"] > 0 and 0 < best["chance"] <= 1

    body: dict[str, Any] = {"operator": "edit", "confirm_usd": best["estimated_usd"]}
    r = await desk.api.request("POST", path, json=body, headers={**key(), **AGENT})
    assert r.status_code == 403
    r = await desk.call("POST", path, operator="redub", confirm_usd=1)  # its line is right
    assert (r.status_code, r.json()["code"]) == (422, "invalid_input")

    headers = key()
    r = await desk.api.request("POST", path, json=body, headers=headers)
    assert r.status_code == 202, r.text
    child = r.json()
    assert (child["parent_take_id"], child["operator"]) == (take["id"], "edit")
    assert child["repairs"] == {
        "operator": "edit",
        "defects": ["Une troisième main apparaît."],
        "succeeded": None,
    }
    again = await desk.api.request("POST", path, json=body, headers=headers)
    assert again.json()["id"] == child["id"]  # one click, one repair
    assert (await desk.ok("GET", f"/takes/{take['id']}"))["status"] == "repairing"
    assert (await desk.ok("GET", "/episodes/{id}"))["doing"] == "clips"

    await desk.play()
    child = await desk.ok("GET", f"/takes/{child['id']}")
    assert (child["status"], child["defects"]) == ("needs_review", [])
    assert child["confidence"] > 0.9 and child["repairs"]["succeeded"] is True
    before = await desk.ok("GET", f"/takes/{take['id']}")
    assert (before["status"], before["defects"][0]["status"]) == ("needs_review", "fixed")
    kept = await desk.ok(
        "POST", "/reviews", item_type="take", item_id=child["id"], verdict="accept"
    )
    assert (kept["status"], kept["kept_by"]) == ("accepted", "person")


async def test_a_note_is_a_defect_repaired_on_the_words_of_the_person(desk: Desk) -> None:
    desk.llm.on(purpose="production.judge_clip", respond=judge_clip)
    await desk.to_clips()
    await desk.launch("clips")
    await desk.play()
    clip = (await desk.ok("GET", "/episodes/{id}/clips"))["clips"][0]
    [take] = clip["takes"]
    assert take["defects"] == [] and take["confidence"] > 0.9  # the studio sees nothing wrong
    path = f"/takes/{take['id']}/notes"
    seconds = take["clip"]["duration_ms"] / 1000

    said = "Gus tient la chaussette de la main gauche."
    when = {"t_start_ms": 1000, "t_end_ms": 1100}
    zone = {"box": [0.25, 0.5, 0.2, 0.1], **when}
    r = await desk.api.request("POST", path, json={"text": said, "region": zone}, headers=AGENT)
    assert r.status_code == 403  # an agent sees with the checks, not with notes
    r = await desk.call("POST", path, text=said, region={"box": zone["box"]})
    assert (r.status_code, r.json()["field"]) == (422, "region")  # when?
    late = {"t_start_ms": 60_000, "t_end_ms": 61_000}
    assert (await desk.call("POST", path, text=said, region=late)).status_code == 422

    note = await desk.ok("POST", path, text=f"  {said} ", region=zone)
    assert (note["code"], note["origin"], note["status"]) == ("INTENT_MISMATCH", "human", "open")
    assert (note["description"], note["confidence"], note["sure"]) == (said, 1.0, True)
    assert note["shot"] == clip["unit"]["shots"][0]
    assert note["end_s"] - note["start_s"] == pytest.approx(1.0)  # what is around the image too
    assert note["start_s"] < 1.0 < note["end_s"] <= seconds
    async with desk.deps.db.session() as s:
        review = await s.scalar(select(models.Review).where(models.Review.verdict == "fix"))
    assert review is not None and review.note == said
    assert review.note_anchor == {"t_ms": 1000, "x": 0.35, "y": 0.55}

    # Its price, then its repair: the exact request says the words, the moment and the zone.
    ways = (await desk.ok("GET", f"/takes/{take['id']}/repairs?defects={note['id']}"))["options"]
    assert {o["operator"] for o in ways} >= {"edit", "regenerate_unit"}
    edit = next(o for o in ways if o["operator"] == "edit")
    child = await desk.ok(
        "POST",
        f"/takes/{take['id']}/repairs",
        operator="edit",
        defects=[note["id"]],
        confirm_usd=edit["estimated_usd"],
    )
    assert child["repairs"]["defects"] == [said]
    async with desk.deps.db.session() as s:
        made = await s.get_one(models.Generation, UUID(child["generation_id"]))
    where = made.spec["instruction"]  # this model reads no zone: it is told where and when
    assert "25% from the left and 50% from the top" in where and "0.6-1.6s" in where
    assert said.rstrip(".") in made.spec["prompt"]

    # The studio cannot say that the note is answered: the person does, by keeping the clip.
    await desk.play()
    child = await desk.ok("GET", f"/takes/{child['id']}")
    assert (child["status"], child["repairs"]["succeeded"]) == ("needs_review", None)
    kept = {"item_type": "take", "item_id": child["id"], "verdict": "accept"}
    child = await desk.ok("POST", "/reviews", **kept)
    assert child["repairs"]["succeeded"] is True
    before = await desk.ok("GET", f"/takes/{take['id']}")
    assert [d["status"] for d in before["defects"]] == ["fixed"]


async def test_a_note_on_the_voice_is_about_the_line_said_then(desk: Desk) -> None:
    await desk.to_clips()
    await desk.launch("clips")
    await desk.play()
    clips = (await desk.ok("GET", "/episodes/{id}/clips"))["clips"]
    path = "/takes/{}/notes"
    now = {"t_start_ms": 500, "t_end_ms": 500 + 1}
    spoken = [c for c in clips if c["takes"][0]["clip"]]
    codes = []
    for clip in spoken:
        body = {"text": "Plus doucement", "region": now, "about": "voice"}
        r = await desk.call("POST", path.format(clip["takes"][0]["id"]), **body)
        codes.append(r.status_code)
        if r.status_code == 201:
            note = r.json()
            assert note["code"] == "DIALOGUE_MISMATCH" and note["end_s"] > note["start_s"]
            ways = await desk.ok(
                "GET", f"/takes/{clip['takes'][0]['id']}/repairs?defects={note['id']}"
            )
            assert any(o["operator"] == "redub" and o["line"] for o in ways["options"])
    assert 201 in codes


async def test_a_person_says_that_a_defect_is_none(desk: Desk) -> None:
    desk.llm.on(purpose="production.judge_clip", respond=lambda call: judge_clip(call, faulty))
    await desk.to_clips()
    await desk.launch("clips")
    await desk.play()
    [clip, *_] = (await desk.ok("GET", "/episodes/{id}/clips"))["clips"]
    [take] = clip["takes"]
    [defect] = take["defects"]
    path = f"/defects/{defect['id']}"
    r = await desk.api.request("PATCH", path, json={"status": "wontfix"}, headers=AGENT)
    assert r.status_code == 403
    assert (await desk.call("PATCH", path, status="fixed")).status_code == 422
    assert (await desk.ok("PATCH", path, status="wontfix"))["status"] == "wontfix"
    ways = await desk.ok("GET", f"/takes/{take['id']}/repairs")
    assert ways["options"] == []  # nothing left to repair
    assert (await desk.ok("PATCH", path, status="open"))["status"] == "open"
    assert (await desk.ok("GET", f"/takes/{take['id']}/repairs"))["options"]
