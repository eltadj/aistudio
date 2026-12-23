"""ST-35: a person picks the model that makes images, and its quality, at any time; whatever is
launched next follows, everywhere: sheets, Claude's cards, the Autopilot, the storyboard."""

from __future__ import annotations

import uuid
from typing import Any

import httpx
import pytest

from studio_core.assets import ObjectStore
from studio_core.db import models
from studio_core.db.session import Database
from studio_core.lab.backends import BackendPool
from studio_core.lab.image_model import ImageModels
from studio_core.providers.fake import FakeFramedImageBackend, FakeLLM
from tests.conftest import make_token
from tests.integration.conftest import CAPS, Lab
from tests.integration.test_autopilot_api import described
from tests.integration.test_autopilot_api import studio as studio
from tests.integration.test_chat_api import PURPOSE, about_image, ask, journey, outputs
from tests.integration.test_episode_compiler import studio as episode_studio  # noqa: F401
from tests.integration.test_lab_api import exploration, key, universe
from tests.integration.test_storyboard import Board, make_settings

pytestmark = pytest.mark.integration

PLAIN, FINE = "fake.image", "fake.image-fine"
FINE_USD = 0.1
AGENT = {"Authorization": f"Bearer {make_token(act={'sub': 'agent:art-director'})}"}


def with_fine(pool: BackendPool) -> None:
    """The second model has a price of its own: an estimate says which one it counts."""
    pool._adapters[FINE] = FakeFramedImageBackend(CAPS.get(FINE), cost_usd_per_image=FINE_USD)


async def choose(api: httpx.AsyncClient, backend_id: str, **params: Any) -> dict[str, Any]:
    r = await api.put("/image-model", json={"backend_id": backend_id, "params": params})
    assert r.status_code == 200, r.text
    return r.json()  # type: ignore[no-any-return]


async def test_the_choice_is_kept_and_each_model_keeps_its_settings(lab: Lab) -> None:
    first = (await lab.api.get("/image-model")).json()
    assert first["backend_id"] == PLAIN  # nobody chose: the first of the catalogue
    assert first["params"][FINE] == {"quality": "high", "resolution": "1K", "thinking": "medium"}

    assert (await choose(lab.api, FINE, quality="max"))["backend_id"] == FINE
    await choose(lab.api, FINE, thinking="low")  # what is not said stays
    await choose(lab.api, PLAIN)
    back = await choose(lab.api, FINE)
    assert back == (await lab.api.get("/image-model")).json()
    assert back["params"][FINE] == {"quality": "max", "resolution": "1K", "thinking": "low"}
    assert back["params"][PLAIN] == {}

    for bad in (
        {"backend_id": "fake.video"},  # makes no images
        {"backend_id": "nobody"},
        {"backend_id": FINE, "params": {"quality": "superb"}},
        {"backend_id": FINE, "params": {"ratio": "1:1"}},  # the frame belongs to each launch
        {"backend_id": PLAIN, "params": {"quality": "high"}},
    ):
        r = await lab.api.put("/image-model", json=bad)
        assert r.status_code in (404, 422), (bad, r.text)
    r = await lab.api.put("/image-model", json={"backend_id": PLAIN}, headers=AGENT)
    assert r.status_code == 403  # an agent never changes what a person pays for
    assert (await lab.api.get("/image-model")).json() == back


async def test_a_sheet_is_drawn_at_the_quality_asked(
    lab: Lab, db: Database, object_store: ObjectStore
) -> None:
    with_fine(lab.pool())
    x = await exploration(lab.api, await universe(lab.api), title="Arthur")
    [concept], _ = await outputs(db, object_store, x["universe_id"], x["id"], [(9, 9, 9)])
    r = await lab.api.post(
        f"/explorations/{x['id']}/concept", json={"output_id": concept}, headers=key()
    )
    assert r.status_code == 200, r.text
    await choose(lab.api, FINE, quality="low")
    body = {"backend_id": FINE, "sets": [{"set": "views"}]}
    base = f"/explorations/{x['id']}/character-sheet"

    async def drawn(**more: Any) -> set[tuple[str, str]]:
        r = await lab.api.post(base, json={**body, **more, "confirm_usd": 5}, headers=key())
        assert r.status_code == 202, r.text
        async with db.session() as s:
            rows = [await s.get_one(models.Generation, i) for i in lab.launcher.sheets[-1][1]]
        return {(g.backend_id, g.spec["params"]["quality"]) for g in rows}

    r = await lab.api.post(f"{base}/estimate", json=body)
    assert r.json()["estimated_usd"] == pytest.approx(6 * FINE_USD)
    assert await drawn() == {(FINE, "low")}  # as last set
    assert await drawn(params={"quality": "max"}) == {(FINE, "max")}
    r = await lab.api.post(f"{base}/estimate", json={**body, "params": {"quality": "superb"}})
    assert r.status_code == 422, r.text


