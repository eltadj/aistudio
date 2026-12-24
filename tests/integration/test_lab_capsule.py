"""L1-08: references and capsule of a new character (docs/plan.md 17.7, steps 10 and 12).

Sheet outputs become candidate references with their role, metadata and tags; people approve
them one by one and mark the anchor (an agent may not: 403); the capsule build reports the
checklist, the identity coherence (fake fingerprint embedder, paid through BudgetGuard) and
stores the manifest of the next version: approved items only, the same SHA-256 for the same
approved items.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import uuid
from typing import Any

import pytest
from sqlalchemy import select

from studio_core.assets import FingerprintEmbedder, ObjectStore
from studio_core.config import SheetChecksConfig
from studio_core.db import models
from studio_core.db.session import Database
from studio_core.lab.sheet_checks import Composition, Raster, analyse
from tests.conftest import make_token
from tests.integration.conftest import Lab
from tests.integration.test_lab_api import exploration, key, run, universe
from tests.integration.test_lab_journey import outputs_of

pytestmark = pytest.mark.integration

# Capsule angles are normalised to [-180, 180): the back view is -180.
VIEW_YAWS = [0, -45, 45, -90, 90, -180]
AGENT = {"Authorization": f"Bearer {make_token(act={'sub': 'agent:archivist'})}"}


async def with_views(
    lab: Lab, db: Database, store: ObjectStore
) -> tuple[str, dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    """A character with two concepts (the first chosen) and a sheet of 6 views, made."""
    uid = await universe(lab.api)
    arthur = await exploration(lab.api, uid, title="Arthur")
    concepts = await outputs_of(lab, db, store, arthur["id"], 2)
    r = await lab.api.post(
        f"/explorations/{arthur['id']}/concept",
        json={"output_id": concepts[0]["id"]},
        headers=key(),
    )
    assert r.status_code == 200, r.text
    r = await lab.api.post(
        f"/explorations/{arthur['id']}/character-sheet",
        json={"backend_id": "fake.image", "sets": [{"set": "views"}], "confirm_usd": 2.4},
        headers=key(),
    )
    assert r.status_code == 202, r.text
    views = []
    for generation in r.json()["generations"]:  # one per view, in order (ADR 0008)
        await run(lab, db, store, generation["id"])
        [view] = (await lab.api.get(f"/generations/{generation['id']}")).json()["outputs"]
        views.append(view)
    return uid, arthur, concepts, views


async def capsule(lab: Lab, entity_id: str, **query: Any) -> list[dict[str, Any]]:
    r = await lab.api.get(f"/entities/{entity_id}/capsule", params={"limit": 100, **query})
    assert r.status_code == 200, r.text
    items: list[dict[str, Any]] = r.json()["items"]
    return items


async def build(lab: Lab, entity_id: str, **body: Any) -> dict[str, Any]:
    r = await lab.api.post(f"/entities/{entity_id}/capsule/build", json=body)
    assert r.status_code == 200, r.text
    found: dict[str, Any] = r.json()
    return found


async def test_sheet_outputs_become_candidates_with_their_role_metadata_and_tags(
    lab: Lab, db: Database, object_store: ObjectStore
) -> None:
    uid, arthur, concepts, views = await with_views(lab, db, object_store)
    eid = arthur["entity_id"]
    tagged = await lab.api.patch(
        f"/generation-outputs/{views[0]['id']}", json={"tags": ["pull-moutarde"]}
    )
    assert tagged.status_code == 200, tagged.text

    r = await lab.api.post(
        f"/entities/{eid}/capsule/promote",
        json={"output_ids": [v["id"] for v in views]},
        headers=key(),
    )
    assert r.status_code == 201, r.text
    promoted = r.json()["items"]
    assert [(i["role"], i["status"], i["view_yaw"]) for i in promoted] == [
        ("view", "candidate", yaw) for yaw in VIEW_YAWS
    ]
    assert [i["source_output_id"] for i in promoted] == [v["id"] for v in views]
    assert promoted[0]["tags"] == ["pull-moutarde"]
    assert promoted[3]["attrs"]["preset"] == "views.profile_left"
    assert promoted[3]["attrs"]["framing"] == "wide"

    # Twice the same output: refused, and nothing of the batch is kept.
    r = await lab.api.post(
        f"/entities/{eid}/capsule/promote",
        json={"output_ids": [concepts[1]["id"], views[0]["id"]]},
        headers=key(),
    )
    assert r.status_code == 422, r.text  # a concept comes from no sheet: say its role
    r = await lab.api.post(f"/generation-outputs/{views[0]['id']}/promote", json={}, headers=key())
    assert r.status_code == 409, r.text

    # Outside a sheet the role is said; corrections to the metadata come along.
    r = await lab.api.post(
        f"/generation-outputs/{concepts[1]['id']}/promote",
        json={"role": "view", "attrs": {"view_yaw": 30}},
        headers=key(),
    )
    assert r.status_code == 201, r.text
    assert (r.json()["role"], r.json()["view_yaw"]) == ("view", 30)

    # A rejected output, or an entity of another universe: refused.
    [extra] = await outputs_of(lab, db, object_store, arthur["id"], 1)
    await lab.api.patch(f"/generation-outputs/{extra['id']}", json={"state": "rejected"})
    r = await lab.api.post(
        f"/generation-outputs/{extra['id']}/promote", json={"role": "view"}, headers=key()
    )
    assert r.status_code == 422, r.text
    elsewhere = await exploration(lab.api, await universe(lab.api), title="Zoé")
    r = await lab.api.post(
        f"/generation-outputs/{views[1]['id']}/promote",
        json={"entity_id": elsewhere["entity_id"]},
        headers=key(),
    )
    assert r.status_code == 422, r.text

    # Correcting a reference: tags, angle (the column follows attrs.view_yaw).
    item = promoted[1]
    r = await lab.api.patch(
        f"/capsule-items/{item['id']}",
        json={"tags": ["dos", "dos", "nuit"], "attrs": {"view_yaw": -50, "lighting": "night"}},
    )
    assert r.status_code == 200, r.text
    assert (r.json()["tags"], r.json()["view_yaw"], r.json()["attrs"]["lighting"]) == (
        ["dos", "nuit"],
        -50,
        "night",
    )
    assert r.json()["attrs"]["preset"] == "views.three_quarter_left"

    # S16 lists the candidates waiting, with their entity.
    r = await lab.api.get("/capsule-items", params={"universe_id": uid, "limit": 50})
    assert r.status_code == 200, r.text
    waiting = r.json()["items"]
    assert {w["entity"]["name"] for w in waiting} == {"Arthur"}
    assert len(waiting) == 8  # the chosen concept (anchor), 6 views, the other concept
    assert {w["item"]["role"] for w in waiting} == {"anchor", "view"}


async def test_only_a_person_marks_an_anchor(
    lab: Lab, db: Database, object_store: ObjectStore
) -> None:
    _, arthur, _, _ = await with_views(lab, db, object_store)
    [anchor] = await capsule(lab, arthur["entity_id"], role="anchor")

    r = await lab.api.post(
        f"/capsule-items/{anchor['id']}/approve", json={"anchor": True}, headers={**AGENT, **key()}
    )
    assert r.status_code == 403, r.text
    r = await lab.api.post(
        f"/capsule-items/{anchor['id']}/retire",
        json={"reason": "pas lui"},
        headers={**AGENT, **key()},
    )
    assert r.status_code == 200, r.text  # a candidate anchor: not an anchor yet

    [_, concept] = await outputs_of(lab, db, object_store, arthur["id"], 2)
    r = await lab.api.post(
        f"/generation-outputs/{concept['id']}/promote", json={"role": "anchor"}, headers=key()
    )
    item = r.json()
    r = await lab.api.post(
        f"/capsule-items/{item['id']}/approve", json={"anchor": True}, headers=key()
    )
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["is_anchor"]) == ("approved", True)
    async with db.session() as s:
        reviewers = (
            await s.scalars(
                select(models.Review.reviewer).where(
                    models.Review.item_id.in_([uuid.UUID(anchor["id"]), uuid.UUID(item["id"])])
                )
            )
        ).all()
    assert sorted(reviewers) == ["agent:archivist", "creator@example.com"]
    r = await lab.api.post(
        f"/capsule-items/{item['id']}/retire", json={"reason": "x"}, headers={**AGENT, **key()}
    )
    assert r.status_code == 403, r.text

    bad = {"Authorization": f"Bearer {make_token(act={'sub': 'ghost'})}"}
    r = await lab.api.post(
        f"/capsule-items/{item['id']}/retire", json={"reason": "x"}, headers={**bad, **key()}
    )
    assert r.status_code == 401, r.text


async def test_the_build_checks_coverage_scores_identity_and_stores_a_stable_manifest(
    lab: Lab, db: Database, object_store: ObjectStore
) -> None:
    lab.app.state.embedder = FingerprintEmbedder(usd_per_image=0.001)
    _, arthur, concepts, views = await with_views(lab, db, object_store)
    eid = arthur["entity_id"]

    empty = await build(lab, eid)
    assert not empty["complete"]
    assert [(c["key"], c["covered"], c["needed"], c["ok"]) for c in empty["checks"]] == [
        ("anchor", 0, 1, False),
        ("views", 0, 6, False),
        ("expressions", 0, 4, False),
        ("in_set", 0, 2, False),
        ("voice", 0, 1, False),
    ]
    assert empty["manifest"]["items"] == [] and empty["manifest"]["version"] == 1
    # The candidate anchor was embedded (1 image) and is its own reference.
    assert (empty["embedded"], empty["cost_usd"]) == (1, 0.001)
    assert empty["coherence"]["reference"] == "candidate_anchors"

    r = await lab.api.post(
        f"/entities/{eid}/capsule/promote",
        json={"output_ids": [v["id"] for v in views]},
        headers=key(),
    )
    items = r.json()["items"]
    stranger = await lab.api.post(
        f"/generation-outputs/{concepts[1]['id']}/promote", json={"role": "view"}, headers=key()
    )
    [anchor] = await capsule(lab, eid, role="anchor")
    # Before the build: what it would embed (6 views + the stranger) and reserve.
    r = await lab.api.post(f"/entities/{eid}/capsule/build/estimate")
    assert r.status_code == 200, r.text
    estimate = r.json()
    assert (estimate["model"], estimate["pending"], estimate["estimated_usd"]) == (
        "fake-fingerprint",
        7,
        0.007,
    )
    assert not estimate["requires_confirmation"] and estimate["blocking"] is None
    for item in items:
        r = await lab.api.post(f"/capsule-items/{item['id']}/approve", json={}, headers=key())
        assert r.status_code == 200, r.text
    r = await lab.api.post(
        f"/capsule-items/{anchor['id']}/approve", json={"anchor": True}, headers=key()
    )
    assert r.status_code == 200, r.text

    done = await build(lab, eid)
    assert done["complete"]
    views_check = next(c for c in done["checks"] if c["key"] == "views")
    assert [s["key"] for s in views_check["slots"]] == [
        "front",
        "three_quarter_left",
        "three_quarter_right",
        "profile_left",
        "profile_right",
        "back",
    ]
    assert all(s["covered_by"] for s in views_check["slots"])
    # The last three are only advised.
    assert [c["ok"] for c in done["checks"]] == [True, True, False, False, False]
    # The views and the stranger were embedded now: 7 images at 0.001 $.
    assert (done["embedded"], done["cost_usd"]) == (7, 0.007)
    scores = {s["item_id"]: s for s in done["coherence"]["scores"]}
    assert done["coherence"]["reference"] == "anchors"
    for item in items:  # made from the anchor: the same identity
        assert scores[item["id"]]["identity"] > 0.75 and not scores[item["id"]]["below"]
    flagged = scores[stranger.json()["id"]]
    assert flagged["below"] and flagged["identity"] < 0.3

    manifest = done["manifest"]
    assert len(manifest["items"]) == 7  # approved only: 6 views and the anchor
    assert manifest["anchors"] == [anchor["asset"]["id"]]
    assert {i["role"] for i in manifest["items"]} == {"identity"}
    labels = {i["label"] for i in manifest["items"]}
    assert "Arthur, left profile" in labels and "Arthur" in labels
    async with db.session() as s:
        asset = await s.get(models.Asset, uuid.UUID(done["manifest_asset_id"]))
        assert asset is not None and asset.kind == "json"
        data = await object_store.get_bytes(asset.storage_key)
    assert hashlib.sha256(data).hexdigest() == done["manifest_sha256"]
    assert json.loads(data)["anchors"] == [anchor["asset"]["id"]]

    # Same approved items, same manifest; a new candidate changes nothing; nothing re-embedded.
    [late] = await outputs_of(lab, db, object_store, arthur["id"], 1)
    await lab.api.post(
        f"/generation-outputs/{late['id']}/promote", json={"role": "detail"}, headers=key()
    )
    again = await build(lab, eid)
    assert again["manifest_sha256"] == done["manifest_sha256"]
    assert again["manifest_asset_id"] == done["manifest_asset_id"]
    assert again["embedded"] == 1  # only the new candidate

    # What embedding cost is in cost_ledger, Lab scope, at the embedder's price.
    async with db.session() as s:
        cl = models.CostLedgerEntry
        rows = (
            await s.execute(
                select(cl.kind, cl.usd, cl.units).where(
                    cl.provider == "fake-fingerprint", cl.kind == "settlement"
                )
            )
        ).all()
    assert sorted((float(u), float(n)) for _, u, n in rows) == [
        (0.001, 1),
        (0.001, 1),
        (0.007, 7),
    ]

    # Retiring a view uncovers its cell and changes the manifest.
    await lab.api.post(
        f"/capsule-items/{items[5]['id']}/retire", json={"reason": "flou"}, headers=key()
    )
    after = await build(lab, eid)
    assert not after["complete"] and after["manifest_sha256"] != done["manifest_sha256"]
    views_check = next(c for c in after["checks"] if c["key"] == "views")
    assert [s["key"] for s in views_check["slots"] if s["covered_by"] is None] == ["back"]


async def test_without_an_embedder_the_build_reports_coverage_only(
    lab: Lab, db: Database, object_store: ObjectStore
) -> None:
    _, arthur, _, _ = await with_views(lab, db, object_store)
    r = await lab.api.post(f"/entities/{arthur['entity_id']}/capsule/build/estimate")
    assert (r.json()["model"], r.json()["pending"], r.json()["estimated_usd"]) == (None, 0, 0)
    found = await build(lab, arthur["entity_id"])
    # No score without an embedder; the images it would be measured against are named.
    coherence = found["coherence"]
    assert (coherence["model"], coherence["threshold"], coherence["scores"]) == (None, 0.75, [])
    r = await lab.api.get(f"/entities/{arthur['entity_id']}/capsule", params={"limit": 100})
    anchors = [i["id"] for i in r.json()["items"] if i["role"] == "anchor"]
    assert (coherence["reference"], coherence["compared_with"]) == ("candidate_anchors", anchors)
    assert len(anchors) == 1
    assert (found["embedded"], found["cost_usd"]) == (0, 0)
    assert found["manifest"]["embedding_model"] is None


async def test_missing_cells_can_be_made_alone(
    lab: Lab, db: Database, object_store: ObjectStore
) -> None:
    _, arthur, _, _ = await with_views(lab, db, object_store)
    base = f"/explorations/{arthur['id']}/character-sheet"
    r = await lab.api.post(
        f"{base}/estimate",
        json={"backend_id": "fake.image", "sets": [{"set": "views", "only": ["back", "front"]}]},
    )
    assert r.status_code == 200, r.text
    [planned] = r.json()["sets"]
    assert [c["key"] for c in planned["cells"]] == ["front", "back"]
    assert planned["estimated_usd"] == 0.8
    r = await lab.api.post(
        f"{base}/estimate",
        json={"backend_id": "fake.image", "sets": [{"set": "views", "only": ["top"]}]},
    )
    assert r.status_code == 422, r.text


async def test_any_image_is_added_to_the_references_and_approved_in_one_gesture(
    lab: Lab, db: Database, object_store: ObjectStore
) -> None:
    """ST-19: from any image, a person picks the entity and the role and approves at once; an
    image already proposed in that role is approved, an agent may not do it."""
    _, arthur, concepts, views = await with_views(lab, db, object_store)
    eid = arthur["entity_id"]

    # A Lab output, with a role and an expression said in the gesture.
    r = await lab.api.post(
        f"/generation-outputs/{concepts[1]['id']}/promote",
        json={"role": "expression", "attrs": {"expression": "joy"}, "approve": True},
        headers=key(),
    )
    assert r.status_code == 201, r.text
    item = r.json()
    assert (item["role"], item["status"], item["attrs"]["expression"]) == (
        "expression",
        "approved",
        "joy",
    )

    # A sheet view already proposed as a candidate: the same gesture approves it, no duplicate.
    r = await lab.api.post(f"/generation-outputs/{views[2]['id']}/promote", json={}, headers=key())
    candidate = r.json()
    assert candidate["status"] == "candidate"
    r = await lab.api.post(
        f"/generation-outputs/{views[2]['id']}/promote", json={"approve": True}, headers=key()
    )
    assert r.status_code == 201, r.text
    assert (r.json()["id"], r.json()["status"]) == (candidate["id"], "approved")
    again = await lab.api.post(
        f"/generation-outputs/{views[2]['id']}/promote", json={"approve": True}, headers=key()
    )
    assert (again.json()["id"], again.json()["status"]) == (candidate["id"], "approved")

    # Any stored image (here an output's asset, by its id) onto the entity, with its angle.
    r = await lab.api.post(
        f"/entities/{eid}/capsule",
        json={
            "asset_id": views[4]["asset"]["id"],
            "role": "view",
            "attrs": {"view_yaw": 90},
            "approve": True,
        },
        headers=key(),
    )
    assert r.status_code == 201, r.text
    assert (r.json()["status"], r.json()["view_yaw"]) == ("approved", 90)

    # An agent only proposes.
    r = await lab.api.post(
        f"/generation-outputs/{views[5]['id']}/promote",
        json={"approve": True},
        headers={**AGENT, **key()},
    )
    assert r.status_code == 403, r.text
    approved = await capsule(lab, eid, status="approved")
    assert {i["id"] for i in approved} >= {item["id"], candidate["id"]}
    assert views[5]["asset"]["id"] not in {i["asset"]["id"] for i in approved}


async def test_a_place_gets_its_perspectives_named_fixed_elements_and_a_complete_capsule(
    lab: Lab, db: Database, object_store: ObjectStore
) -> None:
    """ST-20: after its concept, a place has a sheet of perspectives and fixed elements a
    person names; approved, they fill its own checklist, without a voice or an expression."""
    uid = await universe(lab.api)
    place = await exploration(lab.api, uid, kind="location", title="La Lavomatique")
    eid, base = place["entity_id"], f"/explorations/{place['id']}/character-sheet"
    [concept] = await outputs_of(lab, db, object_store, place["id"], 1)
    r = await lab.api.post(
        f"/explorations/{place['id']}/concept", json={"output_id": concept["id"]}, headers=key()
    )
    assert r.status_code == 200, r.text

    r = await lab.api.post(f"{base}/estimate", json={"backend_id": "fake.image", "sets": []})
    assert r.status_code == 200, r.text
    assert [(s["set"], len(s["cells"])) for s in r.json()["available"]] == [
        ("perspectives", 5),
        ("lights", 3),
        ("elements", 3),
    ]

    sets = [
        {"set": "perspectives", "only": ["establishing", "reverse", "high"]},
        {"set": "elements", "extra": ["comptoir en zinc"]},
    ]
    r = await lab.api.post(
        base, json={"backend_id": "fake.image", "sets": sets, "confirm_usd": 10}, headers=key()
    )
    assert r.status_code == 202, r.text
    made: dict[tuple[str, str], dict[str, Any]] = {}
    for g in r.json()["generations"]:
        await run(lab, db, object_store, g["id"])
        detail = (await lab.api.get(f"/generations/{g['id']}")).json()
        prompt = detail["spec"]["prompt"]
        # A place is drawn empty: never the character's rule.
        assert "one character only" not in prompt and "without any character" in prompt
        [cell] = detail["sheet"]["cells"]
        made[(detail["sheet"]["set"], cell["label"])] = {
            "cell": cell["key"],
            "prompt": prompt,
            "output": detail["outputs"][0]["id"],
        }
    assert set(made) == {
        ("perspectives", "plan d’ensemble"),
        ("perspectives", "contrechamp"),
        ("perspectives", "plongée"),
        ("elements", "porte"),
        ("elements", "fenêtre"),
        ("elements", "mobilier"),
        ("elements", "comptoir en zinc"),
    }
    assert "close-up of the comptoir en zinc" in made[("elements", "comptoir en zinc")]["prompt"]

    checks = (await build(lab, eid))["checks"]
    assert [(c["key"], c["required"], c["covered"], c["needed"]) for c in checks] == [
        ("anchor", True, 0, 1),
        ("perspectives", True, 0, 3),
        ("elements", False, 0, 2),
        ("lights", False, 0, 2),
    ]

    for (sheet_set, label), one in made.items():
        if label in ("porte", "fenêtre"):
            continue
        r = await lab.api.post(
            f"{base}/cells/{sheet_set}/{one['cell']}/approve",
            json={"output_id": one["output"], "confirm": True},
        )
        assert r.status_code == 200, r.text
        item = r.json()["item"]
        assert (item["status"], item["role"]) == (
            "approved",
            "view" if sheet_set == "perspectives" else "detail",
        )
        # Each perspective and fixed element carries its name (ST-23).
        assert item["tags"] == [label]
    [anchor] = await capsule(lab, eid, role="anchor")
    r = await lab.api.post(
        f"/capsule-items/{anchor['id']}/approve", json={"anchor": True}, headers=key()
    )
    assert r.status_code == 200, r.text

    done = await build(lab, eid)
    assert done["complete"]
    assert [(c["key"], c["covered"], c["ok"]) for c in done["checks"]] == [
        ("anchor", 1, True),
        ("perspectives", 3, True),
        ("elements", 2, True),
        ("lights", 0, False),
    ]
    assert {i["label"] for i in done["manifest"]["items"]} == {
        "La Lavomatique",
        "La Lavomatique, wide establishing shot",
        "La Lavomatique, reverse angle, looking back the other way",
        "La Lavomatique, high angle looking down",
        "La Lavomatique, close-up of the main fixed furniture",
        "La Lavomatique, comptoir en zinc",
    }


@pytest.mark.parametrize(
    ("kind", "cell", "suspect"),
    [
        ("character", "views.front", "several"),
        ("character", "in_set.outdoors", None),
        ("location", "perspectives.establishing", None),
        ("prop", "views.front", None),
    ],
)
async def test_several_drawn_areas_are_suspect_on_a_figure_not_in_a_set_nor_on_a_prop(
    lab: Lab,
    db: Database,
    object_store: ObjectStore,
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
    cell: str,
    suspect: str | None,
) -> None:
    """ST-20, ST-41: two lit windows at night are not two silhouettes."""

    def two_areas(raster: Raster, config: SheetChecksConfig) -> Composition:
        return dataclasses.replace(analyse(raster, config), columns=2, rows=1)

    monkeypatch.setattr("studio_core.lab.runner.analyse", two_areas)
    uid = await universe(lab.api)
    x = await exploration(lab.api, uid, kind=kind, title="Sujet")
    [concept] = await outputs_of(lab, db, object_store, x["id"], 1)
    await lab.api.post(
        f"/explorations/{x['id']}/concept", json={"output_id": concept["id"]}, headers=key()
    )
    which, only = cell.split(".")
    r = await lab.api.post(
        f"/explorations/{x['id']}/character-sheet",
        json={
            "backend_id": "fake.image",
            "sets": [{"set": which, "only": [only]}],
            "confirm_usd": 1,
        },
        headers=key(),
    )
    assert r.status_code == 202, r.text
    [g] = r.json()["generations"]
    await run(lab, db, object_store, g["id"])
    [output] = (await lab.api.get(f"/generations/{g['id']}")).json()["outputs"]
    assert output["composition"]["suspect"] == suspect


async def test_somebody_drawn_in_a_set_goes_first_in_a_video(
    lab: Lab, db: Database, object_store: ObjectStore
) -> None:
    """ST-41: the sheet « En situation », from its launch to what a video is sent."""
    uid, arthur, _, views = await with_views(lab, db, object_store)
    base = f"/explorations/{arthur['id']}/character-sheet"
    r = await lab.api.post(f"{base}/estimate", json={"backend_id": "fake.image"})
    [offered] = [s for s in r.json()["available"] if s["set"] == "in_set"]
    assert offered["hint"].startswith("Le personnage dessiné dans un vrai décor")
    assert (offered["free"], len(offered["cells"])) == ("setting", 3)

    sets = [{"set": "in_set", "only": ["outdoors"], "extra": ["la laverie, la nuit"]}]
    r = await lab.api.post(
        base,
        json={"backend_id": "fake.image", "sets": sets, "confirm_usd": 0.8},
        headers=key(),
    )
    assert r.status_code == 202, r.text
    outdoors, named = r.json()["generations"]
    assert "living in a set of their own world" in outdoors["prompt"]
    assert "plain" not in outdoors["prompt"]
    assert "in this set: la laverie, la nuit." in named["prompt"]
    made = []
    for g in (outdoors, named):
        await run(lab, db, object_store, g["id"])
        [o] = (await lab.api.get(f"/generations/{g['id']}")).json()["outputs"]
        made.append(o)

    entity = arthur["entity_id"]
    for o in (*views, *made):
        r = await lab.api.post(
            f"/generation-outputs/{o['id']}/promote", json={"approve": True}, headers=key()
        )
        assert r.status_code == 201, r.text
    by_line = {c["key"]: c for c in (await build(lab, entity))["checks"]}
    line = by_line["in_set"]
    assert (line["covered"], line["needed"], line["required"]) == (1, 2, False)

    async def sent(backend: str) -> list[dict[str, Any]]:
        who = {"entity_id": entity, "slug": "arthur"}
        body = {
            "universe_id": uid,
            "prompt_doc": {"segments": [{"kind": "mention", "entity": who, "label": "Arthur"}]},
            "backend_id": backend,
        }
        r = await lab.api.post("/references/plan", json=body)
        assert r.status_code == 200, r.text
        return [x["reference"]["item"] for x in r.json()["references"]]

    video = await sent("fake.video")
    plain = {v["asset"]["id"] for v in views}
    in_sets = {o["asset"]["id"] for o in made}
    assert in_sets <= {i["asset_id"] for i in video}
    assert len(plain & {i["asset_id"] for i in video}) <= 1  # the closest view, at most
    assert {i["reason"] for i in video if i["asset_id"] in in_sets} == {"dessiné dans un décor"}
    assert plain <= {i["asset_id"] for i in await sent("fake.image")}
