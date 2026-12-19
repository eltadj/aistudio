"""L1-02: drafts and their path to the canon (docs/plan.md 8, revision 2)."""

from __future__ import annotations

import re
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest

from services.api.main import create_app
from studio_core.db import models
from studio_core.db.session import Database
from studio_core.ir import story_pos
from studio_core.ledger.branches import BranchService
from studio_core.ledger.changesets import ChangeSetService
from studio_core.ledger.events import (
    CapsuleVersionPublished,
    EntityCreated,
    EventOp,
    SurfaceAttributeSet,
)
from studio_core.ledger.store import MAIN, EventStore
from tests.conftest import TEST_USER, make_settings, make_token

pytestmark = pytest.mark.integration
AUTH = {"Authorization": f"Bearer {make_token()}"}
MANIFEST = "7c1e" + "0" * 60


@pytest.fixture
async def api(db: Database, migrated_url: str) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(settings=make_settings(migrated_url), db=db)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test/api/v1", headers=AUTH
    ) as client:
        yield client


async def universe(api: httpx.AsyncClient) -> str:
    u = (await api.post("/universes", json={"slug": "moon", "name": "Moon"})).json()
    r = await api.post(
        f"/universes/{u['id']}/entities", json={"kind": "character", "slug": "mira", "name": "Mira"}
    )
    assert r.status_code == 201, r.text
    return str(u["id"])


async def draft(api: httpx.AsyncClient, uid: str, **body: Any) -> dict[str, Any]:
    r = await api.post(f"/universes/{uid}/drafts", json={"kind": "character", **body})
    assert r.status_code == 201, r.text
    entity: dict[str, Any] = r.json()["entity"]
    return entity


async def lifecycle(db: Database, entity_id: str) -> str:
    async with db.session() as s:
        row = await s.get(models.Entity, uuid.UUID(entity_id))
        assert row is not None
        return row.lifecycle


def canon_entry(entity_id: str, slug: str, at: int = 0) -> list[EventOp]:
    """What « Proposer au canon » sends (L1-10): creation on the same id, surface, capsule."""
    subject = uuid.UUID(entity_id)
    return [
        EventOp(
            subject_id=subject,
            story_pos=at,
            event=EntityCreated(kind="character", slug=slug, name="Zoé", core={"eyes": "grey"}),
        ),
        EventOp(
            subject_id=subject, story_pos=at, event=SurfaceAttributeSet(attr="hair", value="bob")
        ),
        EventOp(
            story_pos=at,
            event=CapsuleVersionPublished(entity_id=subject, version=1, manifest_sha256=MANIFEST),
        ),
    ]


async def propose(db: Database, uid: str, branch: str, ops: list[EventOp]) -> models.ChangeSet:
    async with db.session() as s:
        return await ChangeSetService(s).propose(
            uuid.UUID(uid), branch, ops, author_kind="agent", author="director", summary="Zoé"
        )


# ------------------------------------------------------------------ drafts
async def test_a_draft_has_a_provisional_slug_and_an_empty_profile(
    api: httpx.AsyncClient,
) -> None:
    uid = await universe(api)
    r = await api.post(f"/universes/{uid}/drafts", json={"kind": "character"})
    assert r.status_code == 201, r.text
    body = r.json()
    zoe = body["entity"]
    assert re.fullmatch(r"draft-[a-z0-9]{6}", zoe["slug"])
    assert (zoe["name"], zoe["lifecycle"], zoe["created_by"], zoe["tags"]) == (
        "Nouveau personnage",
        "draft",
        TEST_USER,
        [],
    )
    profile = body["profile"]
    assert (profile["revision"], profile["source"]) == (1, TEST_USER)
    assert profile["profile"]["kind"] == "character"
    assert profile["profile"]["generation_prompt"]["segments"] == []

    named = await draft(api, uid, kind="location", name="  La   cave ")
    assert (named["name"], named["kind"]) == ("La cave", "location")
    missing = await api.post(f"/universes/{uuid.uuid4()}/drafts", json={"kind": "prop"})
    assert missing.status_code == 404
    bad = await api.post(f"/universes/{uid}/drafts", json={"kind": "spaceship"})
    assert bad.status_code == 422

    # Drafts belong to no branch: the library lists them on demand, not by default.
    lib = (await api.get(f"/universes/{uid}/entities", params={"lifecycle": "draft"})).json()
    assert sorted(e["name"] for e in lib["items"]) == ["La cave", "Nouveau personnage"]
    default = (await api.get(f"/universes/{uid}/entities")).json()
    assert [e["slug"] for e in default["items"]] == ["mira"]
    assert default["facets"]["lifecycles"] == {"canonical": 1, "draft": 2}


