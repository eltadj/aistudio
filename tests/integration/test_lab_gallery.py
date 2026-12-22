"""L2-11: the gallery of a universe (docs/plan.md 17.5, S11): every output, filtered, compared."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select

from studio_core.assets import FingerprintEmbedder, ObjectStore
from studio_core.db import models
from studio_core.db.session import Database
from tests.integration.conftest import Lab
from tests.integration.test_lab_api import exploration, image_spec, key, launch, run, universe
from tests.integration.test_lab_capsule import with_views
from tests.integration.test_lab_journey import outputs_of

pytestmark = pytest.mark.integration


async def gallery(lab: Lab, uid: str, **query: Any) -> dict[str, Any]:
    r = await lab.api.get(f"/universes/{uid}/gallery", params=query)
    assert r.status_code == 200, r.text
    found: dict[str, Any] = r.json()
    return found


def ids(page: dict[str, Any]) -> list[str]:
    return [i["output"]["id"] for i in page["items"]]


async def journey(
    lab: Lab, db: Database, store: ObjectStore, uid: str, title: str
) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    """Another character of the same universe: a chosen concept and its six views."""
    x = await exploration(lab.api, uid, title=title)
    [concept] = await outputs_of(lab, db, store, x["id"], 1)
    await lab.api.post(
        f"/explorations/{x['id']}/concept", json={"output_id": concept["id"]}, headers=key()
    )
    r = await lab.api.post(
        f"/explorations/{x['id']}/character-sheet",
        json={"backend_id": "fake.image", "sets": [{"set": "views"}], "confirm_usd": 2.4},
        headers=key(),
    )
    assert r.status_code == 202, r.text
    views = []
    for generation in r.json()["generations"]:
        await run(lab, db, store, generation["id"])
        views += (await lab.api.get(f"/generations/{generation['id']}")).json()["outputs"]
    return x, concept, views


async def test_every_output_page_by_page_with_its_filters(
    lab: Lab, db: Database, object_store: ObjectStore
) -> None:
    uid, arthur, concepts, views = await with_views(lab, db, object_store)
    elsewhere = await universe(lab.api)
    other = await exploration(lab.api, elsewhere, title="Ailleurs")
    await outputs_of(lab, db, object_store, other["id"], 1)

    first = await gallery(lab, uid, limit=5)
    assert first["total"] == 8 and len(first["items"]) == 5
    assert first["models"] == [{"backend_id": "fake.image", "count": 8}]
    rest = await gallery(lab, uid, limit=5, cursor=first["next_cursor"])
    assert len(rest["items"]) == 3 and rest["next_cursor"] is None and rest["total"] is None
    assert set(ids(first) + ids(rest)) == {o["id"] for o in [*concepts, *views]}
    newest = first["items"][0]
    assert newest["output"]["id"] == views[-1]["id"]
    assert newest["exploration_title"] == "Arthur"
    assert newest["entity_ids"] == [arthur["entity_id"]] and newest["cost_usd"] == 0.4
    # Two images of one call share its cost.
    assert rest["items"][-1]["cost_usd"] == 0.4

    # A scene elsewhere in the universe that mentions Arthur is about him too.
    scene = await exploration(lab.api, uid, kind="scene", title="La nuit")
    mention = {
        "kind": "mention",
        "entity": {"entity_id": arthur["entity_id"], "slug": "arthur"},
        "label": "Arthur",
    }
    r = await launch(
        lab.api,
        scene["id"],
        image_spec(1, prompt="Arthur in the storm"),
        prompt_doc={"segments": [mention, {"kind": "text", "text": " in the storm"}]},
        confirm_usd=10,
    )
    assert r.status_code == 202, r.text
    await run(lab, db, object_store, r.json()["id"])
    empty = await outputs_of(lab, db, object_store, scene["id"], 1)
    about = await gallery(lab, uid, entity_id=arthur["entity_id"])
    assert about["total"] == 9 and empty[0]["id"] not in ids(about)
    storm = await gallery(lab, uid, q="arthur STORM")
    assert storm["total"] == 1 and storm["items"][0]["prompt"].startswith("Arthur in the storm")
    assert (await gallery(lab, uid, q="100%"))["total"] == 0

    # What a person decided, and what serves as a reference.
    rejected = views[0]["id"]
    await lab.api.patch(f"/generation-outputs/{rejected}", json={"state": "rejected"})
    assert rejected not in ids(await gallery(lab, uid))
    assert ids(await gallery(lab, uid, state="rejected")) == [rejected]
    for output, approve in ((views[1], True), (views[2], False)):
        r = await lab.api.post(
            f"/generation-outputs/{output['id']}/promote",
            json={"role": "view", "approve": approve},
            headers=key(),
        )
        assert r.status_code == 201, r.text
    assert ids(await gallery(lab, uid, use="reference")) == [views[1]["id"]]
    # The chosen concept is proposed too (step 5).
    proposed = {views[2]["id"], concepts[0]["id"]}
    assert set(ids(await gallery(lab, uid, use="proposed"))) == proposed
    assert views[1]["id"] not in ids(await gallery(lab, uid, use="free"))

    # Model, media, cost and day.
    assert (await gallery(lab, uid, backend_id="fal.other"))["total"] == 0
    assert (await gallery(lab, uid, media="video"))["total"] == 0
    assert (await gallery(lab, uid, cost_min=0.5))["total"] == 0
    assert (await gallery(lab, uid, cost_min=0.4, cost_max=0.4))["total"] == 9
    tomorrow = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    assert (await gallery(lab, uid, since=tomorrow))["total"] == 0
    assert (await gallery(lab, uid, until=tomorrow))["total"] == 9


async def test_more_like_this_finds_the_same_character_first(
    lab: Lab, db: Database, object_store: ObjectStore
) -> None:
    """Acceptance of L2-11, with the fake embedder."""
    uid, _, concepts, views = await with_views(lab, db, object_store)
    _, zoe_concept, zoe = await journey(lab, db, object_store, uid, "Zoé")
    elsewhere = await universe(lab.api)
    await journey(lab, db, object_store, elsewhere, "Arthur")
    lab.app.state.embedder = embedder = FingerprintEmbedder(usd_per_image=0.001)

    asked = {"output_id": views[2]["id"]}
    estimate = (await lab.api.post("/gallery/similar/estimate", json=asked)).json()
    assert (estimate["method"], estimate["to_read"]) == ("image", 15)
    assert estimate["source"]["output"]["id"] == views[2]["id"]
    assert abs(estimate["estimated_usd"] - 0.015) < 1e-9 and embedder.calls == []

    r = await lab.api.post("/gallery/similar", json=asked)
    assert r.status_code == 200, r.text
    found = r.json()
    assert found["method"] == "image" and abs(found["cost_usd"] - 0.015) < 1e-9
    arthur = {concepts[0]["id"], *(v["id"] for v in views)} - {views[2]["id"]}
    order = ids(found)
    assert set(order[: len(arthur)]) == arthur
    assert {zoe_concept["id"], *(v["id"] for v in zoe)} <= set(order[len(arthur) :])
    assert len(order) == 14  # nothing of the other universe, not the image itself
    likeness = [i["likeness"] for i in found["items"]]
    assert likeness == sorted(likeness, reverse=True) and likeness[0] > 0.8 > likeness[-1]

    # Read once: a second search, from another image, is free; a rejected one is left out.
    await lab.api.patch(f"/generation-outputs/{zoe[0]['id']}", json={"state": "rejected"})
    asked = {"output_id": zoe[1]["id"]}
    assert (await lab.api.post("/gallery/similar/estimate", json=asked)).json()["to_read"] == 0
    again = (await lab.api.post("/gallery/similar", json=asked)).json()
    assert again["cost_usd"] == 0 and zoe[0]["id"] not in ids(again)
    assert set(ids(again)[:5]) == {zoe_concept["id"], *(v["id"] for v in zoe[2:])}
    async with db.session() as s:
        paid = await s.scalars(
            select(models.CostLedgerEntry.units).where(
                models.CostLedgerEntry.provider == embedder.model,
                models.CostLedgerEntry.kind == "settlement",
            )
        )
        assert [float(u) for u in paid] == [15]


async def test_without_an_embedder_the_words_answer_and_it_says_so(
    lab: Lab, db: Database, object_store: ObjectStore
) -> None:
    uid, _, concepts, views = await with_views(lab, db, object_store)
    _, _, zoe = await journey(lab, db, object_store, uid, "Zoé")
    asked = {"output_id": views[2]["id"]}
    estimate = (await lab.api.post("/gallery/similar/estimate", json=asked)).json()
    assert (estimate["method"], estimate["estimated_usd"], estimate["to_read"]) == ("words", 0, 0)
    found = (await lab.api.post("/gallery/similar", json=asked)).json()
    arthur = {*(c["id"] for c in concepts), *(v["id"] for v in views)} - {views[2]["id"]}
    assert found["method"] == "words" and set(ids(found)[:7]) == arthur
    assert all(i["likeness"] is None for i in found["items"])
    # The same view of the other character is the closest of hers.
    assert ids(found)[7] == zoe[2]["id"]
    r = await lab.api.post("/gallery/similar", json={"output_id": str(uuid.uuid4())})
    assert r.status_code == 404


async def test_filters_are_kept_under_a_name(lab: Lab) -> None:
    uid = await universe(lab.api)
    path = f"/universes/{uid}/saved-filters"
    entity = str(uuid.uuid4())
    body = {"name": "  Arthur  gardées ", "filters": {"entity": [entity], "state": "kept"}}
    made = await lab.api.post(path, json=body, headers=key())
    assert made.status_code == 201, made.text
    assert made.json()["name"] == "Arthur gardées"
    assert (made.json()["filters"]["entity"], made.json()["filters"]["state"]) == ([entity], "kept")
    again = await lab.api.post(path, json=body, headers=key())
    assert (again.status_code, again.json()["field"]) == (409, "name")
    for bad in ({"name": " ", "filters": {}}, {"name": "x", "filters": {"colour": "red"}}):
        assert (await lab.api.post(path, json=bad, headers=key())).status_code == 422
    assert [f["name"] for f in (await lab.api.get(path)).json()["items"]] == ["Arthur gardées"]
    gone = await lab.api.delete(f"/saved-filters/{made.json()['id']}")
    assert gone.status_code == 204
    assert (await lab.api.get(path)).json()["items"] == []
    assert (await lab.api.delete(f"/saved-filters/{made.json()['id']}")).status_code == 404
    r = await lab.api.post(f"/universes/{uuid.uuid4()}/saved-filters", json=body, headers=key())
    assert r.status_code == 404
