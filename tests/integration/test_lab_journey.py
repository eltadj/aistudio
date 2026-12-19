"""L1-07: the guided journey of a new character (docs/plan.md 17.7, steps 1 to 9).

The journey step persists on the exploration; outputs carry their metadata (`attrs`, the
archivist's `detected`) and their tags, edited one by one or on a selection; choosing a
concept makes it the draft's main image and a candidate anchor reference.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from studio_core.assets import ObjectStore
from studio_core.db import models
from studio_core.db.session import Database
from tests.integration.conftest import Lab
from tests.integration.test_lab_api import exploration, image_spec, key, launch, run, universe

pytestmark = pytest.mark.integration


async def outputs_of(lab: Lab, db: Database, store: ObjectStore, eid: str, n: int) -> list[dict]:
    r = await launch(lab.api, eid, image_spec(n), confirm_usd=10)
    assert r.status_code == 202, r.text
    gen = r.json()
    await run(lab, db, store, gen["id"])
    detail = (await lab.api.get(f"/generations/{gen['id']}")).json()
    found: list[dict] = detail["outputs"]
    return found


async def test_the_journey_step_is_kept_on_the_exploration(lab: Lab) -> None:
    uid = await universe(lab.api)
    arthur = await exploration(lab.api, uid, title="Arthur")
    assert arthur["step"] is None and arthur["concept_asset_id"] is None

    r = await lab.api.patch(f"/explorations/{arthur['id']}", json={"step": 7}, headers=key())
    assert r.status_code == 200, r.text
    assert r.json()["step"] == 7
    assert (await lab.api.get(f"/explorations/{arthur['id']}")).json()["step"] == 7
    listed = (await lab.api.get(f"/universes/{uid}/explorations")).json()["items"]
    assert [(e["id"], e["step"]) for e in listed] == [(arthur["id"], 7)]
    for bad in (0, 15):
        r = await lab.api.patch(f"/explorations/{arthur['id']}", json={"step": bad})
        assert r.status_code == 422, r.text
    # Another change leaves the step alone.
    r = await lab.api.patch(f"/explorations/{arthur['id']}", json={"title": "Arthur Penn"})
    assert (r.json()["title"], r.json()["step"]) == ("Arthur Penn", 7)


async def test_metadata_and_suggestions_of_an_output(
    lab: Lab, db: Database, object_store: ObjectStore
) -> None:
    uid = await universe(lab.api)
    arthur = await exploration(lab.api, uid, title="Arthur")
    [out] = await outputs_of(lab, db, object_store, arthur["id"], 1)
    assert out["attrs"]["view_yaw"] is None and out["detected_attrs"] is None

    r = await lab.api.patch(
        f"/generation-outputs/{out['id']}",
        json={"attrs": {"view_yaw": 45, "expression": "joy", "preset": "three_quarter_right"}},
    )
    assert r.status_code == 200, r.text
    attrs = r.json()["attrs"]
    assert (attrs["view_yaw"], attrs["expression"], attrs["preset"]) == (
        45,
        "joy",
        "three_quarter_right",
    )
    # Only the fields given change; a null clears one.
    r = await lab.api.patch(
        f"/generation-outputs/{out['id']}", json={"attrs": {"expression": None}}
    )
    assert (r.json()["attrs"]["view_yaw"], r.json()["attrs"]["expression"]) == (45, None)
    for bad in ({"view_yaw": 200}, {"lighting": "noon"}, {"colour": "red"}):
        r = await lab.api.patch(f"/generation-outputs/{out['id']}", json={"attrs": bad})
        assert r.status_code == 422, (bad, r.text)

    # The archivist's suggestions (stored by /assist/suggest-tags), then accepted or refused.
    async with db.session() as s:
        row = await s.get(models.GenerationOutput, uuid.UUID(out["id"]))
        assert row is not None
        row.suggested_tags = ["nuit", "trois-quarts", "pull moutarde"]
        row.attrs = {**row.attrs, "detected": {"view_yaw": 30, "framing": "medium"}}
    shown = (await lab.api.get(f"/generations/{out['generation_id']}")).json()["outputs"][0]
    assert shown["suggested_tags"] == ["nuit", "trois-quarts", "pull moutarde"]
    assert (shown["detected_attrs"]["view_yaw"], shown["detected_attrs"]["framing"]) == (
        30,
        "medium",
    )
    assert shown["attrs"]["view_yaw"] == 45  # what is known stays apart from what was seen

    r = await lab.api.patch(
        f"/generation-outputs/{out['id']}",
        json={"tags": ["trois-quarts"], "suggested_tags": ["pull moutarde"]},  # nuit refused
    )
    assert (r.json()["tags"], r.json()["suggested_tags"]) == (["trois-quarts"], ["pull moutarde"])
    assert r.json()["detected_attrs"]["view_yaw"] == 30
    r = await lab.api.patch(f"/generation-outputs/{out['id']}", json={"attrs": {"view_yaw": -45}})
    assert r.json()["detected_attrs"]["framing"] == "medium"  # an edit keeps what was detected


async def test_a_grouped_edit_changes_the_whole_selection_or_nothing(
    lab: Lab, db: Database, object_store: ObjectStore
) -> None:
    uid = await universe(lab.api)
    arthur = await exploration(lab.api, uid, title="Arthur")
    first, second, third = await outputs_of(lab, db, object_store, arthur["id"], 3)
    await lab.api.patch(
        f"/generation-outputs/{first['id']}",
        json={"tags": ["face", "nuit"], "suggested_tags": ["pluie"], "attrs": {"view_yaw": 0}},
    )

    r = await lab.api.post(
        "/generation-outputs/bulk",
        json={
            "output_ids": [second["id"], first["id"]],
            "add_tags": ["Pluie", "doux"],
            "remove_tags": ["NUIT"],
            "attrs": {"expression": "neutral"},
        },
        headers=key(),
    )
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert [i["id"] for i in items] == [second["id"], first["id"]]
    assert items[0]["tags"] == ["Pluie", "doux"]
    assert items[1]["tags"] == ["face", "Pluie", "doux"]  # nuit removed whatever the case
    assert items[1]["suggested_tags"] == []  # an added tag leaves the suggestions
    assert items[1]["attrs"]["view_yaw"] == 0  # only the fields given change
    assert {i["attrs"]["expression"] for i in items} == {"neutral"}

    r = await lab.api.post(
        "/generation-outputs/bulk",
        json={"output_ids": [third["id"], str(uuid.uuid4())], "add_tags": ["perdu"]},
        headers=key(),
    )
    assert r.status_code == 404, r.text
    third_now = (await lab.api.get(f"/generations/{third['generation_id']}")).json()["outputs"]
    assert next(o for o in third_now if o["id"] == third["id"])["tags"] == []  # nothing changed
    r = await lab.api.post(
        "/generation-outputs/bulk",
        json={"output_ids": [third["id"]], "attrs": {"view_yaw": 400}},
        headers=key(),
    )
    assert r.status_code == 422, r.text


async def test_choosing_a_concept_gives_the_draft_its_image_and_a_candidate_anchor(
    lab: Lab, db: Database, object_store: ObjectStore
) -> None:
    uid = await universe(lab.api)
    arthur = await exploration(lab.api, uid, title="Arthur")
    first, second = await outputs_of(lab, db, object_store, arthur["id"], 2)

    r = await lab.api.post(
        f"/explorations/{arthur['id']}/concept", json={"output_id": first["id"]}, headers=key()
    )
    assert r.status_code == 200, r.text
    chosen = r.json()
    assert chosen["exploration"]["concept_asset_id"] == first["asset"]["id"]
    assert chosen["output"]["state"] == "kept"
    item = chosen["capsule_item"]
    assert (item["role"], item["status"], item["is_anchor"]) == ("anchor", "candidate", False)
    assert item["asset"]["id"] == first["asset"]["id"]
    entity = (await lab.api.get(f"/entities/{arthur['entity_id']}")).json()
    assert entity["entity"]["thumbnail_asset_id"] == first["asset"]["id"]

    # Choosing again the same concept changes nothing; another one retires the first.
    again = await lab.api.post(
        f"/explorations/{arthur['id']}/concept", json={"output_id": first["id"]}, headers=key()
    )
    assert again.json()["capsule_item"]["id"] == item["id"]
    other = await lab.api.post(
        f"/explorations/{arthur['id']}/concept", json={"output_id": second["id"]}, headers=key()
    )
    assert other.status_code == 200, other.text
    assert other.json()["exploration"]["concept_asset_id"] == second["asset"]["id"]
    async with db.session() as s:
        ci = models.CapsuleItem
        rows = (
            await s.execute(
                select(ci.asset_id, ci.status, ci.source_output_id).where(
                    ci.entity_id == uuid.UUID(arthur["entity_id"])
                )
            )
        ).all()
    assert sorted((str(a), st, str(o)) for a, st, o in rows) == sorted(
        [
            (first["asset"]["id"], "retired", first["id"]),
            (second["asset"]["id"], "candidate", second["id"]),
        ]
    )

    # An output of another exploration, or an exploration without an entity: refused.
    elsewhere = await exploration(lab.api, uid, title="Zoé")
    r = await lab.api.post(
        f"/explorations/{elsewhere['id']}/concept", json={"output_id": first["id"]}, headers=key()
    )
    assert r.status_code == 404, r.text
    free = await exploration(lab.api, uid, kind="free")
    [loose] = await outputs_of(lab, db, object_store, free["id"], 1)
    r = await lab.api.post(
        f"/explorations/{free['id']}/concept", json={"output_id": loose["id"]}, headers=key()
    )
    assert r.status_code == 422, r.text


async def test_a_sheet_needs_a_concept_known_sets_and_a_confirmation(
    lab: Lab, db: Database, object_store: ObjectStore
) -> None:
    uid = await universe(lab.api)
    arthur = await exploration(lab.api, uid, title="Arthur")
    base = f"/explorations/{arthur['id']}/character-sheet"
    r = await lab.api.post(f"{base}/estimate", json={"backend_id": "fake.image"})
    assert r.status_code == 409, r.text  # choose a concept first

    [concept] = await outputs_of(lab, db, object_store, arthur["id"], 1)
    await lab.api.post(
        f"/explorations/{arthur['id']}/concept", json={"output_id": concept["id"]}, headers=key()
    )
    for bad in (
        [{"set": "hats"}],
        [{"set": "views"}, {"set": "views"}],
        [{"set": "views", "extra": ["dos courbé"]}],  # views take no added cell
        [{"set": "expressions", "extra": ["x" * 41]}],
    ):
        r = await lab.api.post(f"{base}/estimate", json={"backend_id": "fake.image", "sets": bad})
        assert r.status_code == 422, (bad, r.text)
    r = await lab.api.post(f"{base}/estimate", json={"backend_id": "fake.video"})
    assert r.status_code == 422, r.text  # a sheet is made of images

    # 0.4 $ an image: views (2.4 $) and poses (2 $) need a confirmation of their total.
    sets = [{"set": "views"}, {"set": "poses"}]
    r = await lab.api.post(f"{base}/estimate", json={"backend_id": "fake.image", "sets": sets})
    assert (r.json()["estimated_usd"], r.json()["requires_confirmation"]) == (4.4, True)
    r = await lab.api.post(
        base, json={"backend_id": "fake.image", "sets": sets, "confirm_usd": 4}, headers=key()
    )
    assert r.status_code == 409 and r.json()["code"] == "confirmation_required"
    assert lab.launcher.sheets == []
    r = await lab.api.post(
        base, json={"backend_id": "fake.image", "sets": sets, "confirm_usd": 4.4}, headers=key()
    )
    assert r.status_code == 202, r.text
    sheet = r.json()
    assert [(g["status"], g["n_outputs"], g["sheet"]["set"]) for g in sheet["generations"]] == [
        ("queued", 6, "views"),
        ("queued", 5, "poses"),
    ]
    [(sheet_id, generation_ids)] = lab.launcher.sheets
    assert str(sheet_id) == sheet["sheet_id"]
    assert [str(g) for g in generation_ids] == [g["id"] for g in sheet["generations"]]

    r = await lab.api.post(f"/character-sheets/{sheet_id}/pause")
    assert r.status_code == 202 and lab.launcher.signals == [(sheet_id, "pause")]
    assert (await lab.api.post(f"/character-sheets/{sheet_id}/stop")).status_code == 422

    # Temporal down: the sheet's generations fail at once and the key can be used again.
    lab.launcher.down = True
    again = key()
    r = await lab.api.post(
        base,
        json={"backend_id": "fake.image", "sets": [{"set": "views"}], "confirm_usd": 2.4},
        headers=again,
    )
    assert r.status_code == 503, r.text
    async with db.session() as s:
        g = models.Generation
        failed = (
            await s.scalars(select(g.status).where(g.sheet.is_not(None), g.status == "failed"))
        ).all()
    assert failed == ["failed"]
