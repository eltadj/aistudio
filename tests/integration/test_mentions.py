"""U1-06: GET /mentions (suggestions and current names) and POST /prompts/resolve."""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import select, update

from services.api.main import create_app
from studio_core.assets import Actor, CapsuleService
from studio_core.config import MentionsConfig
from studio_core.db import models
from studio_core.db.session import Database
from studio_core.ledger.seed import load_spec, seed_universe
from tests.conftest import make_settings, make_token

pytestmark = pytest.mark.integration

SPEC = load_spec(Path("config/demo/moon_laundromat.yaml"))
HUMAN = Actor("human", "creator@example.com")


@pytest.fixture
async def app(db: Database, migrated_url: str) -> Any:
    return create_app(settings=make_settings(migrated_url), db=db)


@pytest.fixture
async def api(app: Any) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test/api/v1",
        headers={"Authorization": f"Bearer {make_token()}"},
    ) as client:
        yield client


async def seed(db: Database) -> tuple[uuid.UUID, dict[str, uuid.UUID]]:
    """The demo universe; returns its id and its entities' ids by slug."""
    async with db.session() as s:
        await seed_universe(s, SPEC)
        rows = (await s.execute(select(models.Entity.slug, models.Entity.id))).all()
        universe = (await s.execute(select(models.Universe.id))).scalar_one()
    return universe, dict(rows)


async def image(db: Database, thumbnail: uuid.UUID | None = None) -> uuid.UUID:
    sha = hashlib.sha256(uuid.uuid4().bytes).hexdigest()
    async with db.session() as s:
        row = models.Asset(
            sha256=sha,
            kind="image",
            mime="image/png",
            bytes=1234,
            storage_key=f"cas/sha256/{sha[:2]}/{sha[2:4]}/{sha}.bin",
            width=1024,
            height=1536,
            meta={"thumbnail_asset_id": str(thumbnail)} if thumbnail else {},
        )
        s.add(row)
        await s.flush()
        return row.id


async def reference(db: Database, entity: uuid.UUID, *, anchor: bool = False) -> uuid.UUID:
    """An approved reference of `entity`; returns the asset its thumbnail is."""
    thumb = await image(db)
    picture = await image(db, thumbnail=thumb)
    async with db.session() as s:
        svc = CapsuleService(s)
        item = await svc.add(entity, picture, role="view", actor=HUMAN)
        await svc.approve(item.id, actor=HUMAN, anchor=anchor)
    return thumb


async def names(api: httpx.AsyncClient, universe: uuid.UUID, **params: Any) -> list[str]:
    r = await api.get("/mentions", params={"universe_id": str(universe), **params})
    assert r.status_code == 200, r.text
    return [m["name"] for m in r.json()]


async def test_suggestions_rank_prefix_then_similarity(
    api: httpx.AsyncClient, db: Database
) -> None:
    universe, _ = await seed(db)
    assert await names(api, universe) == ["Gus", "Mira", "Moon Laundromat", "red sock"]
    assert await names(api, universe, q="mi") == ["Mira"]
    assert await names(api, universe, q="@MI") == ["Mira"]  # the trigger and case are ignored
    assert await names(api, universe, q="m") == ["Mira", "Moon Laundromat"]
    assert await names(api, universe, q="sock") == ["red sock"]
    assert await names(api, universe, q="mria") == ["Mira"]  # a typo
    assert await names(api, universe, q="zzz") == []
    assert await names(api, universe, kinds=["location", "prop"]) == ["Moon Laundromat", "red sock"]


async def test_a_suggestion_carries_what_the_picker_shows(
    api: httpx.AsyncClient, db: Database
) -> None:
    universe, ids = await seed(db)
    r = await api.get("/mentions", params={"universe_id": str(universe), "q": "mira"})
    [mira] = r.json()
    assert mira == {
        "id": str(ids["mira"]),
        "universe_id": str(universe),
        "kind": "character",
        "slug": "mira",
        "name": "Mira",
        "lifecycle": "canonical",
        "thumbnail_asset_id": None,
        "summary": "girl, 12, curly black hair, yellow raincoat",
        "capsule_version": None,  # no capsule version published yet
    }
    # The first approved reference gives the thumbnail; an anchor comes first.
    first = await reference(db, ids["mira"])
    r = await api.get("/mentions", params={"universe_id": str(universe), "q": "mira"})
    assert r.json()[0]["thumbnail_asset_id"] == str(first)
    anchor = await reference(db, ids["mira"], anchor=True)
    r = await api.get("/mentions", params={"universe_id": str(universe), "q": "mira"})
    assert r.json()[0]["thumbnail_asset_id"] == str(anchor)


