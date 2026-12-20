"""M3-10: BudgetGuard scopes (episode, lab, system), estimates and GET /budget."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from services.api.main import create_app
from studio_core.config import BudgetConfig
from studio_core.db import models
from studio_core.db.session import Database
from studio_core.errors import BudgetExceeded, ConfirmationRequired, InvalidInput
from studio_core.providers.base import ProviderRequest
from studio_core.providers.budget import BudgetGuard
from studio_core.providers.registry import load_capabilities
from tests.conftest import make_settings, make_token
from tests.factories import resolve, spec
from tests.integration.test_budget import make_episode

pytestmark = pytest.mark.integration

CONFIG = Path(__file__).resolve().parents[2] / "config"
CAPS = load_capabilities(CONFIG)


def config(**overrides: Any) -> BudgetConfig:
    values: dict[str, Any] = {
        "daily_cap_usd": 1000,
        "lab_daily_cap_usd": 30,
        "llm_tokens_per_episode": 2_000_000,
    }
    return BudgetConfig.model_validate({**values, **overrides})


async def make_generation(db: Database) -> uuid.UUID:
    """A Lab generation row for the ledger to point at (foreign key since L1-01)."""
    async with db.session() as s:
        universe = models.Universe(slug=f"u-{uuid.uuid4().hex[:8]}", name="Moon Laundromat")
        s.add(universe)
        await s.flush()
        generation = models.Generation(
            universe_id=universe.id,
            media="video",
            operator="generate",
            backend_id="fake.video",
            model="fake-video",
            spec={},
            created_by="test@example.com",
        )
        s.add(generation)
        await s.flush()
        return generation.id


async def ledger(db: Database) -> list[models.CostLedgerEntry]:
    async with db.session() as s:
        entry = models.CostLedgerEntry
        return list((await s.scalars(select(entry).order_by(entry.created_at))).all())


# ---------------------------------------------------------------- lab scope
async def test_twenty_concurrent_lab_reservations_never_exceed_the_lab_cap(db: Database) -> None:
    guard = BudgetGuard(db, config(lab_daily_cap_usd=10))

    async def reserve() -> object:
        return await guard.reserve(
            provider="meta.muse-image-2", usd="0.75", units=4, unit="images", scope="lab"
        )

    results = await asyncio.gather(*(reserve() for _ in range(20)), return_exceptions=True)
    refused = [r for r in results if isinstance(r, BaseException)]
    assert len(results) - len(refused) == 13  # 13 x 0.75 = 9.75 <= 10 < 10.5
    assert all(isinstance(r, BudgetExceeded) for r in refused), refused
    assert {r.extra["scope"] for r in refused} == {"lab"}  # type: ignore[union-attr]
    assert await guard.lab_spend() == Decimal("9.75")
    assert {r.scope for r in await ledger(db)} == {"lab"}

    # System calls (no episode, no Lab) only draw on the global daily cap.
    await guard.reserve(provider="modal.embed", usd="5", units=10, unit="gpu_seconds")
    assert await guard.lab_spend() == Decimal("9.75")
    assert await guard.daily_spend() == Decimal("14.75")


async def test_a_lab_reservation_never_touches_an_episode_budget(db: Database) -> None:
    episode_id = await make_episode(db, budget="5")
    guard = BudgetGuard(db, config(daily_cap_usd=12, lab_daily_cap_usd=30))
    generation_id = await make_generation(db)
    lab = await guard.reserve(
        provider="fake.image",
        usd="4",
        units=4,
        unit="images",
        scope="lab",
        generation_id=generation_id,
    )
    assert (lab.scope, lab.episode_id, lab.generation_id) == ("lab", None, generation_id)
    settled = await guard.settle(lab.id, "3.5")
    assert (settled.scope, settled.generation_id) == ("lab", generation_id)

    totals = await guard.episode_budget(episode_id)
    assert (totals.spent_usd, totals.reserved_usd, totals.remaining_usd) == (0, 0, Decimal(5))
    async with db.session() as s:
        episode = await s.get(models.Episode, episode_id)
        assert episode is not None and (episode.spent_usd, episode.reserved_usd) == (0, 0)

    # The episode spends its own budget, which the Lab cap ignores.
    ep = await guard.reserve(
        provider="fake.video", usd="5", units=6, unit="seconds", episode_id=episode_id
    )
    assert ep.scope == "episode"
    assert await guard.lab_spend() == Decimal("3.5")
    # Both count against the global daily cap: 3.5 + 5 + 4 > 12.
    with pytest.raises(BudgetExceeded) as refused:
        await guard.reserve(provider="fake.image", usd="4", units=4, unit="images", scope="lab")
    assert refused.value.extra["scope"] == "daily"


async def test_scope_follows_the_episode(db: Database) -> None:
    episode_id = await make_episode(db)
    guard = BudgetGuard(db, config())
    with pytest.raises(InvalidInput, match="lab reservation has no episode"):
        await guard.reserve(
            provider="x", usd=1, units=1, unit="images", scope="lab", episode_id=episode_id
        )
    with pytest.raises(InvalidInput, match="needs episode_id"):
        await guard.reserve(provider="x", usd=1, units=1, unit="images", scope="episode")
    system = await guard.reserve(provider="x", usd=1, units=1, unit="images")
    assert system.scope == "system"
    async with guard.spend(
        provider="x", usd="0.5", units=1, unit="images", episode_id=episode_id
    ) as spend:
        assert spend.reservation.scope == "episode"
    assert [r.scope for r in await ledger(db)] == ["system", "episode", "episode"]


# ---------------------------------------------------------------- estimate
@pytest.mark.parametrize(
    ("backend_id", "overrides", "kwargs"),
    [
        ("fake.image", {"cost_usd_per_image": 0.04}, {"media": "image", "n_outputs": 3}),
        ("fake.video", {"cost_usd_per_s": 0.16}, {"params": {"duration": 6, "ratio": "9:16"}}),
        (
            "fake.audio",
            {"cost_usd_per_1k_chars": 0.3},
            {
                "media": "audio",
                "operator": "voice_design",
                "images": 0,
                "params": {},
                "prompt": "A small, raspy sock-puppet voice, nervous and fast. " * 4,
                "n_outputs": 3,
            },
        ),
    ],
)
async def test_the_estimate_is_the_settled_amount_for_fakes(
    db: Database, tmp_path: Path, backend_id: str, overrides: dict[str, Any], kwargs: Any
) -> None:
    guard = BudgetGuard(db, config())
    backend = CAPS.build(backend_id, **overrides)
    s = spec(backend_id=backend_id, **kwargs)
    request = backend.build(s, resolve(s))
    estimate = await guard.estimate(request, scope="lab", confirm_above_usd=1)
    assert estimate.usd > 0 and estimate.usd == Decimal(str(request.estimated_cost_usd))

    if backend_id == "fake.video":
        submitted = await guard.submit(
            backend,
            request,
            units=6,
            unit="seconds",
            scope="lab",
            generation_id=await make_generation(db),
        )
        assert (await backend.poll(submitted.handle)).done
        row = await guard.settle(submitted.reservation.id, backend.cost_of(submitted.handle))
    else:
        async with guard.spend(
            provider=backend_id,
            usd=request.estimated_cost_usd,
            units=s.n_outputs,
            unit="outputs",
            scope="lab",
        ) as spend:
            await backend.run(request, tmp_path)
            spend.record(backend.cost_of(request))
        row = (await ledger(db))[-1]
    assert row.kind == "settlement" and row.usd == estimate.usd
    assert await guard.lab_spend() == estimate.usd


async def test_estimate_names_the_caps_of_its_scope_and_asks_for_confirmation(
    db: Database,
) -> None:
    episode_id = await make_episode(db, budget="2")
    guard = BudgetGuard(db, config(lab_daily_cap_usd=3))
    await guard.reserve(provider="x", usd="1", units=1, unit="images", scope="lab")
    request = ProviderRequest.of("fake.video", {"prompt": "Mira waves"}, 2.5)

    lab = await guard.estimate(request, scope="lab", confirm_above_usd="1")
    assert [(c.scope, c.cap_usd, c.reserved_usd) for c in lab.caps] == [
        ("lab", Decimal(3), Decimal(1)),
        ("daily", Decimal(1000), Decimal(1)),
    ]
    assert lab.blocking is not None and lab.blocking.scope == "lab"  # 1 + 2.5 > 3
    assert lab.caps[0].remaining_usd == Decimal(2)

    episode = await guard.estimate(request, episode_id=episode_id, confirm_above_usd="1")
    assert episode.scope == "episode"
    assert [c.scope for c in episode.caps] == ["episode", "daily"]
    assert episode.blocking is not None and episode.blocking.scope == "episode"  # 2.5 > 2
    system = await guard.estimate(request, confirm_above_usd="1")
    assert [c.scope for c in system.caps] == ["daily"] and system.blocking is None

    # Above the threshold, a launch must confirm at least the estimate.
    assert lab.requires_confirmation
    with pytest.raises(ConfirmationRequired) as missing:
        lab.check_confirmation(None)
    assert missing.value.to_problem()["status"] == 409
    assert missing.value.to_problem()["code"] == "confirmation_required"
    with pytest.raises(ConfirmationRequired):
        lab.check_confirmation("2.49")
    lab.check_confirmation("2.5")
    cheap = await guard.estimate(
        ProviderRequest.of("fake.image", {}, 0.12), scope="lab", confirm_above_usd="1"
    )
    assert not cheap.requires_confirmation
    cheap.check_confirmation(None)


# ---------------------------------------------------------------- GET /budget
@pytest.fixture
async def api(db: Database, migrated_url: str) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(settings=make_settings(migrated_url), db=db)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test/api/v1",
        headers={"Authorization": f"Bearer {make_token()}"},
    ) as client:
        yield client


async def test_get_budget(api: httpx.AsyncClient, db: Database) -> None:
    r = await api.get("/budget")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["episode"] is None and body["confirm_above_usd"] == 1.0
    assert body["lab"] == {
        "scope": "lab",
        "cap_usd": 30.0,
        "spent_usd": 0.0,
        "reserved_usd": 0.0,
        "remaining_usd": 30.0,
    }
    assert body["daily"]["cap_usd"] == 150.0

    episode_id = await make_episode(db, budget="50")
    guard = BudgetGuard(db, config())
    lab = await guard.reserve(provider="fake.image", usd="2", units=4, unit="images", scope="lab")
    await guard.settle(lab.id, "1.5")
    await guard.reserve(provider="fake.image", usd="0.5", units=1, unit="images", scope="lab")
    await guard.reserve(
        provider="fake.video", usd="3", units=6, unit="seconds", episode_id=episode_id
    )
    body = (await api.get("/budget", params={"episode_id": str(episode_id)})).json()
    assert (body["lab"]["spent_usd"], body["lab"]["reserved_usd"]) == (1.5, 0.5)
    assert body["lab"]["remaining_usd"] == 28.0
    assert (body["daily"]["spent_usd"], body["daily"]["reserved_usd"]) == (1.5, 3.5)
    assert body["episode"] == {
        "scope": "episode",
        "cap_usd": 50.0,
        "spent_usd": 0.0,
        "reserved_usd": 3.0,
        "remaining_usd": 47.0,
    }

    async with db.session() as s:
        episode = await s.get(models.Episode, episode_id)
        assert episode is not None
        series = await s.get(models.Series, episode.series_id)
        assert series is not None
        universe_id = series.universe_id
    both = {"universe_id": str(universe_id), "episode_id": str(episode_id)}
    assert (await api.get("/budget", params=both)).status_code == 200
    other = {"universe_id": str(uuid.uuid4()), "episode_id": str(episode_id)}
    assert (await api.get("/budget", params=other)).status_code == 404
    other_episode = await make_episode(db, number=2)  # in another universe
    mismatch = {"universe_id": str(universe_id), "episode_id": str(other_episode)}
    assert (await api.get("/budget", params=mismatch)).status_code == 404
    unknown = await api.get("/budget", params={"episode_id": str(uuid.uuid4())})
    assert unknown.status_code == 404
    assert unknown.headers["content-type"].startswith("application/problem+json")
    assert (await api.get("/budget", headers={"Authorization": ""})).status_code == 401


async def test_the_dev_ledger_total_matches_the_budget(
    api: httpx.AsyncClient, db: Database
) -> None:
    """GET /dev/cost-ledger reads the settlements themselves; the budget shows the same sums."""
    guard = BudgetGuard(db, config())
    lab = await guard.reserve(provider="fake.image", usd="0.8", units=2, unit="images", scope="lab")
    await guard.settle(lab.id, "0.75")
    system = await guard.reserve(
        provider="claude", usd="0.2", units=1, unit="calls", scope="system"
    )
    await guard.settle(system.id, "0.125")
    await guard.reserve(provider="fake.image", usd="0.4", units=1, unit="images", scope="lab")

    budget = (await api.get("/budget")).json()
    r = await api.get("/dev/cost-ledger", params={"since": budget["day_start"]})
    assert r.status_code == 200, r.text
    total = r.json()
    assert (float(total["lab_settled_usd"]), float(total["settled_usd"])) == (0.75, 0.875)
    assert total["settlements"] == 2
    assert float(total["lab_settled_usd"]) == budget["lab"]["spent_usd"]
    assert float(total["settled_usd"]) == budget["daily"]["spent_usd"]
