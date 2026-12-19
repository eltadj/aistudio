"""M2-03: capsule items. Add, approve, anchor, retire; an anchor is retired by a human only."""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select

from services.api.main import create_app
from studio_core.assets import Actor, CapsuleService
from studio_core.db import models
from studio_core.db.session import Database
from studio_core.errors import (
    AlreadyExists,
    Forbidden,
    InvalidInput,
    InvalidStateTransition,
    NotFound,
)
from studio_core.ledger.seed import load_spec, seed_universe
from tests.conftest import TEST_USER, make_settings, make_token

pytestmark = pytest.mark.integration

SPEC = load_spec(Path("config/demo/moon_laundromat.yaml"))
HUMAN = Actor("human", "creator@example.com")
AGENT = Actor("agent", "continuity")


async def seed(db: Database) -> uuid.UUID:
    """The demo universe; returns Mira's id."""
    async with db.session() as s:
        await seed_universe(s, SPEC)
        mira = (
            await s.execute(select(models.Entity.id).where(models.Entity.slug == "mira"))
        ).scalar_one()
    return mira


async def asset(db: Database, kind: str = "image", mime: str = "image/png") -> uuid.UUID:
    """An asset row (capsule logic never reads the bytes)."""
    sha = hashlib.sha256(uuid.uuid4().bytes).hexdigest()
    async with db.session() as s:
        row = models.Asset(
            sha256=sha,
            kind=kind,
            mime=mime,
            bytes=1234,
            storage_key=f"cas/sha256/{sha[:2]}/{sha[2:4]}/{sha}.bin",
            width=1024 if kind == "image" else None,
            height=1536 if kind == "image" else None,
        )
        s.add(row)
        await s.flush()
        return row.id


async def reviews(db: Database, item_id: uuid.UUID) -> list[tuple[str, str, list[str]]]:
    async with db.session() as s:
        rows = await s.execute(
            select(models.Review)
            .where(models.Review.item_type == "capsule_item", models.Review.item_id == item_id)
            .order_by(models.Review.created_at)
        )
        return [(r.verdict, r.reviewer, list(r.reasons)) for r in rows.scalars()]


async def test_add_references(db: Database) -> None:
    mira = await seed(db)
    front, voice = await asset(db), await asset(db, "audio", "audio/wav")
    async with db.session() as s:
        svc = CapsuleService(s)
        item = await svc.add(
            mira, front, role="view", actor=HUMAN, tags=["front", "neutral", "front"], view_yaw=270
        )
        assert (item.status, item.is_anchor, item.approved_at) == ("candidate", False, None)
        assert item.tags == ["front", "neutral"] and item.view_yaw == -90
        await svc.add(mira, voice, role="voice", actor=AGENT)

        with pytest.raises(AlreadyExists):
            await svc.add(mira, front, role="view", actor=HUMAN)
        with pytest.raises(InvalidInput, match="voice reference must be audio"):
            await svc.add(mira, front, role="voice", actor=HUMAN)
        with pytest.raises(InvalidInput, match="motion reference must be video"):
            await svc.add(mira, voice, role="motion", actor=HUMAN)
        with pytest.raises(InvalidInput, match="view_pitch"):
            await svc.add(mira, front, role="detail", actor=HUMAN, view_pitch=120)
        with pytest.raises(NotFound):
            await svc.add(uuid.uuid4(), front, role="view", actor=HUMAN)
        with pytest.raises(NotFound):
            await svc.add(mira, uuid.uuid4(), role="view", actor=HUMAN)
        # Same asset, another role: a separate reference.
        await svc.add(mira, front, role="expression", actor=HUMAN, tags=["neutral"])
        assert [i.role for i in await svc.items(mira)] == ["view", "voice", "expression"]
        assert [i.role for i in await svc.items(mira, role="voice")] == ["voice"]