async def test_a_draft_is_renamed_retagged_and_given_an_image(
    api: httpx.AsyncClient, db: Database
) -> None:
    uid = await universe(api)
    zoe = await draft(api, uid)
    async with db.session() as s:
        image = models.Asset(
            sha256="f" * 64, kind="image", mime="image/png", bytes=9, storage_key="cas/f.png"
        )
        sound = models.Asset(
            sha256="9" * 64, kind="audio", mime="audio/wav", bytes=9, storage_key="cas/9.wav"
        )
        s.add_all([image, sound])
        await s.flush()
        image_id, sound_id = str(image.id), str(sound.id)

    url = f"/entities/{zoe['id']}"
    r = await api.patch(
        url,
        json={
            "name": "Zoé",
            "slug": "zoe",
            "tags": [" ciré  jaune", "Ciré jaune", "", "bob"],
            "thumbnail_asset_id": image_id,
        },
    )
    assert r.status_code == 200, r.text
    out = r.json()
    assert (out["name"], out["slug"], out["tags"], out["thumbnail_asset_id"]) == (
        "Zoé",
        "zoe",
        ["ciré jaune", "bob"],
        image_id,
    )
    card = (
        await api.get(f"/universes/{uid}/entities", params={"slug": "zoe", "lifecycle": "draft"})
    ).json()
    assert card["items"][0]["thumbnail_asset_id"] == image_id  # the library draws it

    # Omitted fields are kept; null clears the image only.
    r = await api.patch(url, json={"thumbnail_asset_id": None})
    assert (r.json()["slug"], r.json()["thumbnail_asset_id"]) == ("zoe", None)
    errors = {
        "mira is taken": ({"slug": "mira"}, 409, "already_exists"),
        "not a slug": ({"slug": "Zoé!"}, 422, None),
        "not an image": ({"thumbnail_asset_id": sound_id}, 422, "invalid_input"),
        "null name": ({"name": None}, 422, "invalid_input"),
        "unknown field": ({"kind": "prop"}, 422, None),
    }
    for label, (body, status, code) in errors.items():
        r = await api.patch(url, json=body)
        assert r.status_code == status, (label, r.text)
        if code:
            assert r.json()["code"] == code, label

    mira = (await api.get(f"/universes/{uid}/entities", params={"slug": "mira"})).json()
    canonical = await api.patch(f"/entities/{mira['items'][0]['id']}", json={"name": "Mirabelle"})
    assert canonical.status_code == 409
    assert canonical.json()["code"] == "invalid_state_transition"


