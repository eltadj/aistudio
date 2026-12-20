"""M1-07: API routes for universes, entities, events, rules and change sets."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from sqlalchemy import func, select

from services.api.main import create_app
from studio_core.db import models
from studio_core.db.session import Database
from studio_core.ir import story_pos
from studio_core.ledger.changesets import ChangeSetService
from studio_core.ledger.events import CoreAttributeSet, EventOp
from tests.conftest import TEST_USER, make_settings, make_token

pytestmark = pytest.mark.integration
DEMO_RULES = Path("config/demo/moon_laundromat.yaml").read_text(encoding="utf-8")
AUTH = {"Authorization": f"Bearer {make_token()}"}


@pytest.fixture
async def api(db: Database, migrated_url: str) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(settings=make_settings(migrated_url), db=db)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://test/api/v1", headers=AUTH
    ) as client:
        yield client


async def make_universe(api: httpx.AsyncClient, slug: str = "moon") -> dict[str, Any]:
    r = await api.post(
        "/universes", json={"slug": slug, "name": "Moon Laundromat", "style": {"look": "flat"}}
    )
    assert r.status_code == 201, r.text
    return r.json()


async def make_entity(
    api: httpx.AsyncClient, uid: str, kind: str, slug: str, name: str, **extra: Any
) -> dict[str, Any]:
    r = await api.post(
        f"/universes/{uid}/entities", json={"kind": kind, "slug": slug, "name": name, **extra}
    )
    assert r.status_code == 201, r.text
    return r.json()


def op(subject: str | None, ep: int, event: dict[str, Any], scene: int = 1) -> dict[str, Any]:
    body: dict[str, Any] = {
        "at": {"episode": ep, "scene": scene, "beat": 0, "shot": 0},
        "event": event,
    }
    if subject:
        body["subject_id"] = subject
    return body


# ------------------------------------------------------------------ universes
async def test_universe_crud_and_pagination(api: httpx.AsyncClient) -> None:
    u = await make_universe(api)
    assert (await api.get(f"/universes/{u['id']}")).json()["style"] == {"look": "flat"}

    r = await api.patch(f"/universes/{u['id']}", json={"bible_md": "# Bible"})
    assert (
        r.status_code == 200
        and r.json()["bible_md"] == "# Bible"
        and r.json()["name"] == "Moon Laundromat"
    )
    assert (await api.patch(f"/universes/{u['id']}", json={"name": None})).status_code == 422

    dup = await api.post("/universes", json={"slug": "moon", "name": "Other"})
    assert dup.status_code == 422 and dup.headers["content-type"] == "application/problem+json"
    assert dup.json()["code"] == "invalid_input"

    for slug in ("b", "c"):
        await make_universe(api, slug)
    page1 = (await api.get("/universes", params={"limit": 2})).json()
    page2 = (
        await api.get("/universes", params={"limit": 2, "cursor": page1["next_cursor"]})
    ).json()
    assert len(page1["items"]) == 2 and page1["next_cursor"]
    assert len(page2["items"]) == 1 and page2["next_cursor"] is None
    assert {x["slug"] for x in page1["items"] + page2["items"]} == {"moon", "b", "c"}

    missing = await api.get(f"/universes/{uuid.uuid4()}")
    assert missing.status_code == 404 and missing.json()["code"] == "not_found"
    assert (await api.get("/universes", params={"cursor": "%%%"})).status_code == 422
    assert (await api.get("/universes", params={"limit": 201})).status_code == 422


async def test_the_demo_universe_imports_once_from_the_api(api: httpx.AsyncClient) -> None:
    first = await api.post("/universes/demo")
    assert first.status_code == 201, first.text
    assert first.json()["created"] is True
    demo = first.json()["universe"]
    assert demo["slug"] == "moon-laundromat" and demo["name"] == "Moon Laundromat"
    library = (await api.get(f"/universes/{demo['id']}/entities")).json()["items"]
    assert {"mira", "gus"} <= {e["slug"] for e in library}

    again = await api.post("/universes/demo")
    assert again.status_code == 200 and again.json() == {"universe": demo, "created": False}
    listed = (await api.get("/universes")).json()["items"]
    assert [u["id"] for u in listed] == [demo["id"]]


async def test_routes_require_a_token(api: httpx.AsyncClient) -> None:
    r = await api.get("/universes", headers={"Authorization": ""})
    assert r.status_code == 401 and r.json()["code"] == "unauthorized"
    r = await api.post("/change-sets", headers={"Authorization": ""}, json={})
    assert r.status_code == 401


# ------------------------------------------------------------------ entities and events
async def test_entities_state_history_and_events(api: httpx.AsyncClient) -> None:
    u = await make_universe(api)
    uid = u["id"]
    mira = (await make_entity(api, uid, "character", "mira", "Mira", core={"eyes": "brown"}))[
        "entity"
    ]
    created = await make_entity(api, uid, "location", "laundromat", "Moon Laundromat")
    assert (
        created["change_set"]["status"] == "applied"
        and created["change_set"]["author"] == TEST_USER
    )

    r = await api.post(
        "/change-sets",
        json={
            "universe_id": uid,
            "summary": "Mira hurts her hand",
            "ops": [
                op(
                    mira["id"],
                    12,
                    {
                        "type": "ConditionChanged",
                        "condition": "bandage",
                        "body_part": "hand",
                        "side": "left",
                    },
                    scene=3,
                ),
                op(mira["id"], 13, {"type": "OutfitChanged", "outfit_slug": "raincoat"}),
            ],
        },
    )
    assert r.status_code == 201 and r.json()["status"] == "applied", r.text

    chars = (await api.get(f"/universes/{uid}/entities", params={"kind": "character"})).json()
    assert [e["slug"] for e in chars["items"]] == ["mira"]
    page = (await api.get(f"/universes/{uid}/entities", params={"limit": 1})).json()
    rest = (
        await api.get(
            f"/universes/{uid}/entities", params={"limit": 1, "cursor": page["next_cursor"]}
        )
    ).json()
    # By name: "Mira" before "Moon Laundromat".
    assert [e["slug"] for e in page["items"] + rest["items"]] == ["mira", "laundromat"]

    golden = (await api.get(f"/entities/{mira['id']}")).json()
    assert golden["state"]["core"] == {"eyes": "brown"} and golden["state"]["outfit"] == "raincoat"
    assert golden["state"]["provenance"]["outfit"]["story_pos"] == story_pos(13, 1)

    ep11 = (await api.get(f"/entities/{mira['id']}/state", params={"episode": 11})).json()
    ep12 = (await api.get(f"/entities/{mira['id']}/state", params={"episode": 12})).json()
    ep12s2 = (
        await api.get(f"/entities/{mira['id']}/state", params={"episode": 12, "scene": 2})
    ).json()
    assert ep11["conditions"] == [] and ep12s2["conditions"] == []
    assert [(c["condition"], c["side"]) for c in ep12["conditions"]] == [("bandage", "left")]
    assert (await api.get(f"/entities/{mira['id']}/state", params={"scene": 2})).status_code == 422

    history = (await api.get(f"/entities/{mira['id']}/history", params={"limit": 2})).json()
    assert [e["type"] for e in history["items"]] == ["OutfitChanged", "ConditionChanged"]
    older = (
        await api.get(f"/entities/{mira['id']}/history", params={"cursor": history["next_cursor"]})
    ).json()
    assert [e["type"] for e in older["items"]] == ["EntityCreated"] and older["next_cursor"] is None

    events = (await api.get(f"/universes/{uid}/events", params={"limit": 3})).json()
    assert [e["seq"] for e in events["items"]] == sorted(e["seq"] for e in events["items"])
    more = (
        await api.get(f"/universes/{uid}/events", params={"cursor": events["next_cursor"]})
    ).json()
    assert len(events["items"]) + len(more["items"]) == 4
    only = (
        await api.get(
            f"/universes/{uid}/events",
            params={
                "subject": mira["id"],
                "type": ["ConditionChanged"],
                "from_pos": story_pos(12),
                "to_pos": story_pos(12, 9),
            },
        )
    ).json()["items"]
    assert len(only) == 1 and (only[0]["at"]["episode"], only[0]["at"]["scene"]) == (12, 3)
    assert only[0]["event"]["type"] == "ConditionChanged" and only[0]["event"]["side"] == "left"

    clash = await api.post(
        f"/universes/{uid}/entities", json={"kind": "prop", "slug": "mira", "name": "x"}
    )
    assert clash.status_code == 422 and clash.json()["code"] == "change_set_invalid"
    assert "slug_taken" in clash.json()["detail"]
    assert (await api.get(f"/entities/{uuid.uuid4()}")).status_code == 404


# ------------------------------------------------------------------ rules
async def test_rules_roundtrip_and_validation(api: httpx.AsyncClient) -> None:
    uid = (await make_universe(api))["id"]
    assert (await api.get(f"/universes/{uid}/rules")).json() == {"yaml": "rules: []\n", "rules": []}

    unknown = await api.put(f"/universes/{uid}/rules", json={"yaml": DEMO_RULES})
    assert unknown.status_code == 422 and "character:gus" in unknown.json()["refs"]

    for kind, slug, name in [
        ("character", "mira", "Mira"),
        ("character", "gus", "Gus"),
        ("location", "laundromat", "Moon Laundromat"),
    ]:
        await make_entity(api, uid, kind, slug, name)
    r = await api.put(f"/universes/{uid}/rules", json={"yaml": DEMO_RULES})
    assert r.status_code == 200, r.text
    assert [x["id"] for x in r.json()["rules"]] == [
        x["id"] for x in yaml.safe_load(DEMO_RULES)["rules"]
    ]
    read = (await api.get(f"/universes/{uid}/rules")).json()
    assert read["yaml"] == DEMO_RULES and read["rules"][1]["aliases"] == ["sécheuse"]

    bad = await api.put(
        f"/universes/{uid}/rules", json={"yaml": "rules: [{id: x, kind: teleport}]"}
    )
    assert bad.status_code == 422 and bad.json()["code"] == "invalid_input"
    assert (await api.put(f"/universes/{uid}/rules", json={"yaml": "rules: ["})).status_code == 422


# ------------------------------------------------------------------ change sets
async def test_change_set_routes(api: httpx.AsyncClient, db: Database) -> None:
    uid = (await make_universe(api))["id"]
    mira = (await make_entity(api, uid, "character", "mira", "Mira"))["entity"]
    for kind, slug, name in [
        ("character", "gus", "Gus"),
        ("location", "laundromat", "Moon Laundromat"),
    ]:
        await make_entity(api, uid, kind, slug, name)
    await api.put(f"/universes/{uid}/rules", json={"yaml": DEMO_RULES})

    # structured lint runs on API proposals: dryer 7 is flagged (high, not blocking)
    r = await api.post(
        "/change-sets",
        json={
            "universe_id": uid,
            "summary": "dryer",
            "ops": [
                op(
                    None,
                    14,
                    {
                        "type": "FactDeclared",
                        "fact_id": "dryer-7",
                        "statement": "Mira hides in dryer 7.",
                    },
                )
            ],
        },
    )
    body = r.json()
    assert r.status_code == 201 and body["status"] == "applied"
    assert body["validation"]["lint"][0]["rule_id"] == "laundromat-six-dryers"

    invalid = await api.post(
        "/change-sets",
        json={"universe_id": uid, "summary": "bad", "ops": [{"event": {"type": "Nope"}}]},
    )
    assert invalid.status_code == 201 and invalid.json()["status"] == "invalid"
    assert invalid.json()["validation"]["errors"][0]["code"] == "schema"

    # an agent proposal waiting for approval
    async with db.session() as s:
        waiting = await ChangeSetService(s).propose(
            uuid.UUID(uid),
            "main",
            [
                EventOp(
                    subject_id=uuid.UUID(mira["id"]),
                    story_pos=0,
                    event=CoreAttributeSet(attr="eyes", value="green"),
                )
            ],
            author_kind="agent",
            author="showrunner",
            summary="eyes",
        )
        rejected = await ChangeSetService(s).propose(
            uuid.UUID(uid),
            "main",
            [
                EventOp(
                    subject_id=uuid.UUID(mira["id"]),
                    story_pos=0,
                    event=CoreAttributeSet(attr="eyes", value="red"),
                )
            ],
            author_kind="agent",
            author="showrunner",
            summary="eyes again",
        )
        waiting_id, rejected_id = str(waiting.id), str(rejected.id)

    pending = (
        await api.get("/change-sets", params={"universe_id": uid, "status": ["awaiting_approval"]})
    ).json()
    assert {c["id"] for c in pending["items"]} == {waiting_id, rejected_id}

    approved = await api.post(f"/change-sets/{waiting_id}/approve", json={"note": "ok"})
    assert approved.status_code == 200 and approved.json()["status"] == "applied"
    again = await api.post(f"/change-sets/{waiting_id}/approve")
    assert again.status_code == 409 and again.json()["code"] == "invalid_state_transition"

    no_reason = await api.post(f"/change-sets/{rejected_id}/reject", json={"reason": ""})
    assert no_reason.status_code == 422
    rej = await api.post(f"/change-sets/{rejected_id}/reject", json={"reason": "eyes stay brown"})
    assert rej.json()["status"] == "rejected"
    assert (await api.get(f"/change-sets/{rejected_id}")).json()["status"] == "rejected"

    all_sets = (await api.get("/change-sets", params={"universe_id": uid, "limit": 2})).json()
    rest = (
        await api.get(
            "/change-sets", params={"universe_id": uid, "cursor": all_sets["next_cursor"]}
        )
    ).json()
    ids = [c["id"] for c in all_sets["items"] + rest["items"]]
    assert len(ids) == len(set(ids)) == 7  # 3 entities + dryer + invalid + 2 agent proposals
    assert (await api.get(f"/change-sets/{uuid.uuid4()}")).status_code == 404


# ------------------------------------------------------------------ idempotency
async def count(db: Database, model: type[models.Base]) -> int:
    async with db.session() as s:
        return int((await s.execute(select(func.count()).select_from(model))).scalar_one())


async def test_idempotency_key_replays_and_detects_misuse(
    api: httpx.AsyncClient, db: Database
) -> None:
    key = {"Idempotency-Key": "create-moon-1"}
    first = await api.post("/universes", json={"slug": "moon", "name": "Moon"}, headers=key)
    second = await api.post("/universes", json={"slug": "moon", "name": "Moon"}, headers=key)
    assert first.status_code == second.status_code == 201
    assert second.json() == first.json() and second.headers["Idempotency-Replayed"] == "true"
    assert "Idempotency-Replayed" not in first.headers
    assert await count(db, models.Universe) == 1

    other = await api.post("/universes", json={"slug": "sun", "name": "Sun"}, headers=key)
    assert other.status_code == 409 and other.json()["code"] == "idempotency_conflict"

    uid = first.json()["id"]
    mira = (await make_entity(api, uid, "character", "mira", "Mira"))["entity"]
    body = {
        "universe_id": uid,
        "summary": "coat",
        "ops": [op(mira["id"], 1, {"type": "OutfitChanged", "outfit_slug": "coat"})],
    }
    cs_key = {"Idempotency-Key": "coat"}
    a, b = await asyncio.gather(
        api.post("/change-sets", json=body, headers=cs_key),
        api.post("/change-sets", json=body, headers=cs_key),
    )
    codes = sorted([a.status_code, b.status_code])
    assert codes in ([201, 201], [201, 409])
    replay = await api.post("/change-sets", json=body, headers=cs_key)
    assert replay.status_code == 201 and replay.headers["Idempotency-Replayed"] == "true"
    async with db.session() as s:
        n = (
            await s.execute(
                select(func.count())
                .select_from(models.Event)
                .where(models.Event.type == "OutfitChanged")
            )
        ).scalar_one()
    assert n == 1

    # a failed request is not stored and can be retried with the same key
    bad_key = {"Idempotency-Key": "retry-me"}
    assert (
        await api.post("/universes", json={"slug": "moon", "name": "dup"}, headers=bad_key)
    ).status_code == 422
    assert (
        await api.post("/universes", json={"slug": "moon-2", "name": "ok"}, headers=bad_key)
    ).status_code == 201


async def test_lookup_by_slug(api: httpx.AsyncClient) -> None:
    """M2-05: the console addresses universes and entities by slug."""
    universe = await make_universe(api, slug="moon")
    await make_universe(api, slug="sun")
    found = (await api.get("/universes", params={"slug": "moon"})).json()["items"]
    assert [u["id"] for u in found] == [universe["id"]]
    assert (await api.get("/universes", params={"slug": "nope"})).json()["items"] == []

    uid = universe["id"]
    await make_entity(api, uid, "character", "mira", "Mira")
    await make_entity(api, uid, "character", "gus", "Gus")
    mira = (await api.get(f"/universes/{uid}/entities", params={"slug": "mira"})).json()["items"]
    assert [e["slug"] for e in mira] == ["mira"]
