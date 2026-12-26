"""M5-08, API side: an episode from its intent to the canon through the routes the screens use,
every paid step priced first (docs/plan.md 16)."""

from __future__ import annotations

import asyncio
import re
import uuid
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from scripts.fake_showrunner import check_board, check_film, write_continuity
from services.worker.main import studio_deps
from studio_core.db import models
from studio_core.deps import StudioDeps
from studio_core.lab.explorations import Brief
from studio_core.ledger.projections import Projector
from studio_core.ledger.store import MAIN
from studio_core.providers.fake import FakeLLM
from tests.conductor import conduct
from tests.conftest import make_settings, make_token
from tests.integration.test_episode_compiler import Studio
from tests.integration.test_episode_compiler import studio as studio
from tests.integration.test_scripts import answer
from tests.workflows.test_episode_build import drawn, two_scenes

pytestmark = pytest.mark.integration
AGENT = {"Authorization": f"Bearer {make_token(act={'sub': 'agent:showrunner'})}"}


def key() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid.uuid4())}


def shot_list(call: Any) -> dict[str, Any]:
    """One shot per beat, whatever the script calls them: a beat written again is a new one."""
    made = drawn(13)
    beats = list(dict.fromkeys(re.findall(r"ep13\.s\d+\.b\d+", call.prompt)))
    said = list(dict.fromkeys(re.findall(r"ep13\.s\d+\.l\d+", call.prompt)))
    for shot, beat_id in zip(made["shots"], beats, strict=True):
        shot["beat_id"] = beat_id
    made["shots"][1]["line_ids"] = said
    return made


class Desk:
    """The person at their screen: `ok` calls a route, `play` lets the studio work."""

    def __init__(self, studio: Studio, url: str) -> None:
        self.studio = studio
        self.llm = FakeLLM(usd_per_1k_tokens=0.01)
        self.llm.on(
            purpose="production.write_story", respond=lambda call: answer(script=two_scenes())
        )
        self.llm.on(purpose="production.lower_story", respond=shot_list)
        self.llm.on(purpose="production.write_continuity", respond=write_continuity)
        self.llm.on(purpose="production.check_board", respond=check_board)
        self.llm.on(purpose="production.check_film", respond=check_film)
        app = studio.lab.app
        app.state.assist_llm = self.llm
        self.deps: StudioDeps = studio_deps(
            make_settings(url), studio.db, studio.store, llm=self.llm
        )
        self.deps.backends = app.state.backends
        self.api: httpx.AsyncClient = studio.lab.api
        self.id = ""

    async def call(self, method: str, path: str, **body: Any) -> httpx.Response:
        headers = key() if method == "POST" else {}
        return await self.api.request(
            method, path.format(id=self.id), json=None if method == "GET" else body, headers=headers
        )

    async def ok(self, method: str, path: str, **body: Any) -> Any:
        r = await self.call(method, path, **body)
        assert r.status_code < 300, r.text
        return r.json()

    async def play(self) -> dict[str, Any]:
        await conduct(self.deps, uuid.UUID(self.id))
        found: dict[str, Any] = await self.ok("GET", "/episodes/{id}")
        return found

    async def launch(self, step: str, **body: Any) -> dict[str, Any]:
        """As the button does: the price first, then the launch that accepts it."""
        price = await self.ok("POST", f"/episodes/{{id}}/steps/{step}/estimate", **body)
        await self.ok(
            "POST",
            f"/episodes/{{id}}/steps/{step}",
            confirm_usd=price["estimated_usd"],
            **body,
        )
        found: dict[str, Any] = price
        return found

    async def gate(self, gate: str, **body: Any) -> Any:
        return await self.ok(
            "POST", f"/episodes/{{id}}/gates/{gate}", **{"decision": "approve", **body}
        )

    async def open(self, **more: Any) -> dict[str, Any]:
        made: dict[str, Any] = await self.ok(
            "POST",
            f"/universes/{self.studio.universe_id}/episodes",
            intent="Gus retrouve la chaussette",
            target_seconds=15,
            **more,
        )
        self.id = made["id"]
        return made

    async def to_storyboard(self) -> None:
        await self.open()
        await self.launch("script")
        await self.play()
        await self.gate("script")
        await self.play()

    async def to_clips(self) -> None:
        await self.to_storyboard()
        await self.launch("storyboard")
        await self.play()
        await self.gate("animatic")
        await self.play()


