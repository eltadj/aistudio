"""U1-07: the library's cards, filters and facets (GET /universes/{id}/entities)."""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import AsyncIterator, Sequence
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from services.api.main import create_app
from studio_core.assets import Actor, CapsuleService
from studio_core.config import LibraryConfig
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
    async with db.session() as s:
        await seed_universe(s, SPEC)
        rows = (await s.execute(select(models.Entity.slug, models.Entity.id))).all()
        universe = (await s.execute(select(models.Universe.id))).scalar_one()
    return universe, dict(rows)


async def reference(
    db: Database,
    entity: uuid.UUID,
    tags: Sequence[str] = (),
    *,
    approve: bool = True,
    anchor: bool = False,
) -> uuid.UUID:
    """A reference image of `entity` (its own thumbnail); returns the image's asset id."""
    sha = hashlib.sha256(uuid.uuid4().bytes).hexdigest()
    async with db.session() as s:
        asset = models.Asset(
            sha256=sha,
            kind="image",
            mime="image/png",
            bytes=1234,
            storage_key=f"cas/sha256/{sha[:2]}/{sha[2:4]}/{sha}.bin",
            width=768,
            height=1024,
        )
        s.add(asset)
        await s.flush()
        svc = CapsuleService(s)
        item = await svc.add(entity, asset.id, role="view", actor=HUMAN, tags=tags)
        if approve:
            await svc.approve(item.id, actor=HUMAN, anchor=anchor)
        return asset.id


async def page(api: httpx.AsyncClient, universe: uuid.UUID, **params: Any) -> dict[str, Any]:
    r = await api.get(f"/universes/{universe}/entities", params=params)
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


def slugs(body: dict[str, Any]) -> list[str]:
    return [e["slug"] for e in body["items"]]


async def test_cards_carry_image_badge_tags_and_counts(
    api: httpx.AsyncClient, db: Database
) -> None:
    universe, ids = await seed(db)
    body = await page(api, universe)
    assert slugs(body) == ["gus", "mira", "laundromat", "red-sock"]  # by name
    gus = body["items"][0]
    assert gus["lifecycle"] == "canonical"
    assert gus["thumbnail_asset_id"] is None
    assert (gus["tags"], gus["references"], gus["anchors"], gus["candidates"]) == ([], 0, 0, 0)

    first = await reference(db, ids["mira"], ["yellow raincoat", "curly hair"])
    anchor = await reference(db, ids["mira"], ["yellow raincoat"], anchor=True)
    await reference(db, ids["mira"], ["scarf"], approve=False)
    mira = (await page(api, universe, slug="mira"))["items"][0]
    assert mira["thumbnail_asset_id"] == str(anchor) != str(first)  # anchors first
    assert mira["image_asset_id"] == str(anchor)  # the full image, for the viewer
    assert (mira["thumbnail_width"], mira["thumbnail_height"]) == (768, 1024)
    # Tags of approved references only, most used first.
    assert mira["tags"] == ["yellow raincoat", "curly hair"]
    assert (mira["references"], mira["anchors"], mira["candidates"]) == (2, 1, 1)


async def test_filters_by_kind_lifecycle_tag_and_text(api: httpx.AsyncClient, db: Database) -> None:
    universe, ids = await seed(db)
    await reference(db, ids["mira"], ["raincoat"])
    await reference(db, ids["gus"], ["raincoat", "glasses"])

    assert slugs(await page(api, universe, kind="character")) == ["gus", "mira"]
    assert slugs(await page(api, universe, kind=["location", "prop"])) == [
        "laundromat",
        "red-sock",
    ]
    assert slugs(await page(api, universe, lifecycle=["canonical"])) == [
        "gus",
        "mira",
        "laundromat",
        "red-sock",
    ]
    assert slugs(await page(api, universe, lifecycle=["draft", "candidate"])) == []
    assert slugs(await page(api, universe, tag="raincoat")) == ["gus", "mira"]
    assert slugs(await page(api, universe, tag=["RAINCOAT", "glasses"])) == ["gus"]  # all tags
    # The text: the name first (accents and case ignored), then summary and tags.
    assert slugs(await page(api, universe, q="MÍR")) == ["mira"]
    assert slugs(await page(api, universe, q="sock")) == ["red-sock"]
    assert slugs(await page(api, universe, q="glasses")) == ["gus"]
    assert slugs(await page(api, universe, q="raincoat")) == ["gus", "mira"]
    assert slugs(await page(api, universe, q="zzz")) == []
    r = await api.get(f"/universes/{universe}/entities", params={"lifecycle": "lost"})
    assert r.status_code == 422


