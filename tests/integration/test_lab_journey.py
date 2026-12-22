"""L1-07: the guided journey of a new character (docs/plan.md 17.7, steps 1 to 9).

The journey step persists on the exploration; outputs carry their metadata (`attrs`, the
archivist's `detected`) and their tags, edited one by one or on a selection; choosing a
concept makes it the draft's main image and a candidate anchor reference.
"""

from __future__ import annotations

import uuid
from typing import Any, cast

import httpx
import pytest
from sqlalchemy import delete, select

from services.api.main import create_app
from studio_core.assets import ObjectStore
from studio_core.db import models
from studio_core.db.session import Database
from tests.conftest import make_settings, make_token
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
    # One generation of one image per cell (ADR 0008), set by set.
    made = [
        (g["status"], g["n_outputs"], g["sheet"]["set"], [c["key"] for c in g["sheet"]["cells"]])
        for g in sheet["generations"]
    ]
    assert made[:2] == [
        ("queued", 1, "views", ["front"]),
        ("queued", 1, "views", ["three_quarter_left"]),
    ]
    assert [m[2] for m in made] == ["views"] * 6 + ["poses"] * 5
    assert {m[1] for m in made} == {1} and all(len(m[3]) == 1 for m in made)
    prompts = [g["prompt"] for g in sheet["generations"]]
    assert "back view" in prompts[5] and "front view" not in prompts[5]
    assert all("no grid" in p and "@Image1" in p for p in prompts)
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
    assert failed == ["failed"] * 6  # every cell of the views


async def test_a_person_keeps_replaces_and_clears_the_image_of_a_cell(
    lab: Lab, db: Database, object_store: ObjectStore
) -> None:
    """ST-14: a cell keeps the image a person chose; a suspicious one needs a confirmation."""
    uid = await universe(lab.api)
    arthur = await exploration(lab.api, uid, title="Arthur")
    concept, spare = await outputs_of(lab, db, object_store, arthur["id"], 2)
    await lab.api.post(
        f"/explorations/{arthur['id']}/concept", json={"output_id": concept["id"]}, headers=key()
    )
    base = f"/explorations/{arthur['id']}/character-sheet"
    r = await lab.api.post(
        base,
        json={
            "backend_id": "fake.image",
            "sets": [{"set": "expressions", "only": ["joy", "anger"]}],
            "confirm_usd": 0.8,
        },
        headers=key(),
    )
    assert r.status_code == 202, r.text
    outs = []
    for g in r.json()["generations"]:
        await run(lab, db, object_store, g["id"])
        [o] = (await lab.api.get(f"/generations/{g['id']}")).json()["outputs"]
        outs.append(o)
    joy, anger = outs
    # Read when stored: one subject each, and not a copy of the other.
    for o in outs:
        assert o["composition"]["suspect"] is None and o["composition"]["duplicate_of"] is None
    assert o["attrs"]["expression"] == "anger" and o["attrs"]["preset"] == "expressions.anger"

    # Kept by a person; an agent may not.
    agent = {"Authorization": f"Bearer {make_token(act={'sub': 'agent:archivist'})}"}
    cell = f"{base}/cells/expressions/joy"
    r = await lab.api.put(cell, json={"output_id": joy["id"]}, headers=agent)
    assert r.status_code == 403, r.text
    r = await lab.api.put(cell, json={"output_id": joy["id"]})
    assert r.status_code == 200, r.text
    assert (r.json()["set"], r.json()["cell"], r.json()["output_id"]) == (
        "expressions",
        "joy",
        joy["id"],
    )
    # Replaced by the spare concept: it takes the cell's metadata and is kept.
    r = await lab.api.put(cell, json={"output_id": spare["id"]})
    assert r.status_code == 200, r.text
    taken = (await lab.api.get(f"/generations/{spare['generation_id']}")).json()["outputs"]
    spare_now = next(o for o in taken if o["id"] == spare["id"])
    assert (spare_now["attrs"]["expression"], spare_now["attrs"]["preset"], spare_now["state"]) == (
        "joy",
        "expressions.joy",
        "kept",
    )
    listed = (await lab.api.get(f"{base}/cells")).json()["items"]
    assert [(c["cell"], c["output_id"]) for c in listed] == [("joy", spare["id"])]

    # A grid, several silhouettes, a near copy or an old sheet need a confirmation.
    async with db.session() as s:
        row = await s.get(models.GenerationOutput, uuid.UUID(anger["id"]))
        assert row is not None
        row.scores = {"composition": {**row.scores["composition"], "suspect": "grid", "columns": 3}}
        gen = await s.get(models.Generation, uuid.UUID(anger["generation_id"]))
        assert gen is not None and gen.sheet is not None
        gen.sheet = {**gen.sheet, "cells": [*gen.sheet["cells"], gen.sheet["cells"][0]]}
    other = f"{base}/cells/expressions/anger"
    r = await lab.api.put(other, json={"output_id": anger["id"]})
    assert r.status_code == 409 and r.json()["code"] == "cell_check_required", r.text
    assert {i["code"] for i in r.json()["issues"]} == {"grid", "old_sheet"}
    # An old sheet's image is no reference until a person kept it for a cell.
    r = await lab.api.post(
        f"/entities/{arthur['entity_id']}/capsule/promote", json={"output_ids": [anger["id"]]}
    )
    assert r.status_code == 422 and "old sheet" in r.text, r.text
    r = await lab.api.put(other, json={"output_id": anger["id"], "confirm": True})
    assert r.status_code == 200, r.text

    # What an image read before ST-25 was said to copy is not asked again: only a reading fine
    # enough to tell two expressions apart counts (`detail`).
    async with db.session() as s:
        row = await s.get(models.GenerationOutput, uuid.UUID(anger["id"]))
        assert row is not None
        read = dict(row.scores["composition"])
        assert len(read["detail"]) == 2 * 32 * 32
        fine = {**read, "suspect": None, "columns": 1, "duplicate_of": joy["id"]}
        row.scores = {"composition": {k: v for k, v in fine.items() if k != "detail"}}
    shown = f"/generations/{anger['generation_id']}"
    [o] = (await lab.api.get(shown)).json()["outputs"]
    assert o["composition"]["duplicate_of"] is None
    async with db.session() as s:
        row = await s.get(models.GenerationOutput, uuid.UUID(anger["id"]))
        assert row is not None
        row.scores = {"composition": fine}
    [o] = (await lab.api.get(shown)).json()["outputs"]
    assert o["composition"]["duplicate_of"] == joy["id"]
    r = await lab.api.put(other, json={"output_id": anger["id"]})
    assert {i["code"] for i in r.json()["issues"]} == {"duplicate", "old_sheet"}, r.text

    # Cleared: the image stays in the exploration.
    assert (await lab.api.delete(cell)).status_code == 204
    assert (await lab.api.delete(cell)).status_code == 404
    listed = (await lab.api.get(f"{base}/cells")).json()["items"]
    assert [c["cell"] for c in listed] == ["anger"]
    for bad, status in (("hats/joy", 422), ("expressions/nope", 404)):
        r = await lab.api.put(f"{base}/cells/{bad}", json={"output_id": joy["id"]})
        assert r.status_code == status, (bad, r.text)


