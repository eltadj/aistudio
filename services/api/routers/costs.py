"""Costs page (S17, docs/plan.md 17.5; ST-12, ADR 0006).

The report reads `cost_ledger`: what was estimated at launch, what is reserved now, what was
settled and on what basis (our rules, the provider's figure, a fake), and the corrections.
Corrections are written by a person, never by an agent: repricing past settlements by the
rules of config/pricing.yaml, and reconciling them with fal's billing.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from services.api.deps import (
    ActorDep,
    BudgetGuardDep,
    DatabaseDep,
    SessionDep,
    SettingsDep,
    require_user,
)
from services.api.routers.universes import get_universe
from services.api.schemas import (
    CostReportOut,
    PriceCheckOut,
    ReconcileIn,
    ReconciliationOut,
    RepricingOut,
)
from studio_core.costs import (
    CostCorrections,
    CostReporter,
    FalPlatform,
    check_prices,
    reconcile,
)
from studio_core.errors import Forbidden
from studio_core.providers.registry import CapabilityRegistry
from studio_core.settings import Settings

router = APIRouter(tags=["costs"], dependencies=[Depends(require_user)])
DEFAULT_DAYS = 30


def _prices(request: Request) -> CapabilityRegistry:
    registry: CapabilityRegistry = request.app.state.capabilities
    return registry


def _platform(request: Request, settings: Settings) -> FalPlatform:
    injected: FalPlatform | None = getattr(request.app.state, "fal_platform", None)
    return injected or FalPlatform(settings.fal_key)


def _human(actor: ActorDep) -> None:
    if not actor.is_human:
        raise Forbidden("only a person corrects the cost ledger")


@router.get("/costs", response_model=CostReportOut)
async def cost_report(
    request: Request,
    session: SessionDep,
    guard: BudgetGuardDep,
    universe_id: UUID | None = None,
    since: datetime | None = None,
) -> CostReportOut:
    """What the ledger holds since `since` (30 days by default), per day, space, model, entity,
    exploration and episode: each grouping adds up to the same total, the ledger's (M7-05). Then
    the most recent generations with their estimate, settlement and corrections."""
    if universe_id is not None:
        await get_universe(session, universe_id)
    start = since or datetime.now(UTC) - timedelta(days=DEFAULT_DAYS)
    zone = guard.config.zone
    report = await CostReporter(session, zone).report(since=start, universe_id=universe_id)
    return CostReportOut.of(report, str(zone), _prices(request).label)


@router.get("/costs/corrections", response_model=list[RepricingOut])
async def preview_corrections(
    request: Request, db: DatabaseDep, guard: BudgetGuardDep
) -> list[RepricingOut]:
    """Settlements made at a rate config/pricing.yaml now says was wrong, with the amount
    each correction would write. Nothing is written."""
    corrections = CostCorrections(db, guard, _prices(request).prices)
    return [RepricingOut.of(r) for r in await corrections.preview()]


@router.post("/costs/corrections", response_model=list[RepricingOut])
async def apply_corrections(
    request: Request, db: DatabaseDep, guard: BudgetGuardDep, actor: ActorDep
) -> list[RepricingOut]:
    """Write one dated, explained adjustment per settlement to correct (a person only).
    Settlements are left as they were; running it again writes nothing new."""
    _human(actor)
    corrections = CostCorrections(db, guard, _prices(request).prices)
    return [RepricingOut.of(r) for r in await corrections.apply()]


@router.post("/costs/price-check", response_model=list[PriceCheckOut])
async def price_check(request: Request, settings: SettingsDep) -> list[PriceCheckOut]:
    """Our rate of today next to the price fal publishes (fal's pricing API, free)."""
    platform = _platform(request, settings)
    return [PriceCheckOut.of(c) for c in await check_prices(_prices(request).prices, platform)]


@router.post("/costs/reconcile", response_model=ReconciliationOut)
async def reconcile_costs(
    body: ReconcileIn,
    request: Request,
    settings: SettingsDep,
    db: DatabaseDep,
    guard: BudgetGuardDep,
    actor: ActorDep,
) -> ReconciliationOut:
    """Compare fal settlements since `since` with fal's billing events and write a
    `reconciliation` adjustment where they differ (a person only; the fal key needs the
    billing:usage:read permission)."""
    _human(actor)
    since = body.since or datetime.now(UTC) - timedelta(days=DEFAULT_DAYS)
    result = await reconcile(db, guard, _platform(request, settings), since=since)
    return ReconciliationOut.of(result)