async def test_the_limit_comes_from_config(app: Any, api: httpx.AsyncClient, db: Database) -> None:
    universe, _ = await seed(db)
    app.state.ui_config = app.state.ui_config.model_copy(
        update={"mentions": MentionsConfig(limit=2, min_similarity=0.6)}
    )
    assert await names(api, universe) == ["Gus", "Mira"]


async def test_ids_give_current_names(api: httpx.AsyncClient, db: Database) -> None:
    universe, ids = await seed(db)
    stranger = uuid.uuid4()
    asked = [ids["gus"], stranger, ids["mira"]]
    assert await names(api, universe, ids=[str(i) for i in asked]) == ["Gus", "Mira"]
    async with db.session() as s:
        await s.execute(
            update(models.Entity).where(models.Entity.id == ids["mira"]).values(name="Mirabelle")
        )
    assert await names(api, universe, ids=[str(ids["mira"])]) == ["Mirabelle"]


async def test_lifecycle_and_archived_entities(api: httpx.AsyncClient, db: Database) -> None:
    """L1-01: a suggestion carries the entity's lifecycle; an archived entity is not offered,
    but a stored mention of it still reads its name."""
    universe, ids = await seed(db)
    async with db.session() as s:
        await s.execute(
            update(models.Entity).where(models.Entity.id == ids["mira"]).values(lifecycle="draft")
        )
        await s.execute(
            update(models.Entity).where(models.Entity.id == ids["gus"]).values(lifecycle="archived")
        )
    r = await api.get("/mentions", params={"universe_id": str(universe)})
    assert [(m["name"], m["lifecycle"]) for m in r.json()] == [
        ("Mira", "draft"),
        ("Moon Laundromat", "canonical"),
        ("red sock", "canonical"),
    ]
    r = await api.get("/mentions", params={"universe_id": str(universe), "ids": [str(ids["gus"])]})
    assert [(m["name"], m["lifecycle"]) for m in r.json()] == [("Gus", "archived")]


async def test_errors(api: httpx.AsyncClient, app: Any, db: Database) -> None:
    await seed(db)
    r = await api.get("/mentions", params={"universe_id": str(uuid.uuid4())})
    assert r.status_code == 404
    r = await api.get("/mentions")
    assert r.status_code == 422
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test/api/v1"
    ) as anonymous:
        assert (
            await anonymous.get("/mentions", params={"universe_id": str(uuid.uuid4())})
        ).status_code == 401


def mention(entity: uuid.UUID, slug: str, label: str) -> dict[str, Any]:
    return {"kind": "mention", "entity": {"entity_id": str(entity), "slug": slug}, "label": label}


async def test_resolve_refreshes_labels(api: httpx.AsyncClient, db: Database) -> None:
    universe, ids = await seed(db)
    prompt = {
        "segments": [
            {"kind": "text", "text": "le frère de "},
            mention(ids["mira"], "mira-old", "Mirra"),
            {"kind": "text", "text": " et "},
            mention(ids["gus"], "gus", "Gus"),
            {"kind": "text", "text": " regardent "},
            mention(ids["mira"], "mira", "Mira"),
        ],
        "language": "fr",
    }
    r = await api.post("/prompts/resolve", json={"universe_id": str(universe), "prompt": prompt})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["text"] == "le frère de @Mira et @Gus regardent @Mira"
    assert [m["name"] for m in body["mentions"]] == ["Mira", "Gus"]
    first = body["prompt"]["segments"][1]
    assert (first["entity"]["entity_id"], first["entity"]["slug"], first["label"]) == (
        str(ids["mira"]),
        "mira",
        "Mira",
    )
    assert body["prompt"]["language"] == "fr"


async def test_resolve_refuses_unknown_entities(api: httpx.AsyncClient, db: Database) -> None:
    universe, _ = await seed(db)
    stranger = uuid.uuid4()
    prompt = {"segments": [mention(stranger, "ghost", "Ghost")]}
    r = await api.post("/prompts/resolve", json={"universe_id": str(universe), "prompt": prompt})
    assert r.status_code == 422
    problem = r.json()
    assert problem["code"] == "invalid_input" and problem["entity_ids"] == [str(stranger)]
    # "@Name" typed as text is not a mention: nothing to check.
    plain = {"segments": [{"kind": "text", "text": "@Ghost"}]}
    r = await api.post("/prompts/resolve", json={"universe_id": str(universe), "prompt": plain})
    assert r.status_code == 200 and r.json()["mentions"] == []