async def test_facets_count_what_each_value_would_leave(
    app: Any, api: httpx.AsyncClient, db: Database
) -> None:
    universe, ids = await seed(db)
    await reference(db, ids["mira"], ["raincoat", "curly hair"])
    await reference(db, ids["gus"], ["raincoat"])

    facets = (await page(api, universe))["facets"]
    assert facets["kinds"] == {"character": 2, "location": 1, "prop": 1}
    assert facets["lifecycles"] == {"canonical": 4}
    assert facets["tags"] == [{"tag": "raincoat", "count": 2}, {"tag": "curly hair", "count": 1}]
    # A filter does not shrink its own facet, only the others.
    facets = (await page(api, universe, kind="location"))["facets"]
    assert facets["kinds"] == {"character": 2, "location": 1, "prop": 1}
    assert facets["tags"] == []
    facets = (await page(api, universe, tag="curly hair"))["facets"]
    assert facets["kinds"] == {"character": 1}
    assert facets["tags"][0] == {"tag": "raincoat", "count": 2}
    # The tag list is capped by config, most used first.
    app.state.ui_config = app.state.ui_config.model_copy(
        update={"library": LibraryConfig(tag_facets=1)}
    )
    assert (await page(api, universe))["facets"]["tags"] == [{"tag": "raincoat", "count": 2}]


async def test_pages_follow_the_ranking(api: httpx.AsyncClient, db: Database) -> None:
    universe, _ = await seed(db)
    seen: list[str] = []
    cursor = None
    while True:
        body = await page(api, universe, q="m", limit=1, **({"cursor": cursor} if cursor else {}))
        seen += slugs(body)
        if not (cursor := body["next_cursor"]):
            break
    # Two prefixes, by name; "m" is too short to look into summaries.
    assert seen == ["mira", "laundromat"]


async def test_an_entity_s_own_lifecycle_image_and_tags_come_first(
    api: httpx.AsyncClient, db: Database
) -> None:
    """L1-01: `entities.lifecycle`, `thumbnail_asset_id` and `tags` are read when set."""
    universe, ids = await seed(db)
    await reference(db, ids["mira"], ["raincoat", "curly hair"], anchor=True)
    chosen = await reference(db, ids["gus"], approve=False)  # not approved, set by hand
    async with db.session() as s:
        mira = await s.get(models.Entity, ids["mira"])
        gus = await s.get(models.Entity, ids["gus"])
        assert mira is not None and gus is not None
        mira.tags = ["Curly hair", "red boots"]  # the capsule's "curly hair" is not repeated
        gus.thumbnail_asset_id = chosen
        gus.lifecycle = "archived"

    cards = {e["slug"]: e for e in (await page(api, universe, lifecycle="archived"))["items"]}
    assert set(cards) == {"gus"}
    assert cards["gus"]["thumbnail_asset_id"] == str(chosen)
    assert cards["gus"]["image_asset_id"] == str(chosen)
    assert (cards["gus"]["thumbnail_width"], cards["gus"]["thumbnail_height"]) == (768, 1024)
    body = await page(api, universe)
    assert "gus" not in slugs(body)  # archived is hidden unless asked
    # its facet still counts it, so it can be ticked
    assert body["facets"]["lifecycles"] == {"archived": 1, "canonical": 3}
    mira_card = next(e for e in body["items"] if e["slug"] == "mira")
    assert mira_card["tags"] == ["Curly hair", "red boots", "raincoat"]
    assert slugs(await page(api, universe, tag="red boots")) == ["mira"]
