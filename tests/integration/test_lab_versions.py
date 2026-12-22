"""L2-05: the versions of a capsule and the lineage of a media.

A published version never changes. References approved since are a working copy a person
publishes as the next version, in force from a story time; what was made with v1 keeps the
SHA-256 of v1. Restoring v1 puts the working copy back, and the canon does not move.
"""

from __future__ import annotations

from typing import Any

import pytest

from studio_core.assets import ObjectStore
from studio_core.db.session import Database
from tests.integration.conftest import Lab
from tests.integration.test_lab_api import exploration, image_spec, key, launch, run, universe
from tests.integration.test_lab_canon import AGENT, SLUG, canonize, ready_with_views

pytestmark = pytest.mark.integration


async def versions(lab: Lab, eid: str) -> dict[str, Any]:
    r = await lab.api.get(f"/entities/{eid}/capsule/versions")
    assert r.status_code == 200, r.text
    found: dict[str, Any] = r.json()
    return found


def differs(found: dict[str, Any]) -> tuple[bool, list[str], list[str]]:
    """What the working references would change: changed, added, removed (asset ids)."""
    w = found["working"]
    return w["changed"], [a["id"] for a in w["added"]], [a["id"] for a in w["removed"]]


async def approve_change_set(lab: Lab, change_set_id: str) -> None:
    r = await lab.api.post(f"/change-sets/{change_set_id}/approve", json={}, headers=key())
    assert r.status_code == 200 and r.json()["status"] == "applied", r.text


async def propose(lab: Lab, eid: str, episode: int, **headers: str) -> Any:
    return await lab.api.post(
        f"/entities/{eid}/capsule/versions",
        json={"at": {"episode": episode, "scene": 0}},
        headers={**key(), **headers},
    )


async def test_a_new_version_leaves_what_was_made_with_the_first_untouched(
    lab: Lab, db: Database, object_store: ObjectStore
) -> None:
    uid, eid, _, views = await ready_with_views(lab, db, object_store)
    empty = await versions(lab, eid)
    assert empty == {
        "versions": [],
        "working": {"changed": False, "added": [], "removed": []},
        "pending": None,
    }
    refused = await propose(lab, eid, 5)  # its first version is its canon entry
    assert refused.status_code == 409, refused.text

    entry = (await canonize(lab, eid)).json()
    await approve_change_set(lab, entry["change_set"]["id"])
    [v1] = (await versions(lab, eid))["versions"]
    shas = {i["asset"]["id"]: i["asset"]["sha256"] for i in v1["items"]}
    assert (v1["version"], v1["since"]["episode"], v1["in_force"]) == (1, 0, True)
    assert v1["items"][0]["anchor"] and len(shas) == 3
    unchanged = await propose(lab, eid, 5)
    assert unchanged.status_code == 422 and "version in force" in unchanged.json()["detail"]

    # A plan made with v1.
    async def plan(episode: int | None = None) -> dict[str, Any]:
        doc = {
            "segments": [
                {"kind": "mention", "entity": {"entity_id": eid, "slug": SLUG}, "label": "Arthur"}
            ]
        }
        body: dict[str, Any] = {"universe_id": uid, "prompt_doc": doc, "backend_id": "fake.image"}
        if episode is not None:
            body["at"] = {"episode": episode, "scene": 0}
        r = await lab.api.post("/references/plan", json=body)
        assert r.status_code == 200, r.text
        found: dict[str, Any] = r.json()
        return found

    refs = [x["reference"] for x in (await plan())["references"]]
    scene = await exploration(lab.api, uid, kind="free", title="Scene")
    made = (await launch(lab.api, scene["id"], image_spec(1, references=refs))).json()
    await run(lab, db, object_store, made["id"])
    before = (await lab.api.get(f"/generations/{made['id']}")).json()
    assert {
        r["item"]["asset_id"]: r["item"]["sha256"] for r in before["spec"]["references"]
    } == shas

    # One view more, one less: the working copy says so, the canon does not move.
    r = await lab.api.post(
        f"/generation-outputs/{views[2]['id']}/promote",
        json={"role": "view", "approve": True},
        headers=key(),
    )
    assert r.status_code == 201, r.text
    added = r.json()["asset"]["id"]
    [gone] = [i for i in v1["items"] if i["asset"]["id"] == views[1]["asset"]["id"]]
    items = (await lab.api.get(f"/entities/{eid}/capsule")).json()["items"]
    [old] = [i for i in items if i["asset"]["id"] == gone["asset"]["id"]]
    r = await lab.api.post(
        f"/capsule-items/{old['id']}/retire", json={"reason": "wrong collar"}, headers=key()
    )
    assert r.status_code == 200, r.text
    now = await versions(lab, eid)
    assert differs(now) == (True, [added], [gone["asset"]["id"]])
    assert [v["version"] for v in now["versions"]] == [1]

    # An agent may propose; only a person approves. The same proposal is returned while it waits.
    r = await propose(lab, eid, 5, **AGENT)
    assert r.status_code == 200 and r.json()["status"] == "awaiting_approval", r.text
    again = await propose(lab, eid, 9)
    assert again.json()["id"] == r.json()["id"] == (await versions(lab, eid))["pending"]["id"]
    refused = await lab.api.post(
        f"/change-sets/{r.json()['id']}/approve", json={}, headers={**key(), **AGENT}
    )
    assert refused.status_code == 403, refused.text
    await approve_change_set(lab, r.json()["id"])

    both = await versions(lab, eid)
    first, second = both["versions"]
    assert first == {**v1, "in_force": False}  # v1 is what it was
    assert (second["version"], second["since"]["episode"], second["in_force"]) == (2, 5, True)
    assert {i["asset"]["id"] for i in second["items"]} == (set(shas) - {gone["asset"]["id"]}) | {
        added
    }
    assert both["working"]["changed"] is False and both["pending"] is None

    # The plan made with v1 still holds v1; before episode 5, a new one does too.
    after = (await lab.api.get(f"/generations/{made['id']}")).json()
    assert after["spec"] == before["spec"] and after["request_hash"] == before["request_hash"]
    early = [x["reference"]["item"] for x in (await plan(4))["references"]]
    late = [x["reference"]["item"] for x in (await plan(5))["references"]]
    assert {i["asset_id"]: i["sha256"] for i in early} == shas
    assert added in {i["asset_id"] for i in late}

    # Back to v1: a retired view returns as a new item, the added one waits for review.
    refused = await lab.api.post(
        f"/entities/{eid}/capsule/versions/1/restore", headers={**key(), **AGENT}
    )
    assert refused.status_code == 403, refused.text
    r = await lab.api.post(f"/entities/{eid}/capsule/versions/1/restore", headers=key())
    assert r.status_code == 200, r.text
    assert r.json() == {"version": 1, "approved": 1, "set_aside": 1}
    items = (await lab.api.get(f"/entities/{eid}/capsule")).json()["items"]
    assert {i["asset"]["id"] for i in items if i["status"] == "approved"} == set(shas)
    assert [i["asset"]["id"] for i in items if i["is_anchor"]] == [v1["items"][0]["asset"]["id"]]
    restored = await versions(lab, eid)
    assert restored["versions"] == both["versions"]
    assert differs(restored) == (True, [gone["asset"]["id"]], [added])
    r = await lab.api.post(f"/entities/{eid}/capsule/versions/7/restore", headers=key())
    assert r.status_code == 404, r.text

    # Published again, v3 has the content of v1.
    await approve_change_set(lab, (await propose(lab, eid, 8)).json()["id"])
    *_, third = (await versions(lab, eid))["versions"]
    assert (third["version"], third["since"]["episode"]) == (3, 8)
    assert {i["asset"]["id"]: i["asset"]["sha256"] for i in third["items"]} == shas


