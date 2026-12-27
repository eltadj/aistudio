"""ST-51: a person picks the model that films, and how it works, at any time; whatever is launched
next follows, everywhere: motion sheets, Claude's cards, the clips of episodes. What is filmed
keeps its model until it is made again."""

from __future__ import annotations

import uuid
from typing import Any

import httpx
import pytest

from studio_core.assets import ObjectStore
from studio_core.db import models
from studio_core.db.session import Database
from studio_core.errors import InvalidInput
from studio_core.lab.backends import BackendPool
from studio_core.lab.video_model import VideoModels
from studio_core.providers.fake import FakeLLM, FakeVideoBackend
from tests.integration.conftest import CAPS, Lab
from tests.integration.test_chat_api import PURPOSE, about_image, ask, journey, outputs
from tests.integration.test_episode_compiler import studio as studio
from tests.integration.test_episodes_api import AGENT, Desk
from tests.integration.test_episodes_api import desk as desk
from tests.integration.test_lab_api import exploration, key, universe
from tests.integration.test_repairs import FAULTS, Bench, on_first
from tests.integration.test_repairs import bench as bench

pytestmark = pytest.mark.integration

PLAIN, FINE = "fake.video", "fake.video-fine"
FINE_USD = 0.2  # a second; the other one costs 0.05
USUAL = {"resolution": "768p", "enhancement": "disabled"}


def with_fine(pool: BackendPool) -> None:
    """The second model has a price of its own: an estimate says which one it counts."""
    pool._adapters[FINE] = FakeVideoBackend(CAPS.get(FINE), cost_usd_per_s=FINE_USD)


async def choose(api: httpx.AsyncClient, backend_id: str | None, **params: Any) -> dict[str, Any]:
    r = await api.put("/video-model", json={"backend_id": backend_id, "params": params})
    assert r.status_code == 200, r.text
    return r.json()  # type: ignore[no-any-return]


async def test_the_choice_is_kept_and_can_be_left_to_the_studio(lab: Lab) -> None:
    first = (await lab.api.get("/video-model")).json()
    assert (first["backend_id"], first["chosen"]) == (PLAIN, False)  # the first of the catalogue
    assert first["params"] == {PLAIN: {}, FINE: USUAL}

    picked = await choose(lab.api, FINE, resolution="1080p")
    assert (picked["backend_id"], picked["chosen"]) == (FINE, True)
    await choose(lab.api, FINE, enhancement="turbo")  # what is not said stays
    # The first one chosen by a person is not « au choix du studio ».
    assert (await choose(lab.api, PLAIN))["chosen"] is True
    left = await choose(lab.api, None)
    assert (left["backend_id"], left["chosen"]) == (PLAIN, False)
    assert left["params"][FINE] == {"resolution": "1080p", "enhancement": "turbo"}
    assert left == (await lab.api.get("/video-model")).json()

    for bad in (
        {"backend_id": "fake.image"},  # makes no videos
        {"backend_id": "nobody"},
        {"backend_id": FINE, "params": {"resolution": "8k"}},
        {"backend_id": FINE, "params": {"duration": 6}},  # the length belongs to each launch
        {"backend_id": None, "params": {"resolution": "2k"}},
        {},
    ):
        r = await lab.api.put("/video-model", json=bad)
        assert r.status_code in (404, 422), (bad, r.text)
    r = await lab.api.put("/video-model", json={"backend_id": FINE}, headers=AGENT)
    assert r.status_code == 403  # an agent never changes what a person pays for
    assert (await lab.api.get("/video-model")).json() == left


async def test_the_movements_of_a_sheet_are_filmed_by_the_model_chosen(
    lab: Lab, db: Database, object_store: ObjectStore
) -> None:
    with_fine(lab.pool())
    x = await exploration(lab.api, await universe(lab.api), title="Arthur")
    [concept], _ = await outputs(db, object_store, x["universe_id"], x["id"], [(9, 9, 9)])
    r = await lab.api.post(
        f"/explorations/{x['id']}/concept", json={"output_id": concept}, headers=key()
    )
    assert r.status_code == 200, r.text
    body = {"backend_id": "fake.image", "sets": [{"set": "motions", "only": ["walk"]}]}
    base = f"/explorations/{x['id']}/character-sheet"

    async def price(**more: Any) -> float:
        r = await lab.api.post(f"{base}/estimate", json={**body, **more})
        assert r.status_code == 200, r.text
        return float(r.json()["estimated_usd"])

    plain = await price()
    await choose(lab.api, FINE, resolution="480p")
    assert await price() > plain
    assert await price(video_backend_id=PLAIN) == plain  # asked for this launch alone
    r = await lab.api.post(base, json={**body, "confirm_usd": 5}, headers=key())
    assert r.status_code == 202, r.text
    async with db.session() as s:
        [made] = [await s.get_one(models.Generation, i) for i in lab.launcher.sheets[-1][1]]
    assert (made.backend_id, made.spec["params"]["resolution"]) == (FINE, "480p")


