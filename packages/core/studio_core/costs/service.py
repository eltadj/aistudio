"""Costs: the report, the price check, corrections of the past (ST-12, ADR 0006).

The ledger is never edited. A settlement written at a wrong rate is corrected by an
adjustment (`repricing`) that says which rate applies and where it was read; a settlement
that differs from what fal billed is corrected by a `reconciliation` adjustment, from fal's
billing events. Each correction is written once per settlement.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from studio_core.costs.fal_platform import FalPlatform
from studio_core.db import models
from studio_core.db.session import Database
from studio_core.providers.budget import BudgetGuard
from studio_core.providers.pricing import PriceBook, Rate, usd4

_ZERO = Decimal(0)
_TOLERANCE = Decimal("0.0001")
UNIT_OF_LEDGER = {
    "seconds": "second",
    "video_seconds": "second",  # sent and produced, at the rate `with_video_usd` (ADR 0017)
    "minutes": "minute",
    "images": "image",
    "characters": "1k_chars",
}
_UNIT_FR = {
    "seconds": "s",
    "video_seconds": "s envoyées et produites",
    "minutes": "min",
    "images": "image(s)",
    "characters": "caractères",
}


def money(value: Decimal) -> str:
    """French amounts for the notes: 0.9600 -> 0,96 ; 0.0123 -> 0,0123 ; 1 -> 1,00."""
    text = f"{value.normalize():f}"
    whole, _, cents = text.partition(".")
    return f"{whole},{cents.ljust(2, '0')}"


# ------------------------------------------------------------------ report
@dataclass
class Totals:
    """Estimated (at launch), reserved (open), settled per basis, corrections per basis."""

    estimated_usd: Decimal = _ZERO
    reserved_usd: Decimal = _ZERO
    settled: dict[str, Decimal] = field(default_factory=lambda: defaultdict(lambda: _ZERO))
    adjusted: dict[str, Decimal] = field(default_factory=lambda: defaultdict(lambda: _ZERO))
    generations: int = 0

    @property
    def spent_usd(self) -> Decimal:
        return sum(self.settled.values(), _ZERO) + sum(self.adjusted.values(), _ZERO)

    @property
    def provider_usd(self) -> Decimal:
        """What rests on the provider's own figures: reported, or reconciled with billing."""
        return self.settled.get("provider", _ZERO) + self.adjusted.get("reconciliation", _ZERO)


@dataclass
class GenerationCost:
    generation_id: UUID
    created_at: datetime
    backend_id: str
    media: str
    operator: str
    status: str
    exploration_id: UUID | None
    exploration_title: str | None
    entity_id: UUID | None
    entity_name: str | None
    estimated_usd: Decimal
    settled_usd: Decimal | None = None
    settled_basis: str | None = None
    adjustments: list[tuple[str, Decimal, str]] = field(default_factory=list)
    provider_request_id: str | None = None

    @property
    def cost_usd(self) -> Decimal:
        return (self.settled_usd or _ZERO) + sum((a[1] for a in self.adjustments), _ZERO)


@dataclass
class CostReport:
    since: datetime
    totals: Totals
    by_day: dict[str, Totals]
    by_model: dict[str, Totals]
    by_entity: dict[str, Totals]  # entity id, or "" for generations of no entity
    by_exploration: dict[str, Totals]
    by_episode: dict[str, Totals]
    generations: list[GenerationCost]
    entity_names: dict[str, str]
    exploration_titles: dict[str, str]
    # Paid calls that make no generation (Claude, visual fingerprints), per provider. The
    # ledger does not say which universe asked: they are those of the whole studio (ST-24).
    other_calls: dict[str, Totals] = field(default_factory=dict)