@pytest.fixture
def desk(studio: Studio, migrated_url: str) -> Desk:
    return Desk(studio, migrated_url)


async def test_episodes_created_together_have_their_own_number(desk: Desk) -> None:
    path = f"/universes/{desk.studio.universe_id}/episodes"
    made = await asyncio.gather(*(desk.ok("POST", path, intent=f"idée {n}") for n in range(3)))
    assert sorted(m["number"] for m in made) == [13, 14, 15]


async def test_from_the_intent_to_the_canon(desk: Desk) -> None:
    listed = await desk.ok("GET", f"/universes/{desk.studio.universe_id}/episodes")
    assert (listed["episodes"], listed["next_number"], listed["missing"]) == ([], 13, [])
    made = await desk.open()
    assert (made["number"], made["status"], made["waits"]) == (13, "draft", "script")
    assert made["target_seconds"] == 15 and made["aspect"] == "9:16"

    price = await desk.launch("script")
    assert 0 < price["estimated_usd"] <= price["max_usd"] and price["model"]
    assert (await desk.ok("GET", "/episodes/{id}"))["doing"] == "script"
    now = await desk.play()
    assert (now["status"], now["waits"], now["doing"]) == ("script_review", "script_gate", None)
    assert now["story"]["title"] == now["title"] and now["change_set_id"]
    proposed = await desk.ok("GET", f"/change-sets/{now['change_set_id']}")
    # No rule asks for a person's word on it, but it enters the branch at the gate only.
    assert proposed["status"] == "approved" and proposed["branch"] == "ep-13"

    now = await desk.gate("script")
    assert (now["doing"], now["drawn"]) == ("shots", False)
    now = await desk.play()
    assert (now["waits"], now["done"], now["total"]) == ("storyboard", 0, 3)

    board = await desk.ok("GET", "/episodes/{id}/storyboard")
    first, second = board["shots"]
    assert first["image"] is None and first["image_usd"] == pytest.approx(0.4)
    assert [e["name"] for e in second["entities"]] == ["Mira", "Laundromat"]
    assert second["lines"][0]["temporary"] is True and first["references"]
    costs = await desk.ok("GET", "/episodes/{id}/costs")
    assert (costs["images"], costs["lines"], costs["clips"]) == (2, 1, 2)
    assert costs["storyboard_usd"] == pytest.approx(0.8)

    price = await desk.launch("storyboard")
    assert (price["images"], price["lines"]) == (2, 1)
    now = await desk.play()
    assert (now["waits"], now["done"], now["total"]) == ("animatic_gate", 3, 3)
    board = await desk.ok("GET", "/episodes/{id}/storyboard")
    assert board["animatic"]["mime"] == "video/mp4" and board["animatic_current"] is True
    assert all(s["fresh"] and len(s["versions"]) == 1 for s in board["shots"])

    now = await desk.gate("animatic")
    assert (now["status"], now["waits"]) == ("generating", "clips")
    price = await desk.launch("clips")
    checking = 2 * float(desk.deps.quality().price(8))  # Claude looks at each of them
    assert price["clips"] == 2 and checking > 0
    # And at the whole film they make, before it is published (ST-48).
    assert 0 < price["check_usd"] < 0.6
    assert price["estimated_usd"] == pytest.approx(16 * 0.05 + checking + price["check_usd"])
    now = await desk.play()
    assert (now["waits"], now["done"], now["total"]) == ("takes", 0, 2)
    clips = (await desk.ok("GET", "/episodes/{id}/clips"))["clips"]
    assert [c["takes"][0]["status"] for c in clips] == ["needs_review"] * 2
    for clip in clips:
        take = clip["takes"][0]
        assert take["clip"]["mime"] == "video/mp4" and take["cost_usd"] == pytest.approx(0.4)
        kept = await desk.ok(
            "POST", "/reviews", item_type="take", item_id=take["id"], verdict="accept"
        )
        assert kept["status"] == "accepted"
    now = await desk.play()
    assert (now["status"], now["waits"]) == ("final_review", "final_gate")
    await desk.gate("final")
    now = await desk.play()
    assert now["status"] == "published" and now["published_at"]
    async with desk.studio.db.session() as s:
        main = await Projector(s).world(desk.studio.universe_id, branch=MAIN)
    assert "sock-found" in main.facts

    listed = await desk.ok("GET", f"/universes/{desk.studio.universe_id}/episodes")
    [card] = listed["episodes"]
    assert card["thumbnail_asset_id"] and card["waits"] is None and listed["next_number"] == 14
    assert card["budget"]["spent_usd"] == pytest.approx(now["budget"]["spent_usd"])
    assert set(desk.studio.lab.launcher.episodes) == {uuid.UUID(desk.id)}


