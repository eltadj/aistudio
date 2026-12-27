"""D-03: « Comptes de diffusion »: who is connected, and what happens when a network closes."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass

import httpx
import pytest
from sqlalchemy import select

from services.api.main import create_app
from services.worker.main import studio_deps
from studio_core.assets import ObjectStore
from studio_core.config import load_distribution_config
from studio_core.db import models
from studio_core.db.session import Database
from studio_core.deps import StudioDeps
from studio_core.distribution.base import Account
from studio_core.distribution.fake import FakeNetworks
from studio_core.distribution.publishers import Publishers
from studio_core.errors import AccessLost, DeliveryUnavailable
from tests.conftest import ROOT, make_settings, make_token

pytestmark = pytest.mark.integration
AUTH = {"Authorization": f"Bearer {make_token()}"}


@dataclass
class Page:
    api: httpx.AsyncClient
    deps: StudioDeps
    world: FakeNetworks
    publishers: Publishers

    async def read(self) -> dict:  # type: ignore[type-arg]
        r = await self.api.get("/distribution")
        assert r.status_code == 200, r.text
        return r.json()  # type: ignore[no-any-return]

    async def check(self, **body: str) -> dict:  # type: ignore[type-arg]
        r = await self.api.post("/distribution/accounts/check", json=body)
        assert r.status_code == 200, r.text
        return r.json()  # type: ignore[no-any-return]


@pytest.fixture
async def page(db: Database, migrated_url: str, object_store: ObjectStore) -> AsyncIterator[Page]:
    world = FakeNetworks.demo()
    publishers = Publishers(load_distribution_config(ROOT / "config"), fakes=world)
    settings = make_settings(migrated_url)
    app = create_app(settings=settings, db=db, store=object_store, publishers=publishers)
    deps = studio_deps(settings, db, object_store, publishers=publishers)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test/api/v1", headers=AUTH
    ) as client:
        yield Page(client, deps, world, publishers)


def states(page: dict) -> dict[str, str]:  # type: ignore[type-arg]
    return {a["network"]: a["state"] for a in page["accounts"]}


async def test_the_accounts_are_read_at_their_services(page: Page) -> None:
    before = await page.read()
    assert before["accounts"] == []
    assert [(s["label"], s["ready"], s["played"], s["checked_at"]) for s in before["services"]] == [
        ("Buffer", True, True, None),
        ("Zernio", True, True, None),
    ]
    assert [n["id"] for n in before["networks"]] == [
        "tiktok",
        "instagram",
        "youtube",
        "facebook",
        "x",
    ]
    after = await page.check()
    assert [(a["network"], a["name"], a["service"]) for a in after["accounts"]] == [
        ("tiktok", "@studio.demo", "buffer"),
        ("instagram", "@studio.demo", "buffer"),
        ("youtube", "Studio Démo", "zernio"),
        ("facebook", "Studio Démo (Page)", "zernio"),
        ("x", "@studiodemo", "buffer"),
    ]
    assert all(s["checked_at"] and s["problem"] is None for s in after["services"])
    # What the services still take, as they last said it.
    assert {s["quota"]["limit"] for s in after["services"]} == {3000}
    assert await page.read() == after
    # Checked twice, listed once.
    assert len((await page.check())["accounts"]) == 5


async def test_an_account_the_network_closed(page: Page) -> None:
    await page.check()
    page.world.accounts["youtube"] = page.world.accounts["youtube"].model_copy(
        update={"state": "reconnect", "said": "Token expired"}
    )
    after = await page.check(service="zernio")
    [youtube] = [a for a in after["accounts"] if a["network"] == "youtube"]
    assert (youtube["state"], youtube["said"]) == ("reconnect", "Token expired")
    assert states(after)["tiktok"] == "connected"
    page.world.set_state("youtube", "connected")
    page.world.accounts["youtube"] = page.world.accounts["youtube"].model_copy(
        update={"said": None}
    )
    [youtube] = [a for a in (await page.check())["accounts"] if a["network"] == "youtube"]
    assert (youtube["state"], youtube["said"]) == ("connected", None)


async def test_an_account_disconnected_at_the_service_leaves_the_page(page: Page) -> None:
    await page.check()
    del page.world.accounts["facebook"]
    page.world.accounts["x"] = Account(network="x", external_id="another", name="@autre")
    after = await page.check()
    assert "facebook" not in states(after)
    assert [a["name"] for a in after["accounts"] if a["network"] == "x"] == ["@autre"]
    async with page.deps.db.session() as s:
        a = models.DistributionAccount
        rows = (await s.scalars(select(a).where(a.state == "gone"))).all()
        assert {r.network for r in rows} == {"facebook", "x"}  # what was sent still names them


async def test_a_service_that_does_not_answer_says_so(
    page: Page, monkeypatch: pytest.MonkeyPatch
) -> None:
    from studio_core.distribution.fake import FakePublisher

    await page.check()

    async def closed(self: FakePublisher) -> list[Account]:
        if self.provider == "buffer":
            raise AccessLost("invalid key")
        raise DeliveryUnavailable("HTTP 503")

    monkeypatch.setattr(FakePublisher, "accounts", closed)
    after = await page.check()
    assert {s["id"]: (s["problem"], s["said"]) for s in after["services"]} == {
        "buffer": ("key", "invalid key"),
        "zernio": ("down", "HTTP 503"),
    }
    # What was known stays: nobody was disconnected because a service was down.
    assert len(after["accounts"]) == 5


async def test_without_a_key_nothing_is_asked(page: Page) -> None:
    page.publishers.fakes = None  # as in production before the keys are there
    after = await page.check()
    assert [(s["ready"], s["checked_at"]) for s in after["services"]] == [(False, None)] * 2
    assert after["accounts"] == []


async def test_a_service_nobody_knows(page: Page) -> None:
    r = await page.api.post("/distribution/accounts/check", json={"service": "nobody"})
    assert r.status_code == 404