class CostReporter:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def report(
        self, *, since: datetime, universe_id: UUID | None = None, limit: int = 200
    ) -> CostReport:
        g, x, ent = models.Generation, models.Exploration, models.Entity
        stmt = (
            select(g, x.title, x.entity_id, ent.name)
            .outerjoin(x, x.id == g.exploration_id)
            .outerjoin(ent, ent.id == x.entity_id)
            .where(g.created_at >= since)
            .order_by(g.created_at.desc())
        )
        if universe_id is not None:
            stmt = stmt.where(g.universe_id == universe_id)
        rows = (await self.session.execute(stmt)).all()
        costs = {
            gen.id: GenerationCost(
                generation_id=gen.id,
                created_at=gen.created_at,
                backend_id=gen.backend_id,
                media=gen.media,
                operator=gen.operator,
                status=gen.status,
                exploration_id=gen.exploration_id,
                exploration_title=title,
                entity_id=entity_id,
                entity_name=name,
                estimated_usd=gen.estimated_usd,
                provider_request_id=(gen.billing or {}).get("request_id") or gen.provider_job_id,
            )
            for gen, title, entity_id, name in rows
        }
        ledger = models.CostLedgerEntry
        entries = (
            await self.session.scalars(
                select(ledger)
                .where(ledger.generation_id.in_(list(costs)))
                .order_by(ledger.created_at)
            )
        ).all()
        open_reservations: dict[UUID, Decimal] = {}
        closed: set[UUID] = set()
        for row in entries:
            item = costs[row.generation_id]  # type: ignore[index]  # filtered above
            if row.kind == "reservation":
                open_reservations[row.id] = row.usd
            elif row.kind in ("settlement", "release"):
                closed.add(row.reservation_id)  # type: ignore[arg-type]  # a closing row
                if row.kind == "settlement":
                    item.settled_usd = (item.settled_usd or _ZERO) + row.usd
                    item.settled_basis = row.basis
                    item.provider_request_id = row.provider_request_id or item.provider_request_id
            elif row.kind == "adjustment":
                item.adjustments.append((row.basis, row.usd, row.note))
        reserved_of: dict[UUID | None, Decimal] = defaultdict(lambda: _ZERO)
        for row in entries:
            if row.kind == "reservation" and row.id not in closed:
                reserved_of[row.generation_id] += row.usd

        totals = Totals()
        groups: dict[str, dict[str, Totals]] = {
            k: defaultdict(Totals) for k in ("day", "model", "entity", "exploration", "episode")
        }
        episodes = {gen.id: gen.episode_id for gen, *_ in rows}
        for item in costs.values():
            keys = {
                "day": item.created_at.date().isoformat(),
                "model": item.backend_id,
                "entity": str(item.entity_id or ""),
                "exploration": str(item.exploration_id or ""),
                "episode": str(episodes[item.generation_id] or ""),
            }
            for target in (totals, *(groups[k][v] for k, v in keys.items())):
                target.generations += 1
                target.estimated_usd += item.estimated_usd
                target.reserved_usd += reserved_of[item.generation_id]
                if item.settled_usd is not None and item.settled_basis is not None:
                    target.settled[item.settled_basis] += item.settled_usd
                for basis, usd, _ in item.adjustments:
                    target.adjusted[basis] += usd
        return CostReport(
            since=since,
            totals=totals,
            by_day=dict(groups["day"]),
            by_model=dict(groups["model"]),
            by_entity=dict(groups["entity"]),
            by_exploration=dict(groups["exploration"]),
            by_episode=dict(groups["episode"]),
            generations=list(costs.values())[:limit],
            entity_names={
                str(i.entity_id): i.entity_name or "" for i in costs.values() if i.entity_id
            },
            exploration_titles={
                str(i.exploration_id): i.exploration_title or ""
                for i in costs.values()
                if i.exploration_id
            },
            other_calls=await self._other_calls(since),
        )

    async def _other_calls(self, since: datetime) -> dict[str, Totals]:
        ledger = models.CostLedgerEntry
        rows = (
            await self.session.scalars(
                select(ledger).where(ledger.generation_id.is_(None), ledger.created_at >= since)
            )
        ).all()
        closed = {r.reservation_id for r in rows if r.reservation_id is not None}
        found: dict[str, Totals] = defaultdict(Totals)
        for row in rows:
            totals = found[row.provider]
            if row.kind == "reservation":
                totals.estimated_usd += row.usd
                if row.id not in closed:
                    totals.reserved_usd += row.usd
            elif row.kind == "settlement":
                totals.generations += 1
                totals.settled[row.basis] += row.usd
            elif row.kind == "adjustment":
                totals.adjusted[row.basis] += row.usd
        return dict(found)


# ------------------------------------------------------------------ repricing
@dataclass(frozen=True)
class Repricing:
    settlement_id: UUID
    generation_id: UUID | None
    provider: str
    settled_at: datetime
    units: Decimal
    unit: str
    settled_usd: Decimal
    correct_usd: Decimal
    rate: Rate

    @property
    def delta_usd(self) -> Decimal:
        return self.correct_usd - self.settled_usd

    def note(self) -> str:
        checked = f", vérifié le {self.rate.checked.isoformat()}" if self.rate.checked else ""
        quantity = (
            f"{self.units.normalize():f}".replace(".", ",")
            + f" {_UNIT_FR.get(self.unit, self.unit)}"
        )
        per = self.rate.with_video_usd if self.unit == "video_seconds" else self.rate.usd
        return (
            f"Tarif corrigé (ST-12) : {money(self.settled_usd)} $ réglés au lieu de "
            f"{money(self.correct_usd)} $ ({quantity} à {money(per or _ZERO)} $ ; "
            f"source : {self.rate.source}{checked})."
        )


