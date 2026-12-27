"""M7-01, API side: what waits for a person, of every kind, in one queue; a decision taken by its
own route leaves it (docs/plan.md 16 and 17.5)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest

from studio_core.db import models
from studio_core.lab.explorations import Envelope
from studio_core.ledger.changesets import ChangeSetService
from studio_core.ledger.events import EventOp, OutfitChanged
from studio_core.ledger.store import MAIN
from studio_core.review import ReviewQueue, Waiting
from tests.integration.test_episode_compiler import studio as studio
from tests.integration.test_episodes_api import Desk
from tests.integration.test_episodes_api import desk as desk

pytestmark = pytest.mark.integration
AT = "2026-12-23T10:00:00+00:00"


async def queue(desk: Desk, **asked: Any) -> dict[str, Any]:
    params = {"universe_id": str(desk.studio.universe_id), **asked}
    r = await desk.api.get("/review-queue", params=params)
    assert r.status_code == 200, r.text
    found: dict[str, Any] = r.json()
    return found


async def counted(desk: Desk) -> dict[str, int]:
    """Those that are not zero; the rail and the home page read them."""
    r = await desk.api.get("/review-queue/counts", params={"universe_id": desk.studio.universe_id})
    return {kind: n for kind, n in r.json().items() if n}


async def others(desk: Desk) -> dict[str, uuid.UUID]:
    """A stopped Autopilot, a change of the canon proposed by an agent, a candidate reference."""
    studio = desk.studio
    async with studio.db.session() as s:
        exploration = models.Exploration(
            universe_id=studio.universe_id, title="Zoé", kind="character"
        )
        s.add(exploration)
        await s.flush()
        run = models.AutopilotRun(
            universe_id=studio.universe_id,
            exploration_id=exploration.id,
            status="stopped",
            envelope=Envelope(budget_usd=2).model_dump(mode="json"),  # type: ignore[arg-type]
            stop={
                "reason": "failed",
                "step": "sheet",
                "title": "t",
                "detail": "d",
                "output_ids": [],
                "at": AT,
            },
            created_by="t",
        )
        item = models.CapsuleItem(
            entity_id=studio.refs["mira"].entity_id,
            asset_id=studio.images["gus"],
            role="view",
            status="candidate",
        )
        s.add_all([run, item])
        change = await ChangeSetService(s).propose(
            studio.universe_id,
            MAIN,
            [
                EventOp(
                    subject_id=studio.refs["mira"].entity_id,
                    story_pos=0,
                    event=OutfitChanged(outfit_slug="ete"),
                )
            ],
            author_kind="agent",
            author="agent:archivist",
            summary="t",
            auto_apply=False,
            hold=True,
        )
        assert change.status == "awaiting_approval", change.validation
        await s.flush()
        return {"autopilot": run.id, "canon": change.id, "reference": item.id}


async def test_every_kind_in_the_order_to_decide_it(desk: Desk) -> None:
    waiting = await others(desk)
    await desk.open()
    assert await counted(desk) == {"autopilot": 1, "canon": 1, "reference": 1}  # nothing written
    await desk.launch("script")
    await desk.play()

    found = await queue(desk)
    assert [i["kind"] for i in found["items"]] == ["gate", "autopilot", "canon", "reference"]
    counts = {"gate": 1, "autopilot": 1, "publication": 0, "take": 0, "canon": 1, "reference": 1}
    assert found["counts"] == counts
    assert found["more"] is False
    gate, run, canon, reference = found["items"]
    assert (gate["id"], gate["gate"], gate["film"]) == (desk.id, "script", None)
    assert gate["episode"]["story"]["scenes"] and gate["episode"]["change_set_id"]
    assert (run["id"], run["run"]["stop"]["reason"]) == (str(waiting["autopilot"]), "failed")
    assert canon["change_set"]["ops"][0]["event"]["outfit_slug"] == "ete"
    seen = reference["reference"]
    assert (seen["entity"]["name"], seen["item"]["id"]) == ("Mira", str(waiting["reference"]))
    assert [a["id"] for a in seen["anchors"]] == [str(desk.studio.images["front"])]

    # One kind only, or the one a link names first; the counts stay those of the whole queue.
    only = await queue(desk, kind="canon")
    assert [i["id"] for i in only["items"]] == [str(waiting["canon"])]
    assert only["counts"] == found["counts"]
    linked = await queue(desk, item=str(waiting["reference"]), limit=2)
    assert [i["kind"] for i in linked["items"]] == ["reference", "gate"] and linked["more"] is True
    elsewhere = await desk.api.get("/review-queue", params={"universe_id": str(uuid.uuid4())})
    assert elsewhere.json()["items"] == []

    # Each is decided by its own route, and leaves the queue by itself.
    await desk.ok("POST", f"/capsule-items/{waiting['reference']}/approve", anchor=False)
    await desk.ok("POST", f"/change-sets/{waiting['canon']}/reject", reason="Trop tôt")
    await desk.gate("script")
    assert await counted(desk) == {"autopilot": 1}


async def test_an_episode_that_goes_on_while_the_queue_is_read_leaves_it(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its gate waited when the queue was read, and no longer when it is shown."""
    waiting = await others(desk)
    await desk.open()
    find = ReviewQueue.find

    async def late(self: ReviewQueue, universe_id: uuid.UUID | None = None) -> list[Waiting]:
        gate = Waiting("gate", uuid.UUID(desk.id), datetime.now(UTC))
        return [gate, *await find(self, universe_id)]

    monkeypatch.setattr(ReviewQueue, "find", late)
    found = await queue(desk)
    assert [i["kind"] for i in found["items"]] == ["autopilot", "canon", "reference"]
    assert found["items"][0]["id"] == str(waiting["autopilot"]) and found["counts"]["gate"] == 0


