"""ST-12: estimated, reserved and billed costs; traceable corrections of the ledger."""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select

from services.api.main import create_app
from studio_core.assets import ObjectStore
from studio_core.costs import FalPlatform
from studio_core.db import models
from studio_core.db.session import Database
from studio_core.providers.budget import BudgetGuard
from tests.conftest import make_settings, make_token

pytestmark = pytest.mark.integration

AUTH = {"Authorization": f"Bearer {make_token()}"}
AGENT = {"Authorization": f"Bearer {make_token(act={'sub': 'agent:producer'})}"}
Handler = Callable[[httpx.Request], httpx.Response]


class FalStub:
    """fal's platform API: prices and billing events, as tests set them."""

    def __init__(self) -> None:
        self.events: list[dict[str, object]] = []
        self.status = 200
        self.calls: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        if self.status != 200:
            return httpx.Response(self.status, json={"detail": "forbidden"})
        if request.url.path.endswith("/models/pricing"):
            prices = {
                "meta/muse-video-2": ("0.08", "second"),
                "meta/muse-image-2": ("0.01", "image"),
                "google/nano-banana-3": ("1", "unit"),
            }
            asked = request.url.params.get_list("endpoint_id")
            return httpx.Response(
                200,
                json={
                    "prices": [
                        {"endpoint_id": e, "unit_price": p, "unit": u, "currency": "USD"}
                        for e, (p, u) in prices.items()
                        if e in asked
                    ]
                },
            )
        return httpx.Response(200, json={"billing_events": self.events, "has_more": False})


@pytest.fixture
async def app(db: Database, migrated_url: str, object_store: ObjectStore) -> AsyncIterator[FastAPI]:
    stub = FalStub()
    platform = FalPlatform(
        "fal-test-key",
        base_url="https://api.fal.test/v1",
        client=httpx.AsyncClient(transport=httpx.MockTransport(stub)),
    )
    application = create_app(
        settings=make_settings(migrated_url), db=db, store=object_store, fal_platform=platform
    )
    application.state.fal_stub = stub
    yield application


@pytest.fixture
async def api(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test/api/v1", headers=AUTH
    ) as client:
        yield client


def guard(app: FastAPI, db: Database) -> BudgetGuard:
    return BudgetGuard(db, app.state.budget_config)


async def generation(db: Database, backend_id: str, *, job: str | None = None) -> uuid.UUID:
    async with db.session() as s:
        universe = models.Universe(slug=f"u-{uuid.uuid4().hex[:8]}", name="Moon Laundromat")
        s.add(universe)
        await s.flush()
        exploration = models.Exploration(universe_id=universe.id, kind="character", title="Mira")
        s.add(exploration)
        await s.flush()
        gen = models.Generation(
            universe_id=universe.id,
            exploration_id=exploration.id,
            media="video" if "video" in backend_id else "image",
            operator="generate",
            backend_id=backend_id,
            model=backend_id,
            spec={},
            status="completed",
            estimated_usd=Decimal("0.96"),
            provider_job_id=job,
            created_by="t@example.com",
        )
        s.add(gen)
        await s.flush()
        return gen.id


async def settled(
    g: BudgetGuard,
    gen_id: uuid.UUID,
    provider: str,
    usd: str,
    units: int,
    unit: str,
    **settle: object,
) -> models.CostLedgerEntry:
    reservation = await g.reserve(
        provider=provider, usd=usd, units=units, unit=unit, generation_id=gen_id, scope="lab"
    )
    return await g.settle(reservation.id, usd, **settle)  # type: ignore[arg-type]


async def ledger(db: Database, gen_id: uuid.UUID) -> list[models.CostLedgerEntry]:
    e = models.CostLedgerEntry
    async with db.session() as s:
        rows = await s.scalars(select(e).where(e.generation_id == gen_id).order_by(e.created_at))
        return list(rows)