async def test_approving_a_cell_makes_it_an_approved_reference_that_survives_a_restart(
    lab: Lab, db: Database, object_store: ObjectStore, migrated_url: str
) -> None:
    """ST-15: one gesture keeps the image for the cell and approves it into the capsule; a new
    image approved for the cell retires the former reference, never an anchor; a new app on the
    same database (a redeploy) and a new login show the same references."""
    uid = await universe(lab.api)
    arthur = await exploration(lab.api, uid, title="Arthur")
    concept, spare = await outputs_of(lab, db, object_store, arthur["id"], 2)
    await lab.api.post(
        f"/explorations/{arthur['id']}/concept", json={"output_id": concept["id"]}, headers=key()
    )
    base = f"/explorations/{arthur['id']}/character-sheet"
    r = await lab.api.post(
        base,
        json={
            "backend_id": "fake.image",
            "sets": [{"set": "views", "only": ["front", "back"]}],
            "confirm_usd": 0.8,
        },
        headers=key(),
    )
    assert r.status_code == 202, r.text
    outs = []
    for g in r.json()["generations"]:
        await run(lab, db, object_store, g["id"])
        [o] = (await lab.api.get(f"/generations/{g['id']}")).json()["outputs"]
        outs.append(o)
    front, back = outs
    entity = arthur["entity_id"]

    agent = {"Authorization": f"Bearer {make_token(act={'sub': 'agent:archivist'})}"}
    r = await lab.api.post(
        f"{base}/cells/views/front/approve", json={"output_id": front["id"]}, headers=agent
    )
    assert r.status_code == 403, r.text
    r = await lab.api.post(f"{base}/cells/views/front/approve", json={"output_id": front["id"]})
    assert r.status_code == 200, r.text
    done = r.json()
    assert done["choice"]["output_id"] == front["id"] and done["retired"] == []
    item = done["item"]
    assert (item["status"], item["role"], item["view_yaw"], item["source_output_id"]) == (
        "approved",
        "view",
        0,
        front["id"],
    )
    # Again: nothing new, the same approved reference.
    r = await lab.api.post(f"{base}/cells/views/front/approve", json={"output_id": front["id"]})
    assert r.status_code == 200 and r.json()["item"]["id"] == item["id"], r.text

    # The back view was proposed earlier: approving the cell approves that candidate.
    r = await lab.api.post(f"/entities/{entity}/capsule/promote", json={"output_ids": [back["id"]]})
    assert r.status_code == 201, r.text
    [candidate] = r.json()["items"]
    r = await lab.api.post(f"{base}/cells/views/back/approve", json={"output_id": back["id"]})
    assert r.status_code == 200 and r.json()["item"]["id"] == candidate["id"], r.text
    assert r.json()["item"]["status"] == "approved"

    # Another image for the front cell: it becomes the front reference, the former one retires.
    r = await lab.api.post(f"{base}/cells/views/front/approve", json={"output_id": spare["id"]})
    assert r.status_code == 200, r.text
    assert r.json()["retired"] == [item["id"]]
    assert (
        r.json()["item"]["view_yaw"] == 0 and r.json()["item"]["attrs"]["preset"] == "views.front"
    )
    # An anchor is never retired that way.
    r = await lab.api.post(
        f"/capsule-items/{r.json()['item']['id']}/approve", json={"anchor": True}
    )
    assert r.status_code == 200 and r.json()["is_anchor"], r.text
    r = await lab.api.post(f"{base}/cells/views/front/approve", json={"output_id": front["id"]})
    assert r.status_code == 200 and r.json()["retired"] == [], r.text

    # « Garder l’ancienne » (ST-25): the same image again dates the choice after the new version.
    chosen_at = r.json()["choice"]["chosen_at"]
    r = await lab.api.post(f"{base}/cells/views/front/approve", json={"output_id": front["id"]})
    assert r.status_code == 200 and r.json()["choice"]["chosen_at"] > chosen_at, r.text
    # « Ne plus valider » (ST-25) takes the image out of the references too; validated again, it
    # is a reference again.
    assert (await lab.api.delete(f"{base}/cells/views/back")).status_code == 204
    items = (await lab.api.get(f"/entities/{entity}/capsule")).json()["items"]
    assert back["id"] not in {i["source_output_id"] for i in items}  # the live ones only
    r = await lab.api.post(f"{base}/cells/views/back/approve", json={"output_id": back["id"]})
    assert r.status_code == 200 and r.json()["item"]["status"] == "approved", r.text
    # Made again: the new image takes the place of the one validated, one reference a cell, also
    # when that one was approved among the references without being kept here.
    async with db.session() as s:
        await s.execute(delete(models.SheetChoice).where(models.SheetChoice.cell_key == "back"))

    async def back_again() -> dict[str, Any]:
        r = await lab.api.post(
            base,
            json={
                "backend_id": "fake.image",
                "sets": [{"set": "views", "only": ["back"]}],
                "confirm_usd": 0.4,
            },
            headers=key(),
        )
        [g] = r.json()["generations"]
        await run(lab, db, object_store, g["id"])
        [made] = (await lab.api.get(f"/generations/{g['id']}")).json()["outputs"]
        return cast(dict[str, Any], made)

    again = await back_again()
    # The same picture as before (the fakes repeat themselves), but of the same cell: no doubt.
    assert again["asset"]["sha256"] == back["asset"]["sha256"]
    assert again["composition"]["duplicate_of"] is None
    r = await lab.api.post(f"{base}/cells/views/back/approve", json={"output_id": again["id"]})
    assert r.status_code == 200 and r.json()["retired"] == [], r.text  # the same reference
    # From another concept, another picture.
    concept_url = f"/explorations/{arthur['id']}/concept"
    await lab.api.post(concept_url, json={"output_id": spare["id"]}, headers=key())
    other = await back_again()
    assert other["asset"]["sha256"] != back["asset"]["sha256"]
    r = await lab.api.post(f"{base}/cells/views/back/approve", json={"output_id": other["id"]})
    assert r.status_code == 200 and len(r.json()["retired"]) == 1, r.text
    r = await lab.api.post(f"{base}/cells/views/back/approve", json={"output_id": back["id"]})
    assert r.status_code == 200 and len(r.json()["retired"]) == 1, r.text
    # Never an anchor: the spare image keeps its place.
    r = await lab.api.post(f"{base}/cells/views/front/approve", json={"output_id": spare["id"]})
    assert r.status_code == 200, r.text
    assert (await lab.api.delete(f"{base}/cells/views/front")).status_code == 204
    r = await lab.api.post(f"{base}/cells/views/front/approve", json={"output_id": front["id"]})
    assert r.status_code == 200, r.text

    async def approved(client: httpx.AsyncClient) -> set[tuple[str, str]]:
        page = (await client.get(f"/entities/{entity}/capsule")).json()["items"]
        return {(i["asset"]["id"], i["role"]) for i in page if i["status"] == "approved"}

    before = await approved(lab.api)
    assert before == {
        (front["asset"]["id"], "view"),
        (back["asset"]["id"], "view"),
        (spare["asset"]["id"], "view"),
    }
    # A redeploy: a new app and a new database pool on the same database, and a new login.
    other_db = Database(migrated_url, pool_size=2)
    try:
        app = create_app(settings=make_settings(migrated_url), db=other_db, store=object_store)
        fresh = {"Authorization": f"Bearer {make_token(ttl_s=600)}"}
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test/api/v1", headers=fresh
        ) as client:
            assert await approved(client) == before
            cells = (await client.get(f"{base}/cells")).json()["items"]
            assert {(c["cell"], c["output_id"]) for c in cells} == {
                ("front", front["id"]),
                ("back", back["id"]),
            }
    finally:
        await other_db.dispose()