async def test_a_video_card_of_claude_follows_the_choice_and_changes_before_its_launch(
    lab: Lab, db: Database, object_store: ObjectStore
) -> None:
    with_fine(lab.pool())
    lab.app.state.assist_llm = FakeLLM().on(
        purpose=PURPOSE, respond=about_image("[[ref:1]] breathes, static camera", media="video")
    )
    uid, eid, _ = await journey(lab)
    [picked], _ = await outputs(db, object_store, uid, eid, [(200, 30, 30)], size=(64, 36))
    await choose(lab.api, FINE, resolution="1080p")
    answer = await ask(lab, uid, eid, "Anime cette image", [picked])
    [card] = answer["cards"]
    assert (card["media"], card["backend_id"]) == ("video", FINE)
    [variant] = card["variants"]
    assert variant["spec"]["params"] == {
        **USUAL,
        "resolution": "1080p",
        "duration": 6,
        "ratio": "16:9",
    }

    path = f"/chat/messages/{answer['id']}/cards/0"
    r = await lab.api.put(f"{path}/model", json={"backend_id": PLAIN})
    assert r.status_code == 200, r.text
    [changed] = r.json()["cards"]
    [other] = changed["variants"]
    assert changed["backend_id"] == PLAIN and changed["total_usd"] < card["total_usd"]
    assert other["prompt_doc"] == variant["prompt_doc"]
    assert other["spec"]["params"] == {"duration": 6, "ratio": "16:9"}  # still a wide video
    r = await lab.api.put(f"{path}/model", json={"backend_id": "fake.image"})
    assert r.status_code == 422, r.text  # a video stays a video
    assert (await lab.api.get("/video-model")).json()["backend_id"] == FINE  # that card alone


# ------------------------------------------------------------------ episodes
async def clip_of(desk: Desk) -> dict[str, Any]:
    [clip] = (await desk.ok("GET", "/episodes/{id}/clips"))["clips"]
    return clip  # type: ignore[no-any-return]


async def opened(desk: Desk, **shot: Any) -> dict[str, Any]:
    """An episode of one shot, ready to be filmed."""
    with_fine(desk.deps.backends)
    episode = await desk.studio.episode(14, [desk.studio.shot(1, "mira", **shot)])
    desk.id = str(episode)
    async with desk.studio.db.session() as s:
        row = await s.get_one(models.Episode, episode)
        row.status, row.mode = "generating", "copilot"
    return await clip_of(desk)


async def film(desk: Desk, clip: dict[str, Any]) -> dict[str, Any]:
    """As « Refaire » and « Tout générer » do: priced, then launched, then played."""
    async with desk.studio.db.session() as s:
        row = await s.get_one(models.GenerationUnit, uuid.UUID(clip["unit"]["id"]))
        shots = [str(i) for i in row.shot_ids]
    clip["price"] = (await desk.launch("clips", shots=shots))["estimated_usd"]
    await desk.play()
    return await clip_of(desk)