async def test_changes_asked_at_a_gate_launch_the_step_before(desk: Desk) -> None:
    await desk.open()
    await desk.launch("script")
    await desk.play()
    r = await desk.call("POST", "/episodes/{id}/gates/script", decision="changes")
    assert r.status_code == 422  # say what to change
    now = await desk.gate("script", decision="changes", note="Plus drôle")
    assert now["doing"] == "script"
    await desk.play()
    assert "Plus drôle" in desk.llm.calls_for("production.write_story")[-1].prompt
    await desk.gate("script")
    await desk.play()
    await desk.launch("storyboard")
    await desk.play()

    board = await desk.ok("GET", "/episodes/{id}/storyboard")
    second = board["shots"][1]
    await desk.gate("animatic", decision="changes", note="Plus sombre", shots=[second["id"]])
    now = await desk.play()
    assert now["waits"] == "animatic_gate"
    after = await desk.ok("GET", "/episodes/{id}/storyboard")
    assert after["shots"][0]["image"]["id"] == board["shots"][0]["image"]["id"]
    assert after["shots"][1]["image"]["id"] != second["image"]["id"]
    assert len(after["shots"][1]["versions"]) == 2
    assert after["animatic"]["id"] != board["animatic"]["id"]
    # Back to the first image: the animatic made with it is found again, nothing is paid.
    await desk.ok("PUT", f"/shots/{second['id']}/image", asset_id=second["image"]["id"])
    await desk.play()
    back = await desk.ok("GET", "/episodes/{id}/storyboard")
    assert back["animatic"]["id"] == board["animatic"]["id"] and back["animatic_current"]

    await desk.gate("animatic", decision="changes", note="Commence par Mira")
    await desk.play()
    asked = desk.llm.calls_for("production.lower_story")
    assert len(asked) == 2 and "Commence par Mira" in asked[1].prompt
    async with desk.studio.db.session() as s:
        r_ = models.Review
        notes = [
            (row.verdict, row.note)
            for row in await s.scalars(
                select(r_).where(r_.item_id == uuid.UUID(desk.id)).order_by(r_.created_at)
            )
        ]
    assert notes == [
        ("fix", "Plus drôle"),
        ("accept", None),
        ("fix", "Plus sombre"),
        ("fix", "Commence par Mira"),
    ]