async def test_past_settlements_at_the_old_rate_are_corrected_not_rewritten(
    app: FastAPI, api: httpx.AsyncClient, db: Database
) -> None:
    """The creator's case: Muse Video 2 on fal settled at 0.16 $/s, fal bills 0.08 $/s."""
    gen_id = await generation(db, "fal.muse-video-2")
    wrong = await settled(guard(app, db), gen_id, "fal.muse-video-2", "0.96", 6, "seconds")
    fine = await generation(db, "fal.muse-image-2")
    await settled(guard(app, db), fine, "fal.muse-image-2", "0.04", 4, "images")
    image_wrong = await generation(db, "fal.muse-image-2")
    await settled(guard(app, db), image_wrong, "fal.muse-image-2", "0.16", 4, "images")

    preview = (await api.get("/costs/corrections")).json()
    by_id = {p["settlement_id"]: p for p in preview}
    assert len(preview) == 2 and str(wrong.id) in by_id
    item = by_id[str(wrong.id)]
    assert (item["settled_usd"], item["correct_usd"], item["delta_usd"]) == (0.96, 0.48, -0.48)
    assert item["rate"]["source"].startswith("https://fal.ai/models/meta/muse-video-2")
    assert "0,96 $ réglés au lieu de 0,48 $" in item["note"]

    # Only a person writes corrections.
    refused = await api.post("/costs/corrections", headers=AGENT)
    assert refused.status_code == 403
    assert len((await api.get("/costs/corrections")).json()) == 2

    applied = await api.post("/costs/corrections")
    assert applied.status_code == 200 and len(applied.json()) == 2
    rows = await ledger(db, gen_id)
    assert [r.kind for r in rows] == ["reservation", "settlement", "adjustment"]
    settlement, adjustment = rows[1], rows[2]
    assert settlement.usd == Decimal("0.9600") and settlement.basis == "estimate"  # unchanged
    assert adjustment.usd == Decimal("-0.4800") and adjustment.basis == "repricing"
    assert adjustment.corrects_id == settlement.id and "ST-12" in adjustment.note
    async with db.session() as s:
        gen = await s.get(models.Generation, gen_id)
        assert gen is not None and gen.cost_usd == Decimal("-0.48")  # the cache follows

    # A video sent and one made, billed at the rate of a request with a video (ADR 0017).
    sent = await generation(db, "fal.seedance-2.5")
    await settled(guard(app, db), sent, "fal.seedance-2.5", "3.396", 12, "video_seconds")

    # Nothing left to correct; a second run writes nothing.
    assert (await api.get("/costs/corrections")).json() == []
    assert (await api.post("/costs/corrections")).json() == []
    assert len(await ledger(db, gen_id)) == 3

    # Spending counts the correction, on the day of the settlement.
    since = (datetime.now(UTC) - timedelta(minutes=5)).isoformat()
    total = (await api.get("/dev/cost-ledger", params={"since": since})).json()
    assert Decimal(str(total["settled_usd"])) == Decimal("0.56") + Decimal("3.396")
    lab = await guard(app, db).lab_spend()
    assert lab == Decimal("3.9560")


async def test_reconciliation_with_fal_billing_writes_the_gap(
    app: FastAPI, api: httpx.AsyncClient, db: Database
) -> None:
    gen_id = await generation(db, "fal.muse-video-2", job="req-video-1")
    await settled(guard(app, db), gen_id, "fal.muse-video-2", "0.48", 6, "seconds")
    image = await generation(db, "fal.muse-image-2")
    await settled(
        guard(app, db),
        image,
        "fal.muse-image-2",
        "0.04",
        4,
        "images",
        provider_request_id="req-img",
    )
    stub: FalStub = app.state.fal_stub
    now = datetime.now(UTC).isoformat()
    stub.events = [
        {"request_id": "req-video-1", "endpoint_id": "meta/muse-video-2/text-to-video",
         "timestamp": now, "cost_total": "0.500000000"},
        {"request_id": "req-img", "endpoint_id": "meta/muse-image-2", "timestamp": now,
         "cost_total": "0.040000000"},
        {"request_id": "elsewhere", "endpoint_id": "x", "timestamp": now, "cost_total": "1"},
    ]  # fmt: skip
    assert (await api.post("/costs/reconcile", json={}, headers=AGENT)).status_code == 403
    result = (await api.post("/costs/reconcile", json={})).json()
    assert result["events"] == 3 and result["matched"] == 2 and result["unmatched_events"] == 1
    assert result["adjusted"] == 1 and result["adjusted_usd"] == pytest.approx(0.02)
    rows = await ledger(db, gen_id)
    assert rows[-1].kind == "adjustment" and rows[-1].basis == "reconciliation"
    assert rows[-1].usd == Decimal("0.0200") and rows[-1].provider_request_id == "req-video-1"
    # Already reconciled: nothing new.
    again = (await api.post("/costs/reconcile", json={})).json()
    assert again["adjusted"] == 0 and len(await ledger(db, gen_id)) == 3

    report = (await api.get("/costs")).json()
    video = next(g for g in report["generations"] if g["generation_id"] == str(gen_id))
    assert video["settled_basis"] == "estimate" and video["cost_usd"] == pytest.approx(0.5)
    assert video["adjustments"][0]["basis"] == "reconciliation"
    assert video["provider_request_id"] == "req-video-1"


