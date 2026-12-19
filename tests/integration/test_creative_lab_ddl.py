"""L1-01: the revision 2 schema (drafts, generations, takes as their production view)."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from decimal import Decimal
from typing import Any

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from services.api.main import create_app
from studio_core.db import models
from studio_core.db.session import Database
from studio_core.ledger.projections import Projector
from tests.conftest import make_settings, make_token

pytestmark = pytest.mark.integration
AUTH = {"Authorization": f"Bearer {make_token()}"}


@pytest.fixture
async def api(db: Database, migrated_url: str) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(settings=make_settings(migrated_url), db=db)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test/api/v1", headers=AUTH
    ) as client:
        yield client


async def universe_with_mira(api: httpx.AsyncClient) -> tuple[str, str]:
    u = (await api.post("/universes", json={"slug": "moon", "name": "Moon"})).json()
    r = await api.post(
        f"/universes/{u['id']}/entities",
        json={"kind": "character", "slug": "mira", "name": "Mira", "core": {"eyes": "brown"}},
    )
    assert r.status_code == 201, r.text
    return u["id"], r.json()["entity"]["id"]


async def add_entity(db: Database, universe_id: str, slug: str, lifecycle: str) -> uuid.UUID:
    """An entity row the Lab would write (no EntityCreated event: not in the canon)."""
    async with db.session() as s:
        entity = models.Entity(
            universe_id=uuid.UUID(universe_id),
            kind="character",
            slug=slug,
            name=slug.capitalize(),
            lifecycle=lifecycle,
            created_by="test@example.com",
        )
        s.add(entity)
        await s.flush()
        return entity.id


async def test_existing_entities_are_canonical(api: httpx.AsyncClient, db: Database) -> None:
    _, mira = await universe_with_mira(api)
    async with db.session() as s:
        row = await s.get(models.Entity, uuid.UUID(mira))
    assert row is not None
    assert (row.lifecycle, row.created_by, row.tags, row.thumbnail_asset_id) == (
        "canonical",
        "system",
        [],
        None,
    )


@pytest.mark.parametrize("lifecycle", ["draft", "candidate"])
async def test_a_draft_has_no_state_in_the_canon(
    api: httpx.AsyncClient, db: Database, lifecycle: str
) -> None:
    uid, mira = await universe_with_mira(api)
    zoe = await add_entity(db, uid, "zoe", lifecycle)

    r = await api.get(f"/entities/{zoe}/state")
    assert r.status_code == 409, r.text
    problem = r.json()
    assert (problem["code"], problem["lifecycle"]) == ("entity_is_draft", lifecycle)
    assert r.headers["content-type"].startswith("application/problem+json")
    assert (await api.get(f"/entities/{mira}/state")).json()["core"] == {"eyes": "brown"}

    # Its record is readable, with an empty state and no history.
    record = (await api.get(f"/entities/{zoe}")).json()
    assert record["entity"]["slug"] == "zoe" and record["state"]["core"] == {}
    assert (await api.get(f"/entities/{zoe}/history")).json()["items"] == []

    async with db.session() as s:
        world = await Projector(s).world(uuid.UUID(uid))
    assert set(world.entities) == {uuid.UUID(mira)}

    # Nothing can write events about it before it enters the canon.
    r = await api.post(
        "/change-sets",
        json={
            "universe_id": uid,
            "summary": "Zoé gets a raincoat",
            "ops": [
                {
                    "subject_id": str(zoe),
                    "at": {"episode": 1, "scene": 1, "beat": 0, "shot": 0},
                    "event": {"type": "OutfitChanged", "outfit_slug": "raincoat"},
                }
            ],
        },
    )
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "invalid"
    codes = {i["code"] for i in r.json()["validation"]["errors"]}
    assert codes == {"unknown_entity"}


async def test_archiving_frees_the_slug(api: httpx.AsyncClient, db: Database) -> None:
    uid, _ = await universe_with_mira(api)
    await add_entity(db, uid, "zoe", "archived")
    await add_entity(db, uid, "zoe", "draft")  # the archived one does not hold the slug
    with pytest.raises(IntegrityError):
        await add_entity(db, uid, "zoe", "candidate")

    await add_entity(db, uid, "gus", "archived")
    r = await api.post(
        f"/universes/{uid}/entities", json={"kind": "character", "slug": "gus", "name": "Gus"}
    )
    assert r.status_code == 201, r.text
    taken = await api.post(
        f"/universes/{uid}/entities", json={"kind": "character", "slug": "mira", "name": "Mira 2"}
    )
    assert taken.status_code == 422


async def _unit(s: Any, universe_id: uuid.UUID) -> tuple[models.Episode, models.GenerationUnit]:
    series = models.Series(universe_id=universe_id, slug="moon", name="Moon")
    s.add(series)
    await s.flush()
    episode = models.Episode(series_id=series.id, number=14, branch="ep-14")
    s.add(episode)
    await s.flush()
    unit = models.GenerationUnit(
        episode_id=episode.id,
        key="ep14.uA",
        shot_ids=[],
        backend_id="fake_video",
        unit_ir={},
        reference_package={},
        cache_key="c" * 64,
    )
    s.add(unit)
    await s.flush()
    return episode, unit


async def test_a_take_is_the_production_view_of_a_generation(
    api: httpx.AsyncClient, db: Database
) -> None:
    uid, _ = await universe_with_mira(api)
    universe_id = uuid.UUID(uid)
    async with db.session() as s:
        episode, unit = await _unit(s, universe_id)
        exploration = models.Exploration(universe_id=universe_id, kind="character", title="Zoé")
        s.add(exploration)
        asset = models.Asset(
            sha256="d" * 64, kind="video", mime="video/mp4", bytes=10, storage_key="cas/d.mp4"
        )
        s.add(asset)
        await s.flush()
        lab = models.Generation(
            universe_id=universe_id,
            exploration_id=exploration.id,
            media="video",
            operator="generate",
            backend_id="fake_video",
            model="fake-video-1",
            spec={"media": "video"},
            request={"prompt": "Zoé"},
            request_hash="e" * 64,
            created_by="test@example.com",
        )
        s.add(lab)
        await s.flush()
        output = models.GenerationOutput(generation_id=lab.id, index=0, asset_id=asset.id)
        s.add(output)
        await s.flush()
        # A Lab video adopted as a take (PLAN-R2): the take points at the generation.
        s.add(
            models.Take(unit_id=unit.id, operator="adopt", status="candidate", generation_id=lab.id)
        )
        s.add(
            models.CostLedgerEntry(
                episode_id=None,
                generation_id=lab.id,
                scope="lab",
                provider="fake_video",
                kind="reservation",
                units=Decimal(5),
                unit="seconds",
                usd=Decimal("0.5"),
            )
        )
        edit = models.Generation(
            universe_id=universe_id,
            episode_id=episode.id,
            media="video",
            operator="edit",
            backend_id="fake_video",
            model="fake-video-1",
            spec={"media": "video"},
            parent_generation_id=lab.id,
            source_output_id=output.id,
            instruction="add rain",
            created_by="agent:director",
        )
        s.add(edit)
        await s.flush()
        lab_id, output_id, edit_id, unit_id = lab.id, output.id, edit.id, unit.id

    async with db.session() as s:
        take = (await s.execute(select(models.Take))).scalar_one()
        assert (take.generation_id, take.operator, take.repair_depth) == (lab_id, "adopt", 0)
        stored = await s.get(models.Generation, edit_id)
        assert stored is not None
        assert (stored.status, stored.attempts, stored.mode) == ("queued", 0, "copilot")
        assert (stored.parent_generation_id, stored.source_output_id) == (lab_id, output_id)
        out = await s.get(models.GenerationOutput, output_id)
        assert out is not None and (out.state, out.tags, out.scores) == ("new", [], {})

    # One take per generation; outputs, costs and takes point at real generations.
    bad: list[Any] = [
        models.Take(unit_id=unit_id, generation_id=lab_id),
        models.Take(unit_id=unit_id, generation_id=uuid.uuid4()),
        models.GenerationOutput(generation_id=lab_id, index=0, asset_id=asset.id),
        models.GenerationOutput(generation_id=lab_id, index=1, asset_id=asset.id, rating=6),
        models.CostLedgerEntry(
            generation_id=uuid.uuid4(),
            scope="lab",
            provider="fake",
            kind="reservation",
            units=Decimal(1),
            unit="images",
            usd=Decimal(0),
        ),
    ]
    for row in bad:
        with pytest.raises(IntegrityError):
            async with db.session() as s:
                s.add(row)
                await s.flush()
