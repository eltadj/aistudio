"""M6-07, API side: what the studio found in a clip, the ways to repair it with their price,
and the repair a person launches (docs/plan.md 15 and 16)."""

from __future__ import annotations

from typing import Any

import pytest

from scripts.fake_showrunner import judge_clip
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