class CostCorrections:
    """Past settlements made at a rate that our price rules now say was wrong."""

    def __init__(self, db: Database, guard: BudgetGuard, prices: PriceBook) -> None:
        self.db = db
        self.guard = guard
        self.prices = prices

    async def preview(self) -> list[Repricing]:
        e = models.CostLedgerEntry
        corrected = aliased(models.CostLedgerEntry)
        # A settlement already corrected, by our rules or by fal's billing, is left alone.
        already = select(corrected.corrects_id).where(corrected.kind == "adjustment")
        async with self.db.session() as s:
            rows = (
                await s.scalars(
                    select(e)
                    .where(e.kind == "settlement", e.basis == "estimate", e.id.not_in(already))
                    .order_by(e.created_at)
                )
            ).all()
        found = []
        for row in rows:
            if row.provider not in self.prices or row.unit not in UNIT_OF_LEDGER:
                continue
            pricing = self.prices.get(row.provider)
            if pricing.unit == "token" or UNIT_OF_LEDGER[row.unit] != pricing.unit:
                continue
            quote = self.prices.quote_units(
                row.provider,
                row.units,
                row.created_at.date(),
                with_video=row.unit == "video_seconds",
            )
            if abs(quote.usd - row.usd) < _TOLERANCE:
                continue
            found.append(
                Repricing(
                    settlement_id=row.id,
                    generation_id=row.generation_id,
                    provider=row.provider,
                    settled_at=row.created_at,
                    units=row.units,
                    unit=row.unit,
                    settled_usd=row.usd,
                    correct_usd=quote.usd,
                    rate=quote.rate,
                )
            )
        return found

    async def apply(self) -> list[Repricing]:
        done = await self.preview()
        for item in done:
            await self.guard.adjust(
                item.settlement_id, item.delta_usd, basis="repricing", note=item.note()
            )
        return done


# ------------------------------------------------------------------ fal
@dataclass(frozen=True)
class PriceCheck:
    backend_id: str
    endpoint_id: str
    our_unit: str
    our_usd: Decimal | None  # None: billed per token, nothing to compare
    fal_unit: str | None
    fal_usd: Decimal | None

    @property
    def status(self) -> str:
        if self.fal_usd is None:
            return "missing"
        if self.our_usd is None:
            return "usage"
        return "match" if abs(self.fal_usd - self.our_usd) < _TOLERANCE else "differs"


async def check_prices(prices: PriceBook, platform: FalPlatform) -> list[PriceCheck]:
    """Our rate of today next to the price fal publishes, for each fal endpoint we use."""
    ours = [(b, p) for b, p in prices.items() if p.endpoint]
    published = {
        p.endpoint_id: p for p in await platform.prices([p.endpoint or "" for _, p in ours])
    }
    checks = []
    for backend_id, pricing in ours:
        assert pricing.endpoint is not None
        fal = published.get(pricing.endpoint)
        rate = prices.rate(backend_id)
        checks.append(
            PriceCheck(
                backend_id=backend_id,
                endpoint_id=pricing.endpoint,
                our_unit=pricing.unit,
                our_usd=rate.usd,
                fal_unit=fal.unit if fal else None,
                fal_usd=fal.unit_price if fal else None,
            )
        )
    return checks


@dataclass
class Reconciliation:
    since: datetime
    events: int = 0
    matched: int = 0
    adjusted: list[tuple[UUID, Decimal]] = field(default_factory=list)
    unmatched_events: int = 0
    without_event: int = 0


async def reconcile(
    db: Database,
    guard: BudgetGuard,
    platform: FalPlatform,
    *,
    since: datetime,
    until: datetime | None = None,
) -> Reconciliation:
    """Compare fal-provider settlements with fal's billing events and correct the gaps."""
    until = until or datetime.now(UTC)
    e, g = models.CostLedgerEntry, models.Generation
    request_id = func.coalesce(e.provider_request_id, g.provider_job_id)
    async with db.session() as s:
        rows = (
            await s.execute(
                select(e, request_id)
                .outerjoin(g, g.id == e.generation_id)
                .where(
                    e.kind == "settlement",
                    e.provider.like("fal.%"),
                    e.created_at >= since,
                    e.created_at <= until,
                )
            )
        ).all()
        adjusted_sum = dict(
            (
                await s.execute(
                    select(e.corrects_id, func.sum(e.usd))
                    .where(e.kind == "adjustment")
                    .group_by(e.corrects_id)
                )
            ).all()
        )
    settlements = {rid: row for row, rid in rows if rid}
    result = Reconciliation(since=since)
    result.without_event = len(rows) - len(settlements)
    if not settlements:
        return result
    billed: dict[str, Decimal] = defaultdict(lambda: _ZERO)
    events = await platform.billing_events(since - timedelta(hours=1), until + timedelta(hours=1))
    result.events = len(events)
    for event in events:
        billed[event.request_id] += event.cost_usd
    result.unmatched_events = sum(1 for rid in billed if rid not in settlements)
    for rid, row in settlements.items():
        if rid not in billed:
            result.without_event += 1
            continue
        result.matched += 1
        current = row.usd + adjusted_sum.get(row.id, _ZERO)
        delta = usd4(billed[rid] - current)
        if abs(delta) < _TOLERANCE:
            continue
        await guard.adjust(
            row.id,
            delta,
            basis="reconciliation",
            note=f"Facturation fal : {money(usd4(billed[rid]))} $ pour la requête {rid}.",
            provider_request_id=rid,
        )
        result.adjusted.append((row.id, delta))
    return result