async def test_one_shot_changes_and_only_its_image_and_clip_follow(desk: Desk) -> None:
    await desk.to_clips()
    await desk.launch("clips")
    await desk.play()
    board = await desk.ok("GET", "/episodes/{id}/storyboard")
    before = (await desk.ok("GET", "/episodes/{id}/clips"))["clips"]
    shot = board["shots"][0]
    r = await desk.call("PATCH", f"/shots/{shot['id']}", duration_s=29)
    assert r.status_code == 422 and "12 s" in r.json()["detail"]
    now = await desk.ok(
        "PATCH", f"/shots/{shot['id']}", framing="close_up", move="push_in", duration_s=6.1
    )
    assert now["status"] == "generating"
    after = await desk.ok("GET", "/episodes/{id}/storyboard")
    changed, other = after["shots"]
    assert (changed["version"], changed["shot"]["camera"]["framing"]) == (2, "close_up")
    assert changed["shot"]["duration_s"] == 6 and changed["fresh"] is False
    assert other["fresh"] is True
    clips = (await desk.ok("GET", "/episodes/{id}/clips"))["clips"]
    assert clips[0]["unit"]["cache_key"] != before[0]["unit"]["cache_key"]
    assert clips[1]["unit"]["cache_key"] == before[1]["unit"]["cache_key"]
    assert clips[0]["launched"] is False and clips[0]["takes"][0]["current"] is False
    # What its next take sends: the image as it was validated, and the voice of who speaks.
    coming = clips[0]["next"]["references"]
    assert coming == clips[0]["unit"]["references"]
    images = [r for r in coming if r["reference"]["item"]["media"] == "image"]
    assert [r["reference"]["item"]["role"] for r in images] == ["keyframe"]
    assert images[0]["asset"]["id"] == board["shots"][0]["image"]["id"]

    # That clip again, and nothing else, with what the person says.
    price = await desk.launch("clips", shots=[changed["id"]], note="Plus lent")
    assert price["clips"] == 1
    await desk.play()
    clips = (await desk.ok("GET", "/episodes/{id}/clips"))["clips"]
    assert [len(c["takes"]) for c in clips] == [2, 1]
    newest = clips[0]["takes"][0]
    assert newest["instruction"] == "Plus lent" and newest["current"] is True
    refused = await desk.ok(
        "POST",
        "/reviews",
        item_type="take",
        item_id=newest["id"],
        verdict="reject",
        reasons=["motion"],
    )
    assert refused["status"] == "rejected"
    assert len(await desk.ok("GET", f"/shots/{changed['id']}/takes")) == 2
    assert (await desk.ok("GET", f"/takes/{newest['id']}"))["status"] == "rejected"


async def test_a_reference_replaced_on_a_shot(desk: Desk) -> None:
    await desk.to_storyboard()
    board = await desk.ok("GET", "/episodes/{id}/storyboard")
    second = board["shots"][1]
    old = next(r for r in second["references"] if r["entity_name"] == "Mira")
    new = desk.studio.images["new_front"]
    async with desk.studio.db.session() as s:
        asset = await s.get_one(models.Asset, new)
        item = {**old["reference"]["item"], "asset_id": str(new), "sha256": asset.sha256}
    override = {
        "op": "replace",
        "target_asset_id": old["reference"]["item"]["asset_id"],
        "item": item,
    }
    unit = await desk.ok(
        "PUT", f"/generation-units/{second['unit_id']}/reference-overrides", overrides=[override]
    )
    assert str(new) in [r["asset"]["id"] for r in unit["references"]]
    after = await desk.ok("GET", "/episodes/{id}/storyboard")
    assert str(new) in [r["asset"]["id"] for r in after["shots"][1]["references"]]
    assert after["shots"][0]["references"] == board["shots"][0]["references"]
    # The same through the signal of the workflow (docs/plan.md 12).
    state = await desk.ok(
        "POST",
        "/workflows/episode-{id}/signal",
        signal="replace_reference",
        unit_id=second["unit_id"],
        overrides=[],
    )
    assert "regenerate" in state["signals"]
    again = await desk.ok("GET", "/episodes/{id}/storyboard")
    assert again["shots"][1]["references"] == second["references"]


async def test_a_shot_opened_in_the_lab_leaves_the_episode_alone(desk: Desk) -> None:
    await desk.to_storyboard()
    await desk.launch("storyboard")
    before = await desk.play()
    board = await desk.ok("GET", "/episodes/{id}/storyboard")
    shot = board["shots"][1]
    made = await desk.ok("POST", f"/shots/{shot['id']}/lab")
    assert made["kind"] == "scene" and made["title"] == "Épisode 13, plan 2"
    brief = Brief.model_validate(made["brief"])
    assert [e.slug for e in brief.prompt.mentioned()][:1] == ["mira"]
    assert "lifts a red sock" in brief.prompt.plain_text()
    assert [str(i) for i in brief.asset_ids] == [shot["image"]["id"]]
    assert await desk.ok("GET", "/episodes/{id}") == before