async def test_a_new_clip_follows_the_choice_and_a_filmed_one_keeps_its_model(desk: Desk) -> None:
    clip = await opened(desk, duration_s=3.5)
    assert (clip["model"], clip["unit"]["duration_s"]) == (PLAIN, 4)
    await choose(desk.api, FINE, resolution="1080p")
    clip = await clip_of(desk)
    # Its shortest video is five seconds; the montage cuts it at the length of the shot.
    assert (clip["model"], clip["unit"]["duration_s"]) == (FINE, 5)
    dearer = clip["unit"]["estimate"]["estimated_usd"]
    assert dearer == pytest.approx(5 * FINE_USD)

    clip = await film(desk, clip)
    [take] = clip["takes"]
    assert (take["model"], take["current"], take["status"]) == (FINE, True, "needs_review")
    async with desk.studio.db.session() as s:
        made = await s.get_one(models.Generation, uuid.UUID(take["generation_id"]))
        assert made.spec["params"] == {
            **USUAL,
            "resolution": "1080p",
            "duration": 5,
            "ratio": "9:16",
        }

    # Other settings, then another model: the clip there is does not move.
    sent = clip["unit"]["cache_key"]
    for model, manner in ((FINE, {"resolution": "480p"}), (PLAIN, {}), (None, {})):
        await choose(desk.api, model, **manner)
        clip = await clip_of(desk)
        assert (clip["model"], clip["unit"]["cache_key"]) == (FINE, sent)
        assert clip["takes"][0]["current"] and clip["launched"]
        assert clip["next"]["model"] == (model or PLAIN)
    assert clip["next"]["duration_s"] == 4

    # Made again, it goes to the model in force, at its price; the first version stays.
    before = clip
    clip = await film(desk, clip)
    assert before["price"] < dearer
    assert (clip["model"], clip["unit"]["duration_s"]) == (PLAIN, 4)
    assert [t["model"] for t in clip["takes"]] == [PLAIN, FINE]
    assert [t["status"] for t in clip["takes"]] == ["needs_review", "needs_review"]
    # Whichever is kept, the clip is done: nothing asks for it again.
    await desk.ok(
        "POST",
        "/reviews",
        item_type="take",
        item_id=clip["takes"][1]["id"],
        verdict="accept",
    )
    clip = await clip_of(desk)
    assert clip["unit"]["status"] == "approved"
    price = await desk.ok("POST", "/episodes/{id}/steps/clips/estimate")
    assert price["clips"] == 0


async def test_a_clip_the_model_cannot_make_goes_to_another_one(desk: Desk) -> None:
    clip = await opened(desk, duration_s=20.0)
    await choose(desk.api, FINE)
    clip = await clip_of(desk)
    assert (clip["model"], clip["unit"]["duration_s"]) == (PLAIN, 20)


# ------------------------------------------------------------------ repairs
async def pick(bench: Bench, backend_id: str | None, **manner: Any) -> None:
    async with bench.studio.db.session() as s:
        await VideoModels(s, bench.deps.backends).choose(backend_id, manner, by="creator")


async def test_a_clip_is_changed_by_a_model_that_can(bench: Bench) -> None:
    """The model of the clip makes new videos only: changing one goes to another model, and the
    whole clip again to the one a person works with."""
    with_fine(bench.deps.backends)
    await pick(bench, FINE, resolution="480p")
    bench.wrong = on_first(FAULTS)
    first = await bench.film(bench.studio.shot(1, "mira"))
    filmed, _ = await bench.story(first)
    assert (filmed.backend_id, filmed.spec["params"]["resolution"]) == (FINE, "480p")
    assert set(await bench.options(first)) == {"edit", "regenerate_unit"}

    changed = await bench.repair(first, "edit")
    generation, repair = await bench.story(changed)
    assert (generation.backend_id, generation.spec["operator"]) == (PLAIN, "edit")
    assert generation.spec["source_asset_id"] and repair is not None and repair.succeeded
    assert (await bench.unit()).backend_id == FINE


async def test_the_whole_clip_again_takes_the_model_in_force(bench: Bench) -> None:
    with_fine(bench.deps.backends)
    bench.wrong = on_first(FAULTS)
    first = await bench.film(bench.studio.shot(1, "mira", duration_s=3.5))
    await pick(bench, FINE)
    again = await bench.repair(first, "regenerate_unit")
    generation, _ = await bench.story(again)
    assert (generation.backend_id, generation.spec["params"]["duration"]) == (FINE, 5)
    # Read at the length it was asked for, a second more than the clip it repairs.
    assert again.status == "needs_review" and await bench.defects(again) == []


async def test_settings_need_a_model(lab: Lab, db: Database) -> None:
    async with db.session() as s:
        with pytest.raises(InvalidInput, match="settings belong to a model"):
            await VideoModels(s, lab.pool()).choose(None, {"resolution": "2k"}, by="creator")