async def test_profile_revisions_are_appended(api: httpx.AsyncClient) -> None:
    uid = await universe(api)
    zoe = await draft(api, uid, name="Zoé")
    url = f"/entities/{zoe['id']}/profile"
    profile = {
        "kind": "character",
        "name": "Zoé",
        "logline": "Mira's cousin, who never loses a sock",
        "core": {"face": "round, freckles"},
        "palette": ["#e0a020", "#2f6f8f"],
        "generation_prompt": {"segments": [{"kind": "text", "text": "a girl with a bob cut"}]},
    }
    r = await api.post(url, json={"profile": profile})
    assert r.status_code == 201, r.text
    assert (r.json()["revision"], r.json()["source"]) == (2, f"human:{TEST_USER}")
    assert r.json()["profile"]["core"] == {"face": "round, freckles"}

    page = (await api.get(url, params={"limit": 1})).json()
    assert [p["revision"] for p in page["items"]] == [2]
    rest = (await api.get(url, params={"cursor": page["next_cursor"]})).json()
    assert [p["revision"] for p in rest["items"]] == [1] and rest["next_cursor"] is None

    wrong_kind = await api.post(url, json={"profile": {**profile, "kind": "prop"}})
    assert wrong_kind.status_code == 422
    bad_colour = await api.post(url, json={"profile": {**profile, "palette": ["yellow"]}})
    assert bad_colour.status_code == 422


# ------------------------------------------------------------------ path to the canon
async def test_draft_proposed_then_applied_on_main_becomes_canonical(
    api: httpx.AsyncClient, db: Database
) -> None:
    uid = await universe(api)
    zoe = await draft(api, uid)
    cs = await propose(db, uid, MAIN, canon_entry(zoe["id"], "zoe"))
    report = ChangeSetService.report_of(cs)
    assert cs.status == "awaiting_approval", report.to_text()
    assert "op 0 brings zoe into the canon" in report.approval_reasons
    assert "op 2 publishes capsule version 1" in report.approval_reasons
    assert await lifecycle(db, zoe["id"]) == "candidate"
    # Proposed: frozen in the Lab, not in the canon yet.
    assert (await api.patch(f"/entities/{zoe['id']}", json={"name": "X"})).status_code == 409
    assert (await api.get(f"/entities/{zoe['id']}/state")).status_code == 409
    again = await propose(db, uid, MAIN, canon_entry(zoe["id"], "zoe-2"))
    assert again.status == "invalid"  # one proposal at a time
    assert ChangeSetService.report_of(again).errors[0].code == "entity_exists"

    async with db.session() as s:
        await ChangeSetService(s).approve(cs.id, reviewer=TEST_USER)
    assert await lifecycle(db, zoe["id"]) == "canonical"
    state = (await api.get(f"/entities/{zoe['id']}/state")).json()
    assert (state["slug"], state["core"], state["surface"]) == (
        "zoe",
        {"eyes": "grey"},
        {"hair": "bob"},
    )
    assert (state["capsule_version"], state["capsule_manifest_sha256"]) == (1, MANIFEST)
    record = (await api.get(f"/entities/{zoe['id']}")).json()["entity"]
    assert (record["id"], record["slug"], record["name"]) == (zoe["id"], "zoe", "Zoé")


async def test_a_rejected_proposal_sends_the_draft_back(
    api: httpx.AsyncClient, db: Database
) -> None:
    uid = await universe(api)
    zoe = await draft(api, uid)
    cs = await propose(db, uid, MAIN, canon_entry(zoe["id"], "zoe"))
    assert await lifecycle(db, zoe["id"]) == "candidate"
    async with db.session() as s:
        await ChangeSetService(s).reject(cs.id, reviewer=TEST_USER, reason="not yet")
    assert await lifecycle(db, zoe["id"]) == "draft"
    # Back in the Lab: editable, and it can be proposed again.
    assert (await api.patch(f"/entities/{zoe['id']}", json={"slug": "zoe"})).status_code == 200

    # An invalid proposal never makes it a candidate.
    bad = canon_entry(zoe["id"], "mira")  # slug taken
    invalid = await propose(db, uid, MAIN, bad)
    assert invalid.status == "invalid"
    assert {i.code for i in ChangeSetService.report_of(invalid).errors} == {"slug_taken"}
    assert await lifecycle(db, zoe["id"]) == "draft"
    wrong = [
        EventOp(
            subject_id=uuid.UUID(zoe["id"]),
            story_pos=0,
            event=EntityCreated(kind="prop", slug="zoe", name="Zoé"),
        )
    ]
    mismatch = await propose(db, uid, MAIN, wrong)
    assert {i.code for i in ChangeSetService.report_of(mismatch).errors} == {"kind_mismatch"}


