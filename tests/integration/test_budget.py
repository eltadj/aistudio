"""M3-02: BudgetGuard and cost_ledger under concurrency."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from studio_core.config import BudgetConfig, load_budget_config
from studio_core.db import models
from studio_core.db.session import Database
from studio_core.errors import (
    BudgetExceeded,
    InvalidInput,
    InvalidStateTransition,
    NotFound,
    ProviderUnavailable,
)
from studio_core.providers.base import JobHandle, ProviderRequest, is_retryable
from studio_core.providers.budget import BudgetGuard

pytestmark = pytest.mark.integration

CONFIG = Path(__file__).resolve().parents[2] / "config"


def config(**overrides: Any) -> BudgetConfig:
    values: dict[str, Any] = {
        "daily_cap_usd": 1000,
        "lab_daily_cap_usd": 1000,
        "llm_tokens_per_episode": 2_000_000,
    }
    return BudgetConfig.model_validate({**values, **overrides})


async def make_episode(db: Database, budget: str = "50", number: int = 1) -> uuid.UUID:
    async with db.session() as s:
        universe = models.Universe(slug=f"u-{uuid.uuid4().hex[:8]}", name="Moon Laundromat")
        s.add(universe)
        await s.flush()
        series = models.Series(universe_id=universe.id, slug="main", name="Main")
        s.add(series)
        await s.flush()
        episode = models.Episode(
            series_id=series.id, number=number, branch=f"ep-{number}", budget_usd=Decimal(budget)
        )
        s.add(episode)
        await s.flush()
        return episode.id


async def episode_row(db: Database, episode_id: uuid.UUID) -> models.Episode:
    async with db.session() as s:
        episode = await s.get(models.Episode, episode_id)
        assert episode is not None
        return episode


def test_committed_budget_config() -> None:
    cfg = load_budget_config(CONFIG)
    assert cfg.daily_cap_usd == Decimal(150) and cfg.llm_tokens_per_episode == 2_000_000
    assert cfg.lab_daily_cap_usd == Decimal(30)
    with pytest.raises(ValueError, match="unknown time zone"):
        config(day_timezone="Mars/Olympus")


async def test_twenty_concurrent_reservations_never_exceed_the_budget(db: Database) -> None:
    episode_id = await make_episode(db, budget="50")
    guard = BudgetGuard(db, config())

    async def reserve() -> object:
        return await guard.reserve(
            provider="meta.muse-video-2", usd="3", units=6, unit="seconds", episode_id=episode_id
        )

    results = await asyncio.gather(*(reserve() for _ in range(20)), return_exceptions=True)
    refused = [r for r in results if isinstance(r, BaseException)]
    assert len(results) - len(refused) == 16  # 16 x 3 = 48 <= 50 < 51
    assert all(isinstance(r, BudgetExceeded) for r in refused), refused
    assert all(not is_retryable(r) and not r.retryable for r in refused)  # type: ignore[union-attr]
    assert {r.extra["scope"] for r in refused} == {"episode"}  # type: ignore[union-attr]
    assert refused[0].to_problem()["code"] == "budget_exceeded"  # type: ignore[union-attr]

    totals = await guard.episode_budget(episode_id)
    assert totals.reserved_usd == Decimal(48) and totals.spent_usd == 0
    assert totals.remaining_usd == Decimal(2)
    assert (await episode_row(db, episode_id)).reserved_usd == Decimal("48.00")


async def test_concurrent_reservations_respect_the_daily_cap(db: Database) -> None:
    episodes = [await make_episode(db, budget="50", number=n) for n in (1, 2)]
    guard = BudgetGuard(db, config(daily_cap_usd=20))

    async def reserve(i: int) -> object:
        episode_id = episodes[i % 2] if i % 3 else None  # some calls have no episode
        return await guard.reserve(
            provider="meta.muse-image-2", usd="3", units=1, unit="images", episode_id=episode_id
        )

    results = await asyncio.gather(*(reserve(i) for i in range(20)), return_exceptions=True)
    refused = [r for r in results if isinstance(r, BaseException)]
    assert len(results) - len(refused) == 6  # 6 x 3 = 18 <= 20 < 21
    assert {r.extra["scope"] for r in refused} == {"daily"}  # type: ignore[union-attr]
    assert await guard.daily_spend() == Decimal(18)


async def test_settle_and_release(db: Database) -> None:
    episode_id = await make_episode(db, budget="10")
    guard = BudgetGuard(db, config())
    take = await guard.reserve(
        provider="meta.muse-video-2", usd="5", units=6, unit="seconds", episode_id=episode_id
    )
    first = await guard.settle(take.id, "4.2")
    assert first.kind == "settlement" and first.reservation_id == take.id
    assert first.units == Decimal(6) and first.unit == "seconds"
    assert (await guard.settle(take.id, "4.2")).id == first.id  # retried settle: no-op
    with pytest.raises(InvalidStateTransition, match="already settled"):
        await guard.release(take.id)

    row = await episode_row(db, episode_id)
    assert (row.spent_usd, row.reserved_usd) == (Decimal("4.20"), Decimal("0.00"))

    # Actual costs count, even above the estimate: 4.2 + 5.9 = 10.1 > 10.
    over = await guard.reserve(
        provider="meta.muse-video-2", usd="5", units=6, unit="seconds", episode_id=episode_id
    )
    await guard.settle(over.id, "5.9", units=6)
    with pytest.raises(BudgetExceeded):
        await guard.reserve(provider="x", usd="0.01", units=1, unit="images", episode_id=episode_id)

    async with db.session() as s:
        episode = await s.get(models.Episode, episode_id)
        assert episode is not None
        episode.budget_usd = Decimal(20)
    spare = await guard.reserve(
        provider="x", usd="2", units=1, unit="images", episode_id=episode_id
    )
    assert (await guard.episode_budget(episode_id)).reserved_usd == Decimal(2)
    released = await guard.release(spare.id)
    assert released.kind == "release" and released.usd == Decimal(2)
    assert (await guard.episode_budget(episode_id)).reserved_usd == 0
    with pytest.raises(InvalidStateTransition, match="already released"):
        await guard.settle(spare.id, 2)

    with pytest.raises(NotFound):
        await guard.settle(uuid.uuid4(), 1)
    with pytest.raises(NotFound):
        await guard.settle(first.id, 1)  # a settlement is not a reservation
    with pytest.raises(InvalidInput):
        await guard.settle(spare.id, -1)
    with pytest.raises(InvalidInput):
        await guard.reserve(provider="x", usd=-1, units=1, unit="images")
    with pytest.raises(NotFound):
        await guard.reserve(provider="x", usd=1, units=1, unit="images", episode_id=uuid.uuid4())


async def test_daily_cap_resets_at_midnight_in_the_configured_zone(db: Database) -> None:
    now = [datetime(2026, 12, 19, 22, 30, tzinfo=UTC)]  # 23:30 in Paris
    guard = BudgetGuard(
        db, config(daily_cap_usd=20, day_timezone="Europe/Paris"), clock=lambda: now[0]
    )
    first = await guard.reserve(provider="x", usd=15, units=1, unit="images")
    await guard.settle(first.id, 15)
    pending = await guard.reserve(provider="x", usd=4, units=1, unit="images")
    with pytest.raises(BudgetExceeded, match="daily cap"):
        await guard.reserve(provider="x", usd=2, units=1, unit="images")

    now[0] += timedelta(hours=1)  # 00:30 the next day in Paris, still the 19th in UTC
    assert await guard.daily_spend() == Decimal(4)  # yesterday's settlement no longer counts
    await guard.reserve(provider="x", usd=16, units=1, unit="images")  # 4 pending + 16 = 20
    with pytest.raises(BudgetExceeded):
        await guard.reserve(provider="x", usd="0.01", units=1, unit="images")
    await guard.release(pending.id)
    assert await guard.daily_spend() == Decimal(16)


async def test_llm_token_cap_per_episode(db: Database) -> None:
    episode_id = await make_episode(db)
    guard = BudgetGuard(db, config(llm_tokens_per_episode=1000))
    call = await guard.reserve(
        provider="anthropic", usd="0.01", units=600, unit="tokens", episode_id=episode_id
    )
    await guard.settle(call.id, "0.02", units=900)
    with pytest.raises(BudgetExceeded) as refused:
        await guard.reserve(
            provider="anthropic", usd="0.01", units=200, unit="tokens", episode_id=episode_id
        )
    assert refused.value.extra["scope"] == "tokens"
    await guard.reserve(
        provider="anthropic", usd="0.01", units=100, unit="tokens", episode_id=episode_id
    )


class StubBackend:
    backend_id = "fake.video"

    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.submitted: list[ProviderRequest] = []

    async def submit(self, req: ProviderRequest) -> JobHandle:
        if self.error:
            raise self.error
        self.submitted.append(req)
        return JobHandle(
            backend_id=self.backend_id, provider_job_id="job-1", submitted_at=datetime.now(UTC)
        )


async def test_submit_goes_through_a_reservation(db: Database) -> None:
    episode_id = await make_episode(db, budget="5")
    guard = BudgetGuard(db, config())
    request = ProviderRequest.of("fake.video", {"prompt": "Mira waves", "duration": 6}, 0.96)

    ok = StubBackend()
    submitted = await guard.submit(ok, request, units=6, unit="seconds", episode_id=episode_id)  # type: ignore[arg-type]
    assert submitted.handle.provider_job_id == "job-1" and ok.submitted == [request]
    assert submitted.reservation.usd == Decimal("0.96")

    failing = StubBackend(ProviderUnavailable("overloaded"))
    with pytest.raises(ProviderUnavailable):
        await guard.submit(failing, request, units=6, unit="seconds", episode_id=episode_id)  # type: ignore[arg-type]
    assert (await guard.episode_budget(episode_id)).reserved_usd == Decimal("0.96")

    expensive = ProviderRequest.of("fake.video", {"prompt": "long"}, 4.5)
    never = StubBackend()
    with pytest.raises(BudgetExceeded):
        await guard.submit(never, expensive, units=30, unit="seconds", episode_id=episode_id)  # type: ignore[arg-type]
    assert never.submitted == []  # refused before any network call

    with pytest.raises(InvalidInput, match="built for"):
        await guard.submit(ok, ProviderRequest.of("meta.muse-video-2", {}, 1), units=1, unit="s")  # type: ignore[arg-type]

    async with db.session() as s:
        kinds = (await s.scalars(select(models.CostLedgerEntry.kind))).all()
    assert sorted(kinds) == ["release", "reservation", "reservation"]


async def test_spend_settles_or_releases(db: Database) -> None:
    episode_id = await make_episode(db, budget="5")
    guard = BudgetGuard(db, config())
    async with guard.spend(
        provider="meta.muse-image-2", usd="0.12", units=3, unit="images", episode_id=episode_id
    ) as spend:
        spend.record("0.08", units=2)
    async with guard.spend(
        provider="meta.muse-image-2", usd="0.04", units=1, unit="images", episode_id=episode_id
    ):
        pass  # no record: settled at the estimate
    with pytest.raises(RuntimeError):
        async with guard.spend(
            provider="meta.muse-image-2", usd="1", units=1, unit="images", episode_id=episode_id
        ):
            raise RuntimeError("generation crashed")
    totals = await guard.episode_budget(episode_id)
    assert (totals.spent_usd, totals.reserved_usd) == (Decimal("0.12"), 0)


async def test_ledger_constraints(db: Database) -> None:
    async with db.session() as s:
        s.add(
            models.CostLedgerEntry(provider="x", kind="settlement", units=1, unit="images", usd=1)
        )
        with pytest.raises(IntegrityError, match="cost_ledger_reservation_link_check"):
            await s.flush()
        await s.rollback()
    async with db.session() as s:
        s.add(
            models.CostLedgerEntry(provider="x", kind="reservation", units=1, unit="images", usd=-1)
        )
        with pytest.raises(IntegrityError, match="cost_ledger_usd_check"):
            await s.flush()
        await s.rollback()


async def test_guarded_fake_video_job_settles_at_the_billed_cost(db: Database) -> None:
    from studio_core.providers.fake import FakeVideoBackend
    from studio_core.providers.registry import load_capabilities
    from tests.factories import resolve, spec

    episode_id = await make_episode(db, budget="5")
    guard = BudgetGuard(db, config())
    backend = load_capabilities(CONFIG).build("fake.video", cost_usd_per_s=0.16, cost_factor=1.25)
    assert isinstance(backend, FakeVideoBackend)

    generation = spec(params={"duration": 6, "ratio": "9:16"})
    request = backend.build(generation, resolve(generation))
    submitted = await guard.submit(backend, request, units=6, unit="seconds", episode_id=episode_id)
    status = await backend.poll(submitted.handle)
    assert status.done
    await guard.settle(submitted.reservation.id, backend.cost_of(submitted.handle))

    totals = await guard.episode_budget(episode_id)
    assert totals.spent_usd == Decimal("1.2") and totals.reserved_usd == 0  # 0.96 x 1.25
