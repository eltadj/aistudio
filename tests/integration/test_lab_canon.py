"""L1-10: a new character enters the canon (docs/plan.md 17.7, steps 13 and 14).

"Proposer au canon" builds a change set on the draft's own id: `EntityCreated`, its surface
attributes and `CapsuleVersionPublished` with the manifest of the approved references (the
manifest of step 12, nothing paid). It waits for a person's approval whoever proposes it,
and the draft is a candidate meanwhile; a rejection brings it back to a draft. Approved, the
entity is canonical on main (approved on an episode branch), carries the seal with its
capsule version, and the showrunner's `get_entity_state` reads it with `capsule_version = 1`.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from studio_core.agents.tools import get_entity_state
from studio_core.assets import ObjectStore
from studio_core.db.session import Database
from studio_core.errors import NotFound
from studio_core.ir import StoryTime
from studio_core.ledger.store import EventStore
from tests.conftest import make_token
from tests.integration.conftest import Lab
from tests.integration.test_lab_api import exploration, key
from tests.integration.test_lab_capsule import build, capsule, with_views
from tests.integration.test_lab_journey import outputs_of

pytestmark = pytest.mark.integration

AGENT = {"Authorization": f"Bearer {make_token(act={'sub': 'agent:art-director'})}"}
SLUG = "arthur-penn"
PROFILE = {
    "kind": "character",
    "name": "Arthur Penn",
    "logline": "Night-shift laundromat owner who listens more than he talks",
    "core": {"face": "long, kind, grey stubble", "silhouette": "tall and stooped"},
    "surface": {"outfit": "mustard jumper", "hair": "short, grey"},
    "palette": ["#C8A040", "#3A3A48"],
    "generation_prompt": {"segments": [{"kind": "text", "text": "An old man"}]},
}


async def ready(lab: Lab, db: Database, store: ObjectStore) -> tuple[str, str, int]:
    """A named draft with a profile, an approved anchor and two approved views."""
    uid, eid, approved, _ = await ready_with_views(lab, db, store)
    return uid, eid, approved


async def ready_with_views(
    lab: Lab, db: Database, store: ObjectStore
) -> tuple[str, str, int, list[dict[str, Any]]]:
    """`ready`, with the sheet's six views (the first two approved)."""
    uid, arthur, _, views = await with_views(lab, db, store)
    eid = arthur["entity_id"]
    [anchor] = await capsule(lab, eid, role="anchor")
    r = await lab.api.post(
        f"/capsule-items/{anchor['id']}/approve", json={"anchor": True}, headers=key()
    )
    assert r.status_code == 200, r.text
    r = await lab.api.post(
        f"/entities/{eid}/capsule/promote",
        json={"output_ids": [v["id"] for v in views[:2]]},
        headers=key(),
    )
    assert r.status_code == 201, r.text
    for item in r.json()["items"]:
        r = await lab.api.post(f"/capsule-items/{item['id']}/approve", json={}, headers=key())
        assert r.status_code == 200, r.text
    r = await lab.api.patch(
        f"/entities/{eid}", json={"name": "Arthur Penn", "slug": SLUG}, headers=key()
    )
    assert r.status_code == 200, r.text
    r = await lab.api.post(f"/entities/{eid}/profile", json={"profile": PROFILE}, headers=key())
    assert r.status_code == 201, r.text
    return uid, eid, 3, views


async def canonize(lab: Lab, eid: str, **body: Any) -> Any:
    headers = {**key(), **body.pop("headers", {})}
    return await lab.api.post(f"/entities/{eid}/canonize", json=body, headers=headers)


async def lifecycle(lab: Lab, eid: str) -> str:
    r = await lab.api.get(f"/entities/{eid}")
    assert r.status_code == 200, r.text
    found: str = r.json()["entity"]["lifecycle"]
    return found