async def test_applied_on_an_episode_it_is_approved_then_canonical_at_publication(
    api: httpx.AsyncClient, db: Database
) -> None:
    uid = await universe(api)
    zoe = await draft(api, uid)
    async with db.session() as s:
        await EventStore(s).create_branch(uuid.UUID(uid), "ep-14")
    cs = await propose(db, uid, "ep-14", canon_entry(zoe["id"], "zoe", at=story_pos(14, 2)))
    assert cs.status == "awaiting_approval"  # canon entry: a human decides, branch or not
    async with db.session() as s:
        await ChangeSetService(s).approve(cs.id, reviewer=TEST_USER)
    assert await lifecycle(db, zoe["id"]) == "approved"
    on_branch = await api.get(f"/entities/{zoe['id']}/state", params={"branch": "ep-14"})
    assert on_branch.status_code == 200 and on_branch.json()["capsule_version"] == 1
    lib = await api.get(f"/universes/{uid}/entities", params={"branch": "ep-14"})
    assert {e["slug"]: e["lifecycle"] for e in lib.json()["items"]} == {
        "mira": "canonical",
        "zoe": "approved",
    }

    async with db.session() as s:
        await BranchService(s).publish(uuid.UUID(uid), "ep-14", author=TEST_USER)
    assert await lifecycle(db, zoe["id"]) == "canonical"
    on_main = (await api.get(f"/entities/{zoe['id']}/state")).json()
    assert (on_main["slug"], on_main["capsule_version"]) == ("zoe", 1)


async def test_an_abandoned_episode_sends_its_new_entities_back_to_the_lab(
    api: httpx.AsyncClient, db: Database
) -> None:
    uid = await universe(api)
    zoe = await draft(api, uid)
    async with db.session() as s:
        await EventStore(s).create_branch(uuid.UUID(uid), "ep-14")
    cs = await propose(db, uid, "ep-14", canon_entry(zoe["id"], "zoe", at=story_pos(14)))
    async with db.session() as s:
        await ChangeSetService(s).approve(cs.id, reviewer=TEST_USER)
        await BranchService(s).abandon(uuid.UUID(uid), "ep-14")
    assert await lifecycle(db, zoe["id"]) == "draft"
    again = await propose(db, uid, MAIN, canon_entry(zoe["id"], "zoe"))
    assert again.status == "awaiting_approval", ChangeSetService.report_of(again).to_text()


async def test_archiving_frees_the_slug_and_ends_the_draft(
    api: httpx.AsyncClient, db: Database
) -> None:
    uid = await universe(api)
    first = await draft(api, uid)
    assert (await api.patch(f"/entities/{first['id']}", json={"slug": "lou"})).status_code == 200
    second = await draft(api, uid)
    taken = await api.patch(f"/entities/{second['id']}", json={"slug": "lou"})
    assert taken.status_code == 409

    r = await api.post(f"/entities/{first['id']}/archive")
    assert r.status_code == 200 and r.json()["lifecycle"] == "archived"
    assert (await api.patch(f"/entities/{second['id']}", json={"slug": "lou"})).status_code == 200
    assert (await api.post(f"/entities/{first['id']}/archive")).status_code == 409
    archived = await api.get(f"/universes/{uid}/entities", params={"lifecycle": "archived"})
    assert [e["id"] for e in archived.json()["items"]] == [first["id"]]

    # An abandoned draft cannot enter the canon; a canonical entity is never archived.
    late = await propose(db, uid, MAIN, canon_entry(first["id"], "lou-2"))
    assert {i.code for i in ChangeSetService.report_of(late).errors} == {"entity_exists"}
    mira = (await api.get(f"/universes/{uid}/entities", params={"slug": "mira"})).json()
    assert (await api.post(f"/entities/{mira['items'][0]['id']}/archive")).status_code == 409