async def test_approve_and_anchor(db: Database) -> None:
    mira = await seed(db)
    front, side = await asset(db), await asset(db)
    async with db.session() as s:
        svc = CapsuleService(s)
        a = await svc.add(mira, front, role="view", actor=HUMAN)
        b = await svc.add(mira, side, role="view", actor=AGENT)

        # An agent may approve an ordinary reference, never make an anchor.
        approved = await svc.approve(b.id, actor=AGENT)
        assert approved.status == "approved" and approved.approved_at is not None
        assert not approved.is_anchor
        with pytest.raises(Forbidden, match="only a human can mark an anchor"):
            await svc.approve(a.id, actor=AGENT, anchor=True)
        assert (await svc.get(a.id)).status == "candidate"

        anchored = await svc.approve(a.id, actor=HUMAN, anchor=True, note="canonical front")
        assert (anchored.status, anchored.is_anchor) == ("approved", True)
        with pytest.raises(InvalidStateTransition, match="already approved"):
            await svc.approve(a.id, actor=HUMAN)
        # An approved reference can be promoted to anchor afterwards.
        promoted = await svc.approve(b.id, actor=HUMAN, anchor=True)
        assert promoted.is_anchor
        assert {i.id for i in await svc.anchors(mira)} == {a.id, b.id}

    assert await reviews(db, a.id) == [("accept", HUMAN.name, ["anchor"])]
    assert await reviews(db, b.id) == [
        ("accept", "agent:continuity", []),
        ("accept", HUMAN.name, ["anchor"]),
    ]


async def test_anchor_role_needs_a_human_and_an_image(db: Database) -> None:
    mira = await seed(db)
    picture, plate = await asset(db), await asset(db, "video", "video/mp4")
    async with db.session() as s:
        svc = CapsuleService(s)
        anchor = await svc.add(mira, picture, role="anchor", actor=AGENT)
        with pytest.raises(Forbidden):
            await svc.approve(anchor.id, actor=AGENT)
        assert (await svc.approve(anchor.id, actor=HUMAN)).is_anchor  # implied by the role
        moving = await svc.add(mira, plate, role="plate", actor=HUMAN)
        with pytest.raises(InvalidInput, match="an anchor must be an image"):
            await svc.approve(moving.id, actor=HUMAN, anchor=True)


async def test_an_anchor_is_retired_by_a_human_only(db: Database) -> None:
    mira = await seed(db)
    front, extra = await asset(db), await asset(db)
    async with db.session() as s:
        svc = CapsuleService(s)
        anchor = await svc.add(mira, front, role="view", actor=HUMAN)
        await svc.approve(anchor.id, actor=HUMAN, anchor=True)
        candidate = await svc.add(mira, extra, role="expression", actor=AGENT)

        with pytest.raises(Forbidden, match="an anchor can only be retired by a human"):
            await svc.retire(anchor.id, actor=AGENT, reason="drifted from the model sheet")
        with pytest.raises(Forbidden):
            await svc.retire(anchor.id, actor=Actor("system", "enrichment"), reason="replace")
        assert (await svc.get(anchor.id)).status == "approved"

        # Ordinary references: an agent may retire them.
        assert (await svc.retire(candidate.id, actor=AGENT, reason="off-model")).status == "retired"

        with pytest.raises(InvalidInput, match="why"):
            await svc.retire(anchor.id, actor=HUMAN, reason="  ")
        retired = await svc.retire(anchor.id, actor=HUMAN, reason="new model sheet")
        assert (retired.status, retired.is_anchor) == ("retired", True)
        assert await svc.anchors(mira) == []
        assert await svc.items(mira) == []
        assert len(await svc.items(mira, statuses=("retired",))) == 2

        with pytest.raises(InvalidStateTransition):
            await svc.retire(anchor.id, actor=HUMAN, reason="again")
        with pytest.raises(InvalidStateTransition):
            await svc.approve(anchor.id, actor=HUMAN)
        # Once retired, the same asset can come back only as a new candidate.
        again = await svc.add(mira, front, role="view", actor=HUMAN)
        assert again.id != anchor.id and again.status == "candidate"

    assert await reviews(db, anchor.id) == [
        ("accept", HUMAN.name, ["anchor"]),
        ("reject", HUMAN.name, ["retired"]),
    ]