async def test_a_draft_enters_the_canon_once_a_person_approves_and_carries_its_seal(
    lab: Lab, db: Database, object_store: ObjectStore
) -> None:
    uid, eid, approved = await ready(lab, db, object_store)
    preview = await build(lab, eid)
    assert (await lab.api.get(f"/entities/{eid}/canonize")).json() is None

    r = await canonize(lab, eid)
    assert r.status_code == 200, r.text
    entry = r.json()
    cs = entry["change_set"]
    assert (cs["status"], cs["branch"], cs["author"]) == (
        "awaiting_approval",
        "main",
        "creator@example.com",
    )
    types = [op["event"]["type"] for op in cs["ops"]]
    assert types == [
        "EntityCreated",
        "SurfaceAttributeSet",
        "SurfaceAttributeSet",
        "CapsuleVersionPublished",
    ]
    created, *surface, published = cs["ops"]
    assert created["subject_id"] == eid and created["story_pos"] == 0
    assert created["event"]["slug"] == SLUG and created["event"]["name"] == "Arthur Penn"
    assert created["event"]["description_short"] == PROFILE["logline"]
    assert created["event"]["core"] == {**PROFILE["core"], "palette": PROFILE["palette"]}
    assert {(op["event"]["attr"], op["event"]["value"]) for op in surface} == {
        ("hair", "short, grey"),
        ("outfit", "mustard jumper"),
    }
    # The manifest of step 12: the same approved items give the same bytes.
    assert published["event"]["version"] == 1
    assert published["event"]["manifest_sha256"] == preview["manifest_sha256"]
    assert entry["manifest"]["version"] == 1 and len(entry["manifest"]["items"]) == approved
    # Missing checklist lines travel as low lint findings; they do not block.
    assert entry["gaps"] and {f["rule_id"] for f in cs["validation"]["lint"]} == {
        "capsule.coverage"
    }
    reasons = cs["validation"]["approval_reasons"]
    assert any("brings arthur-penn into the canon" in r for r in reasons)
    assert await lifecycle(lab, eid) == "candidate"

    # Pending: proposing again gives the same change set; the draft is frozen.
    again = await canonize(lab, eid)
    assert again.json()["change_set"]["id"] == cs["id"]
    r = await lab.api.patch(f"/entities/{eid}", json={"name": "Archie"}, headers=key())
    assert r.status_code == 409, r.text
    async with db.session() as s:
        with pytest.raises(NotFound):
            await get_entity_state(s, uuid.UUID(uid), SLUG)

    r = await lab.api.post(f"/change-sets/{cs['id']}/approve", json={}, headers=key())
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "applied"
    assert await lifecycle(lab, eid) == "canonical"

    # Step 14: the showrunner reads it, with its capsule version.
    async with db.session() as s:
        state = await get_entity_state(s, uuid.UUID(uid), SLUG)
        founding = await get_entity_state(s, uuid.UUID(uid), SLUG, StoryTime(episode=0, scene=0))
    assert state.exists and str(state.entity_id) == eid
    assert (state.name, state.kind, state.capsule_version) == ("Arthur Penn", "character", 1)
    assert state.capsule_manifest_sha256 == preview["manifest_sha256"]
    assert state.surface == {"hair": "short, grey", "outfit": "mustard jumper"}
    assert state.core["palette"] == PROFILE["palette"]
    assert founding.capsule_version == 1

    # The seal: mentions and library cards carry the capsule version.
    r = await lab.api.get("/mentions", params={"universe_id": uid, "q": "Arth"})
    [mention] = [m for m in r.json() if m["id"] == eid]
    assert (mention["lifecycle"], mention["capsule_version"]) == ("canonical", 1)
    r = await lab.api.get(f"/universes/{uid}/entities", params={"q": "Arthur"})
    [card] = [c for c in r.json()["items"] if c["id"] == eid]
    assert (card["lifecycle"], card["capsule_version"]) == ("canonical", 1)

    latest = (await lab.api.get(f"/entities/{eid}/canonize")).json()
    assert latest["change_set"]["status"] == "applied"
    assert latest["manifest"]["version"] == 1 and latest["gaps"] == entry["gaps"]
    r = await canonize(lab, eid)
    assert r.status_code == 409, r.text