async def test_a_media_shows_what_it_comes_from_and_what_came_of_it(
    lab: Lab, db: Database, object_store: ObjectStore
) -> None:
    uid, eid, _, views = await ready_with_views(lab, db, object_store)
    # The same image serves another universe: its use there is not shown here.
    other = await exploration(lab.api, await universe(lab.api), title="Zoé")
    r = await lab.api.post(
        f"/entities/{other['entity_id']}/capsule",
        json={"asset_id": views[0]["asset"]["id"], "role": "view"},
        headers=key(),
    )
    assert r.status_code == 201, r.text
    entry = (await canonize(lab, eid)).json()
    await approve_change_set(lab, entry["change_set"]["id"])
    scene = await exploration(lab.api, uid, kind="free", title="Scene")

    view = views[0]
    item = {
        "asset_id": view["asset"]["id"],
        "sha256": view["asset"]["sha256"],
        "media": "image",
        "reason": "picked",
    }
    used = image_spec(
        1,
        references=[
            {
                "item": {**item, "role": "identity", "label": "Arthur"},
                "source": "pinned",
                "scope": "approved",
            }
        ],
    )
    r = await launch(lab.api, scene["id"], used)
    assert r.status_code == 202, r.text
    scene_gen = r.json()
    await run(lab, db, object_store, scene_gen["id"])
    [picture] = (await lab.api.get(f"/generations/{scene_gen['id']}")).json()["outputs"]
    edit = image_spec(1, operator="edit", prompt="at night", source_asset_id=picture["asset"]["id"])
    edited = (await launch(lab.api, scene["id"], edit)).json()
    await run(lab, db, object_store, edited["id"])
    [night] = (await lab.api.get(f"/generations/{edited['id']}")).json()["outputs"]

    r = await lab.api.get(f"/generation-outputs/{picture['id']}/lineage")
    assert r.status_code == 200, r.text
    graph = r.json()
    assert graph["focus"] == picture["asset"]["id"] and graph["truncated"] is False
    nodes = {n["asset"]["id"]: n for n in graph["nodes"]}
    ids = {
        name: x["asset"]["id"]
        for name, x in {"view": view, "picture": picture, "night": night}.items()
    }
    assert [nodes[ids[n]]["depth"] for n in ("view", "picture", "night")] == [-1, 0, 1]
    edges = {(e["source"], e["target"]): e["kind"] for e in graph["edges"]}
    assert edges[ids["view"], ids["picture"]] == "reference"
    assert edges[ids["picture"], ids["night"]] == "edited"
    assert nodes[ids["night"]]["generation_id"] == edited["id"]
    assert nodes[ids["night"]]["prompt"] == "at night"
    # The view is a reference of Arthur, held by v1.
    [use] = nodes[ids["view"]]["used_by"]
    assert (use["slug"], use["role"], use["status"], use["versions"]) == (
        SLUG,
        "view",
        "approved",
        [1],
    )
    assert nodes[ids["picture"]]["used_by"] == []

    # Seen from the view: both pictures come from it, one through the other.
    from_view = (await lab.api.get(f"/generation-outputs/{view['id']}/lineage")).json()
    depth = {n["asset"]["id"]: n["depth"] for n in from_view["nodes"]}
    assert (depth[ids["picture"]], depth[ids["night"]]) == (1, 2)