async def test_a_card_of_claude_follows_the_choice_and_changes_before_its_launch(
    lab: Lab, db: Database, object_store: ObjectStore
) -> None:
    with_fine(lab.pool())
    lab.app.state.assist_llm = FakeLLM().on(
        purpose=PURPOSE, respond=about_image("{who} in left profile, same clothes as [[ref:1]]")
    )
    uid, eid, _ = await journey(lab)
    [picked], _ = await outputs(db, object_store, uid, eid, [(200, 30, 30)], size=(64, 36))
    await choose(lab.api, FINE, quality="low")

    answer = await ask(lab, uid, eid, "Montre-le de profil", [picked])
    [card] = answer["cards"]
    [variant] = card["variants"]
    assert (card["backend_id"], card["total_usd"]) == (FINE, pytest.approx(FINE_USD))
    assert variant["spec"]["params"]["quality"] == "low"
    assert variant["spec"]["params"]["ratio"] == "16:9"  # framed like the image it follows

    path = f"/chat/messages/{answer['id']}/cards/0"
    r = await lab.api.put(f"{path}/model", json={"backend_id": PLAIN})
    assert r.status_code == 200, r.text
    [changed] = r.json()["cards"]
    assert (changed["backend_id"], changed["total_usd"]) == (PLAIN, pytest.approx(0.4))
    [other] = changed["variants"]
    assert other["prompt_doc"] == variant["prompt_doc"]
    width, height = (int(n) for n in other["spec"]["params"]["size"].split("x"))
    assert width > height  # the same frame, as this model draws it
    assert [i["item"]["asset_id"] for i in other["spec"]["references"]] == [
        i["item"]["asset_id"] for i in variant["spec"]["references"]
    ]

    r = await lab.api.put(f"{path}/model", json={"backend_id": FINE, "params": {"quality": "max"}})
    [again] = r.json()["cards"]
    assert again["variants"][0]["spec"]["params"] == {
        **variant["spec"]["params"],
        "quality": "max",
    }
    for bad, status in (({"backend_id": "fake.video"}, 422), ({"backend_id": "nobody"}, 404)):
        r = await lab.api.put(f"{path}/model", json=bad)
        assert r.status_code in (status, 422), r.text
    r = await lab.api.put(f"{path}/model", json={"backend_id": PLAIN}, headers=AGENT)
    assert r.status_code == 403
    # Changing the model launches nothing; the launch uses the last one, and closes the card.
    assert lab.launcher.started == []
    r = await lab.api.post(f"{path}/launch", json={}, headers=key())
    assert r.status_code == 202, r.text
    [made] = r.json()["generations"]
    async with db.session() as s:
        row = await s.get_one(models.Generation, uuid.UUID(made["id"]))
        assert (row.backend_id, row.spec["params"]["quality"]) == (FINE, "max")
    r = await lab.api.put(f"{path}/model", json={"backend_id": PLAIN})
    assert r.status_code == 409, r.text


async def test_the_autopilot_draws_with_the_model_chosen(studio: Lab) -> None:
    with_fine(studio.pool())
    x = await described(studio.api)

    async def sheet() -> float:
        r = await studio.api.post(f"/explorations/{x['id']}/autopilot/estimate")
        assert r.status_code == 200, r.text
        return float(next(s["usd"] for s in r.json()["steps"] if s["key"] == "sheet"))

    assert await sheet() == pytest.approx(6 * 0.04)
    await choose(studio.api, FINE, quality="medium")
    assert await sheet() == pytest.approx(6 * FINE_USD)


@pytest.fixture
def board(episode_studio: Any, migrated_url: str) -> Board:  # noqa: F811
    return Board(episode_studio, make_settings(migrated_url))


async def test_another_model_never_makes_an_image_of_the_storyboard_old(board: Board) -> None:
    made_with = board.studio
    with_fine(board.deps.backends)
    await board.open(made_with.shot(1, "mira"), made_with.shot(2, "gus"))
    await board.make()
    first = await board.plan()
    clips = await board.compile()
    assert all(c.fresh for c in first.cards)
    assert {c.still.spec.backend_id for c in first.cards} == {PLAIN}

    async def pick(backend_id: str, **manner: Any) -> None:
        async with made_with.db.session() as s:
            await ImageModels(s, board.deps.backends).choose(backend_id, manner, by="creator")

    await pick(FINE, quality="low")
    after = await board.plan()
    # The images stay, up to date: nothing is to be drawn, and no clip changes.
    assert all(c.fresh for c in after.cards)
    assert [c.made and c.made.asset.id for c in after.cards] == [
        c.made and c.made.asset.id for c in first.cards
    ]
    assert await board.make() == []
    assert await board.compile() == clips

    # One shot drawn again follows the choice; the other keeps its image.
    [again] = await board.make(after.cards[0].still.row.id)
    assert (again.backend_id, again.spec["params"]["quality"]) == (FINE, "low")
    mixed = await board.plan()
    assert all(c.fresh for c in mixed.cards)
    assert mixed.cards[0].made and mixed.cards[0].made.asset.id != after.cards[0].made.asset.id  # type: ignore[union-attr]
    assert mixed.cards[1].made and mixed.cards[1].made.asset.id == after.cards[1].made.asset.id  # type: ignore[union-attr]

    # Another quality, then the first model again: still the same shots.
    for backend_id, manner in ((FINE, {"quality": "max"}), (PLAIN, {})):
        await pick(backend_id, **manner)
        assert all(c.fresh for c in (await board.plan()).cards)
        assert await board.make() == []