async def test_a_key_without_billing_permission_is_explained(
    app: FastAPI, api: httpx.AsyncClient, db: Database
) -> None:
    gen_id = await generation(db, "fal.muse-video-2", job="req-x")
    await settled(guard(app, db), gen_id, "fal.muse-video-2", "0.48", 6, "seconds")
    app.state.fal_stub.status = 403
    response = await api.post("/costs/reconcile", json={})
    assert response.status_code == 403
    assert "billing:usage:read" in response.json()["detail"]


async def test_price_check_compares_our_rates_with_fal(
    app: FastAPI, api: httpx.AsyncClient
) -> None:
    checks = {c["backend_id"]: c for c in (await api.post("/costs/price-check")).json()}
    assert checks["fal.muse-video-2"]["status"] == "match"
    assert checks["fal.muse-image-2"]["status"] == "match"
    assert checks["fal.nano-banana-3"]["status"] == "usage"  # billed per token
    request = app.state.fal_stub.calls[0]
    assert request.headers["authorization"] == "Key fal-test-key"


async def test_report_separates_estimated_reserved_and_settled(
    app: FastAPI, api: httpx.AsyncClient, db: Database
) -> None:
    g = guard(app, db)
    done = await generation(db, "fal.muse-image-2")
    await settled(g, done, "fal.muse-image-2", "0.0123", 1, "images", basis="provider")
    waiting = await generation(db, "fal.muse-video-2")
    await g.reserve(
        provider="fal.muse-video-2", usd="0.48", units=6, unit="seconds",
        generation_id=waiting, scope="lab",
    )  # fmt: skip
    report = (await api.get("/costs")).json()
    rows = {r["generation_id"]: r for r in report["generations"]}
    assert rows[str(done)]["settled_basis"] == "provider"
    assert rows[str(done)]["cost_usd"] == pytest.approx(0.0123)
    assert rows[str(waiting)]["settled_usd"] is None
    assert rows[str(done)]["entity_name"] is None and rows[str(done)]["exploration_title"] == "Mira"
    models_ = {m["key"]: m["totals"] for m in report["by_model"]}
    assert models_["fal.muse-video-2"]["reserved_usd"] == pytest.approx(0.48)
    assert models_["fal.muse-image-2"]["settled"]["provider"] == pytest.approx(0.0123)
    assert models_["fal.muse-image-2"]["provider_usd"] == pytest.approx(0.0123)
    assert json.dumps(report)  # serialisable as the console reads it


async def test_catalogue_and_estimate_say_where_the_price_comes_from(
    api: httpx.AsyncClient,
) -> None:
    models_ = {m["backend_id"]: m for m in (await api.get("/capabilities")).json()}
    fake = models_["fake.image"]
    assert fake["price"] is None
    # Real back ends are listed only with their key; the price is checked in test_pricing.


async def test_calls_that_make_no_generation_are_reported_apart(
    app: FastAPI, api: httpx.AsyncClient, db: Database
) -> None:
    """ST-24: what Claude cost was in the ledger and nowhere on the Costs page."""
    g = guard(app, db)
    before = {o["key"]: o for o in (await api.get("/costs")).json()["other_calls"]}
    provider = f"claude-test-{uuid.uuid4().hex[:6]}"
    assert provider not in before
    answered = await g.reserve(provider=provider, usd="0.16", units=1, unit="tokens", scope="lab")
    await g.settle(answered.id, "0.0123")
    refused = await g.reserve(provider=provider, usd="0.10", units=1, unit="tokens", scope="lab")
    await g.release(refused.id)
    await g.reserve(provider=provider, usd="0.05", units=1, unit="tokens", scope="lab")

    report = (await api.get("/costs")).json()
    (mine,) = [o for o in report["other_calls"] if o["key"] == provider]
    totals = mine["totals"]
    assert totals["generations"] == 1
    assert totals["spent_usd"] == pytest.approx(0.0123)
    assert totals["reserved_usd"] == pytest.approx(0.05)
    assert provider not in {m["key"] for m in report["by_model"]}  # not a generation