async def test_a_rejected_entry_brings_the_draft_back_and_agents_only_propose(
    lab: Lab, db: Database, object_store: ObjectStore
) -> None:
    _, eid, _ = await ready(lab, db, object_store)

    r = await canonize(lab, eid, headers=AGENT)
    assert r.status_code == 200, r.text
    cs = r.json()["change_set"]
    assert (cs["status"], cs["author_kind"], cs["author"]) == (
        "awaiting_approval",
        "agent",
        "agent:art-director",
    )
    r = await lab.api.post(
        f"/change-sets/{cs['id']}/reject", json={"reason": "pas encore"}, headers=key()
    )
    assert r.status_code == 200, r.text
    assert await lifecycle(lab, eid) == "draft"
    assert (await lab.api.get(f"/entities/{eid}/canonize")).json()["change_set"][
        "status"
    ] == "rejected"

    r = await canonize(lab, eid, story_pos=1 << 48, at={"episode": 1, "scene": 0})
    assert r.status_code == 422, r.text
    r = await canonize(lab, eid, at={"episode": 40, "scene": 0})  # past 2^53
    assert r.status_code == 200, r.text
    fresh = r.json()["change_set"]
    assert fresh["id"] != cs["id"] and fresh["status"] == "awaiting_approval"
    assert {op["story_pos"] for op in fresh["ops"]} == {40 << 48}


async def test_an_agent_never_decides_a_change_set_or_the_rules(
    lab: Lab, db: Database, object_store: ObjectStore
) -> None:
    """Hard rules 3 and 11: whatever it proposes waits for a person, by any route."""
    uid, eid, _ = await ready(lab, db, object_store)
    cs = (await canonize(lab, eid, headers=AGENT)).json()["change_set"]
    for path, body in (("approve", {}), ("reject", {"reason": "no"})):
        r = await lab.api.post(
            f"/change-sets/{cs['id']}/{path}", json=body, headers={**key(), **AGENT}
        )
        assert r.status_code == 403, r.text
    assert await lifecycle(lab, eid) == "candidate"

    op = {"story_pos": 0, "event": {"type": "FactAsserted", "statement": "It rains"}}
    r = await lab.api.post(
        "/change-sets",
        json={"universe_id": uid, "branch": "main", "ops": [op], "summary": "Weather"},
        headers={**key(), **AGENT},
    )
    assert r.status_code == 201, r.text
    assert (r.json()["author_kind"], r.json()["author"]) == ("agent", "agent:art-director")
    assert r.json()["status"] != "applied"
    r = await lab.api.put(
        f"/universes/{uid}/rules", json={"yaml": "rules: []"}, headers={**key(), **AGENT}
    )
    assert r.status_code == 403, r.text


async def test_a_draft_needs_a_name_and_an_approved_reference(
    lab: Lab, db: Database, object_store: ObjectStore
) -> None:
    _, arthur, _, _ = await with_views(lab, db, object_store)
    eid = arthur["entity_id"]
    r = await canonize(lab, eid)
    assert r.status_code == 422, r.text
    assert "provisional slug" in r.json()["detail"]

    r = await lab.api.patch(f"/entities/{eid}", json={"slug": "arthur"}, headers=key())
    assert r.status_code == 200, r.text
    r = await canonize(lab, eid)
    assert r.status_code == 422, r.text
    assert "no approved reference" in r.json()["detail"]
    assert await lifecycle(lab, eid) == "draft"


async def test_on_an_episode_branch_the_entity_is_approved_and_seen_there_only(
    lab: Lab, db: Database, object_store: ObjectStore
) -> None:
    uid, eid, _ = await ready(lab, db, object_store)
    async with db.session() as s:
        await EventStore(s).create_branch(uuid.UUID(uid), "ep-1")
        await s.commit()

    r = await canonize(lab, eid, branch="ep-1")
    assert r.status_code == 200, r.text
    cs = r.json()["change_set"]
    r = await lab.api.post(f"/change-sets/{cs['id']}/approve", json={}, headers=key())
    assert r.json()["status"] == "applied", r.text
    assert await lifecycle(lab, eid) == "approved"

    async with db.session() as s:
        state = await get_entity_state(s, uuid.UUID(uid), SLUG, branch="ep-1")
        assert state.capsule_version == 1
        with pytest.raises(NotFound):
            await get_entity_state(s, uuid.UUID(uid), SLUG)