async def shot_ids(desk: Desk, keys: list[str]) -> list[str]:
    drawn = (await desk.ok("GET", "/episodes/{id}/storyboard"))["shots"]
    return [x["id"] for x in drawn if x["key"] in keys]


async def test_the_animatic_the_clips_then_the_film(desk: Desk) -> None:
    await desk.to_storyboard()
    assert await counted(desk) == {}  # the images are still to draw: nothing to decide yet
    await desk.launch("storyboard")
    await desk.play()
    [gate] = (await queue(desk))["items"]
    assert (gate["gate"], gate["film"]["kind"]) == ("animatic", "video")

    await desk.gate("animatic")
    await desk.play()
    await desk.launch("clips")
    await desk.play()
    clips = (await desk.ok("GET", "/episodes/{id}/clips"))["clips"]
    found = (await queue(desk))["items"]
    assert [i["kind"] for i in found] == ["take"] * len(found) and found
    first = found[0]
    [clip] = [c for c in clips if c["unit"]["key"] == first["unit_key"]]
    assert first["take"]["id"] == first["id"] == clip["takes"][0]["id"]
    assert (first["number"], first["total"], first["aspect"]) == (1, 1, "9:16")
    assert [x["key"] for x in first["shots"]] == clip["unit"]["shots"]
    assert all(x["image"] and x["description"] for x in first["shots"])
    assert [line["text"] for item in found for line in item["lines"]]

    # Set aside, the clip no longer waits here: it is to film again, on the episode.
    await desk.ok(
        "POST",
        "/reviews",
        item_type="take",
        item_id=first["id"],
        verdict="reject",
        reasons=["Cadrage"],
    )
    assert first["id"] not in [i["id"] for i in (await queue(desk))["items"]]
    await desk.launch("clips", shots=await shot_ids(desk, clip["unit"]["shots"]))
    await desk.play()
    again = next(i for i in (await queue(desk))["items"] if i.get("unit_key") == first["unit_key"])
    assert (again["number"], again["total"]) == (2, 2)

    for item in (await queue(desk, kind="take"))["items"]:
        await desk.ok("POST", "/reviews", item_type="take", item_id=item["id"], verdict="accept")
    await desk.play()
    [gate] = (await queue(desk))["items"]
    assert (gate["gate"], gate["film"]["kind"]) == ("final", "video")