async def test_what_an_episode_makes_is_in_the_gallery(desk: Desk) -> None:
    """Its images and voices carry the mark of their shot, which is no sheet of the Lab."""
    await desk.to_clips()
    await desk.launch("clips")
    await desk.play()
    feed = await desk.ok("GET", f"/generations?universe_id={desk.studio.universe_id}&limit=50")
    assert {g["media"] for g in feed["items"]} == {"image", "audio", "video"}
    assert {g["sheet"] for g in feed["items"]} == {None}
    # Two people in a shot are no mistake: only the cells of a sheet are looked at.
    assert not any(o["composition"] for g in feed["items"] for o in g["outputs"])


async def test_a_script_edited_by_hand(desk: Desk) -> None:
    await desk.open()
    await desk.launch("script")
    now = await desk.play()
    story = now["story"]
    story["scenes"][0]["beats"][0]["summary"] = "Gus glisse jusqu’au bac."
    edited = await desk.ok("PUT", "/episodes/{id}/script", story=story)
    assert edited["story"]["scenes"][0]["beats"][0]["summary"] == "Gus glisse jusqu’au bac."
    assert edited["waits"] == "script_gate"
    story["scenes"][0]["beats"][0]["cast"][0]["entity_id"] = str(uuid.uuid4())
    r = await desk.call("PUT", "/episodes/{id}/script", story=story)
    assert r.status_code == 422 and "canon" in r.json()["detail"]


async def test_pause_budget_and_signals(desk: Desk) -> None:
    await desk.to_storyboard()
    now = await desk.ok(
        "PATCH", "/episodes/{id}", paused=True, budget_usd="0.30", title="Chaussette"
    )
    assert (now["paused"], now["title"], now["budget"]["cap_usd"]) == (True, "Chaussette", 0.3)
    price = await desk.ok("POST", "/episodes/{id}/steps/storyboard/estimate")
    assert price["blocking"] == "episode"
    r = await desk.call(
        "POST", "/episodes/{id}/steps/storyboard", confirm_usd=price["estimated_usd"]
    )
    assert r.status_code == 409 and r.json()["code"] == "budget_exceeded"
    await desk.ok("PATCH", "/episodes/{id}", budget_usd="20", paused=False)
    await desk.launch("storyboard")
    state = await desk.ok(
        "POST", "/workflows/episode-{id}/signal", signal="amend", instruction="Plus de neige"
    )
    assert state["paused"] is False
    async with desk.studio.db.session() as s:
        g = models.Generation
        waiting = list(
            await s.scalars(select(g).where(g.episode_id == uuid.UUID(desk.id), g.media == "image"))
        )
    assert waiting and all("Plus de neige" in str(w.spec) for w in waiting)
    assert (await desk.ok("POST", "/workflows/episode-{id}/signal", signal="pause"))["paused"]
    desk.studio.lab.launcher.running = False  # its workflow is over: the route stops it itself
    now = await desk.ok("POST", "/episodes/{id}/cancel")
    assert now["waits"] == "storyboard" and now["budget"]["reserved_usd"] == 0


async def test_only_a_person_decides(desk: Desk) -> None:
    made = await desk.open()
    path = f"/episodes/{made['id']}"
    for method, url, body in (
        ("POST", f"{path}/gates/script", {"decision": "approve"}),
        ("POST", f"{path}/steps/script", {}),
        ("PATCH", path, {"budget_usd": 10}),
        ("POST", "/reviews", {"item_type": "take", "item_id": made["id"], "verdict": "accept"}),
    ):
        r = await desk.api.request(method, url, json=body, headers={**AGENT, **key()})
        assert r.status_code == 403, url
    r = await desk.call("POST", "/episodes/{id}/gates/script", decision="approve")
    assert r.status_code == 409


async def test_nothing_stays_half_launched_when_the_service_is_down(desk: Desk) -> None:
    await desk.open()
    desk.studio.lab.launcher.down = True
    r = await desk.call("POST", "/episodes/{id}/steps/script", confirm_usd=5)
    assert r.status_code == 503
    now = await desk.ok("GET", "/episodes/{id}")
    assert (now["status"], now["doing"], now["waits"]) == ("draft", None, "script")
    desk.studio.lab.launcher.down = False
    await desk.launch("script")
    assert (await desk.play())["status"] == "script_review"