async def test_a_canonical_character_brings_the_references_of_its_capsule_in_force(
    lab: Lab, db: Database, object_store: ObjectStore
) -> None:
    """L1-11: the Lab's planner reads a canonical entity from its published manifest."""
    uid, eid, _, views = await ready_with_views(lab, db, object_store)
    entry = (await canonize(lab, eid)).json()
    r = await lab.api.post(
        f"/change-sets/{entry['change_set']['id']}/approve", json={}, headers=key()
    )
    assert r.json()["status"] == "applied", r.text
    manifest = entry["manifest"]
    listed = {i["asset_id"]: i["sha256"] for i in manifest["items"]}
    [anchor] = manifest["anchors"]

    # A view approved after v1 is not canon yet: the planner leaves it out.
    r = await lab.api.post(
        f"/entities/{eid}/capsule/promote", json={"output_ids": [views[2]["id"]]}, headers=key()
    )
    assert r.status_code == 201, r.text
    [late] = r.json()["items"]
    r = await lab.api.post(f"/capsule-items/{late['id']}/approve", json={}, headers=key())
    assert r.status_code == 200, r.text

    doc = {
        "segments": [
            {"kind": "mention", "entity": {"entity_id": eid, "slug": SLUG}, "label": "Arthur"},
            {"kind": "text", "text": " walks through the rain"},
        ]
    }
    r = await lab.api.post(
        "/references/plan",
        json={"universe_id": uid, "prompt_doc": doc, "backend_id": "fake.video"},
    )
    assert r.status_code == 200, r.text
    plan = r.json()
    refs = [x["reference"] for x in plan["references"]]
    assert {x["item"]["asset_id"]: x["item"]["sha256"] for x in refs} == listed
    assert late["asset"]["id"] not in {x["item"]["asset_id"] for x in refs}
    assert refs[0]["item"]["asset_id"] == anchor
    assert {(x["source"], x["scope"]) for x in refs} == {("auto", "canonical")}
    assert all(x["item"]["reason"].endswith("· capsule v1") for x in refs)
    assert plan["prompt"].startswith("Arthur Penn (@Image1 @Image2 @Image3)")
    assert plan["limits"]["images"] == 20 and plan["problems"] == []