# ------------------------------------------------------------------ API
@pytest.fixture
async def api(db: Database, migrated_url: str) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(settings=make_settings(migrated_url), db=db)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test/api/v1",
        headers={"Authorization": f"Bearer {make_token()}"},
    ) as client:
        yield client


async def test_api_capsule_flow(api: httpx.AsyncClient, db: Database) -> None:
    mira = await seed(db)
    front, side = await asset(db), await asset(db)
    base = f"/entities/{mira}/capsule"

    r = await api.post(
        base,
        json={"asset_id": str(front), "role": "view", "tags": ["front"], "view_yaw": 0},
        headers={"Idempotency-Key": "add-front"},
    )
    assert r.status_code == 201, r.text
    item = r.json()
    assert (item["status"], item["is_anchor"], item["role"]) == ("candidate", False, "view")
    assert item["asset"]["id"] == str(front) and item["asset"]["width"] == 1024
    replay = await api.post(
        base,
        json={"asset_id": str(front), "role": "view", "tags": ["front"], "view_yaw": 0},
        headers={"Idempotency-Key": "add-front"},
    )
    assert replay.status_code == 201 and replay.json()["id"] == item["id"]
    duplicate = await api.post(base, json={"asset_id": str(front), "role": "view"})
    assert duplicate.status_code == 409 and duplicate.json()["code"] == "already_exists"
    second = (await api.post(base, json={"asset_id": str(side), "role": "expression"})).json()

    anchored = await api.post(f"/capsule-items/{item['id']}/approve", json={"anchor": True})
    assert anchored.status_code == 200, anchored.text
    assert (anchored.json()["status"], anchored.json()["is_anchor"]) == ("approved", True)
    again = await api.post(f"/capsule-items/{item['id']}/approve", json={})
    assert again.status_code == 409 and again.json()["code"] == "invalid_state_transition"

    listed = (await api.get(base)).json()
    assert [i["id"] for i in listed["items"]] == [item["id"], second["id"]]
    page = (await api.get(base, params={"limit": 1})).json()
    assert len(page["items"]) == 1 and page["next_cursor"]
    rest = (await api.get(base, params={"limit": 1, "cursor": page["next_cursor"]})).json()
    assert [i["id"] for i in rest["items"]] == [second["id"]] and rest["next_cursor"] is None

    # The signed-in human may retire the anchor.
    retired = await api.post(f"/capsule-items/{item['id']}/retire", json={"reason": "new sheet"})
    assert retired.status_code == 200 and retired.json()["status"] == "retired"
    assert [i["id"] for i in (await api.get(base)).json()["items"]] == [second["id"]]
    with_retired = await api.get(base, params={"status": ["retired"]})
    assert [i["id"] for i in with_retired.json()["items"]] == [item["id"]]
    assert (await api.get(f"/capsule-items/{item['id']}")).json()["status"] == "retired"
    assert await reviews(db, uuid.UUID(item["id"])) == [
        ("accept", TEST_USER, ["anchor"]),
        ("reject", TEST_USER, ["retired"]),
    ]


async def test_api_capsule_errors(api: httpx.AsyncClient, db: Database) -> None:
    mira = await seed(db)
    voice = await asset(db, "audio", "audio/wav")
    r = await api.post(f"/entities/{mira}/capsule", json={"asset_id": str(voice), "role": "view"})
    assert r.status_code == 422 and r.json()["code"] == "invalid_input"
    r = await api.post(f"/entities/{mira}/capsule", json={"asset_id": str(voice), "role": "hero"})
    assert r.status_code == 422
    r = await api.get(f"/entities/{uuid.uuid4()}/capsule")
    assert r.status_code == 404
    r = await api.post(f"/capsule-items/{uuid.uuid4()}/approve", json={})
    assert r.status_code == 404 and r.json()["code"] == "not_found"
    r = await api.post(f"/capsule-items/{uuid.uuid4()}/retire", json={"reason": ""})
    assert r.status_code == 422