async def test_an_outfit_gives_its_wearer_a_new_capsule_in_force_from_its_episode(
    lab: Lab, db: Database, object_store: ObjectStore
) -> None:
    """L2-02: a new outfit enters the canon with a new capsule version of who wears it. The
    version is in force from its story time only; v1 still serves the scenes before it."""
    uid, eid, _ = await ready(lab, db, object_store)
    entry = (await canonize(lab, eid)).json()
    r = await lab.api.post(
        f"/change-sets/{entry['change_set']['id']}/approve", json={}, headers=key()
    )
    assert r.json()["status"] == "applied", r.text
    v1 = {i["asset_id"] for i in entry["manifest"]["items"]}

    # Only an outfit has a wearer.
    r = await lab.api.post(
        f"/universes/{uid}/explorations",
        json={"kind": "prop", "title": "Umbrella", "brief": {"wearer_id": eid}},
        headers=key(),
    )
    assert r.status_code == 422, r.text
    coat = await exploration(
        lab.api, uid, kind="outfit", title="Raincoat", brief={"wearer_id": eid}
    )
    oid = coat["entity_id"]
    [look] = (await lab.api.get(f"/entities/{eid}/outfits")).json()
    assert (look["exploration_id"], look["lifecycle"], look["since"]) == (coat["id"], "draft", None)

    fittings = await outputs_of(lab, db, object_store, coat["id"], 1)
    r = await lab.api.post(
        f"/explorations/{coat['id']}/concept",
        json={"output_id": fittings[0]["id"]},
        headers=key(),
    )
    assert r.status_code == 200, r.text
    [anchor] = await capsule(lab, oid, role="anchor")
    r = await lab.api.post(
        f"/capsule-items/{anchor['id']}/approve", json={"anchor": True}, headers=key()
    )
    assert r.status_code == 200, r.text
    r = await lab.api.patch(
        f"/entities/{oid}", json={"name": "Raincoat", "slug": "raincoat"}, headers=key()
    )
    assert r.status_code == 200, r.text

    r = await canonize(lab, oid, at={"episode": 5, "scene": 0}, wear=True)
    assert r.status_code == 200, r.text
    entry = r.json()
    assert entry["wearer"] == {
        "entity_id": eid,
        "slug": SLUG,
        "name": "Arthur Penn",
        "version": 2,
    }
    assert entry["manifest"]["entity"]["entity_id"] == oid  # the outfit's own capsule
    ops = [(op["event"]["type"], op["subject_id"]) for op in entry["change_set"]["ops"]]
    assert ops[0] == ("EntityCreated", oid)
    assert [t for t, _ in ops[-3:]] == [
        "CapsuleVersionPublished",
        "CapsuleVersionPublished",
        "OutfitChanged",
    ]
    r = await lab.api.post(
        f"/change-sets/{entry['change_set']['id']}/approve", json={}, headers=key()
    )
    assert r.json()["status"] == "applied", r.text

    [look] = (await lab.api.get(f"/entities/{eid}/outfits")).json()
    assert (look["version"], look["since"]["episode"], look["worn"]) == (2, 5, True)
    assert look["asset_id"] == anchor["asset"]["id"]

    async def plan(**body: Any) -> dict[str, Any]:
        doc = {
            "segments": [
                {"kind": "mention", "entity": {"entity_id": eid, "slug": SLUG}, "label": "Arthur"}
            ]
        }
        r = await lab.api.post(
            "/references/plan",
            json={"universe_id": uid, "prompt_doc": doc, "backend_id": "fake.video", **body},
        )
        assert r.status_code == 200, r.text
        found: dict[str, Any] = r.json()
        return found

    def sent(plan: dict[str, Any]) -> set[str]:
        return {x["reference"]["item"]["asset_id"] for x in plan["references"]}

    raincoat = {eid: "raincoat"}
    before = await plan(at={"episode": 4, "scene": 99}, outfits=raincoat)
    assert sent(before) == v1 and before["wardrobes"] == []
    assert all(x["reference"]["item"]["reason"].endswith("v1") for x in before["references"])
    # From episode 5 on, v2: the usual look unless the raincoat is asked for.
    usual = await plan(at={"episode": 5, "scene": 0})
    assert sent(usual) == v1
    [choice] = usual["wardrobes"]
    assert (choice["worn"], [c["label"] for c in choice["choices"]]) == (
        None,
        ["Tenue habituelle", "Raincoat"],
    )
    dressed = await plan(at={"episode": 5, "scene": 0}, outfits=raincoat)
    refs = [x["reference"]["item"] for x in dressed["references"]]
    assert anchor["asset"]["id"] in {r["asset_id"] for r in refs}
    assert refs[0]["role"] == "identity"  # the official image still gives the face
    assert "in the outfit raincoat" in refs[1]["label"]
    assert all(r["reason"].endswith("v2") for r in refs)

    # The state of the character follows: v1 before, v2 and the raincoat from episode 5.
    async with db.session() as s:
        early = await get_entity_state(s, uuid.UUID(uid), SLUG, StoryTime(episode=4, scene=99))
        late = await get_entity_state(s, uuid.UUID(uid), SLUG, StoryTime(episode=6, scene=0))
    assert (early.capsule_version, early.outfit) == (1, None)
    assert (late.capsule_version, late.outfit) == (2, "raincoat")
