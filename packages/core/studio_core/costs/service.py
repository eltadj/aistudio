"""Costs: the report, the price check, corrections of the past (ST-12, ADR 0006).

The ledger is never edited. A settlement written at a wrong rate is corrected by an
adjustment (`repricing`) that says which rate applies and where it was read; a settlement
that differs from what fal billed is corrected by a `reconciliation` adjustment, from fal's
billing events. Each correction is written once per settlement.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta, tzinfo
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import Date, Label, cast, func, select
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
    calls: int = 0  # settled ones: a refused call costs nothing and is not counted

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
    episode_id: UUID | None
    episode_number: int | None
    estimated_usd: Decimal
    settled_usd: Decimal | None = None
    settled_basis: str | None = None
    adjustments: list[tuple[str, Decimal, str]] = field(default_factory=list)
    provider_request_id: str | None = None

    @property
    def cost_usd(self) -> Decimal:
        return (self.settled_usd or _ZERO) + sum((a[1] for a in self.adjustments), _ZERO)


@dataclass(frozen=True)
class Named:
    """What a group of the report is about, and where to open it."""

    label: str
    universe: str | None = None  # slug
    slug: str | None = None  # of an entity
    number: int | None = None  # of an episode


@dataclass
class CostReport:
    """What `cost_ledger` says of a period: every grouping adds up to `totals` (M7-05)."""

    since: datetime
    totals: Totals
    by_day: dict[str, Totals]
    by_day_space: dict[str, dict[str, Decimal]]  # spent, per space of each day
    by_space: dict[str, Totals]  # models.COST_SCOPES
    by_model: dict[str, Totals]
    by_entity: dict[str, Totals]  # entity id, or "" for calls of no entity
    by_exploration: dict[str, Totals]
    by_episode: dict[str, Totals]
    generations: list[GenerationCost]
    names: dict[str, Named]  # entities, explorations and episodes by id
    # Of one universe: what the studio cannot tie to any (Claude, asked in the Lab). Not in
    # `totals`; None for the whole studio, where it is counted like the rest.
    unassigned: Totals | None = None


class CostReporter:
    def __init__(self, session: AsyncSession, zone: tzinfo = UTC) -> None:
        self.session = session
        self.zone = zone  # of the days, as the daily cap counts them

    async def report(
        self, *, since: datetime, universe_id: UUID | None = None, limit: int = 200
    ) -> CostReport:
        """Rows count on the day they were written, a correction like the rest: the total of a
        period is the sum of the ledger's settlements and adjustments of that period."""
        dims = ("day", "space", "model", "entity", "exploration", "episode")
        groups: dict[str, dict[str, Totals]] = {k: defaultdict(Totals) for k in dims}
        by_day_space: dict[str, dict[str, Decimal]] = defaultdict(dict)
        totals, unassigned = Totals(), Totals()
        for row in await self._ledger(since):
            if universe_id is not None and row.universe_id != universe_id:
                if row.universe_id is None:
                    _count(unassigned, row)
                continue
            day = row.day.isoformat()
            keys = {
                "day": day,
                "space": row.scope,
                "model": row.provider,
                "entity": str(row.entity_id or ""),
                "exploration": str(row.exploration_id or ""),
                "episode": str(row.episode_id or ""),
            }
            for target in (totals, *(groups[k][v] for k, v in keys.items())):
                _count(target, row)
            if row.kind in models.SPENT_KINDS:
                spaces = by_day_space[day]
                spaces[row.scope] = spaces.get(row.scope, _ZERO) + row.usd
        return CostReport(
            since=since,
            totals=totals,
            by_day=dict(groups["day"]),
            by_day_space=dict(by_day_space),
            by_space=dict(groups["space"]),
            by_model=dict(groups["model"]),
            by_entity=dict(groups["entity"]),
            by_exploration=dict(groups["exploration"]),
            by_episode=dict(groups["episode"]),
            generations=await self._generations(since, universe_id, limit),
            names=await self._names(groups),
            unassigned=unassigned if universe_id is not None else None,
        )

    async def _ledger(self, since: datetime) -> Sequence[Any]:
        """The ledger's rows of the period, summed by all that the report groups by."""
        e, closing = models.CostLedgerEntry, aliased(models.CostLedgerEntry)
        g, run, x = models.Generation, models.AutopilotRun, models.Exploration
        ep, series = models.Episode, models.Series
        is_open = ~select(1).where(closing.reservation_id == e.id).exists()
        keys = (
            cast(func.timezone(str(self.zone), e.created_at), Date).label("day"),
            e.scope,
            e.provider,
            e.episode_id,
            x.id.label("exploration_id"),
            x.entity_id,
            func.coalesce(g.universe_id, run.universe_id, series.universe_id).label("universe_id"),
            e.kind,
            e.basis,
            (is_open & (e.kind == "reservation")).label("open"),
        )
        rows = await self.session.execute(
            select(*keys, func.sum(e.usd).label("usd"), func.count().label("n"))
            .outerjoin(g, g.id == e.generation_id)
            .outerjoin(run, run.id == e.autopilot_run_id)
            .outerjoin(x, x.id == func.coalesce(g.exploration_id, run.exploration_id))
            .outerjoin(ep, ep.id == e.episode_id)
            .outerjoin(series, series.id == ep.series_id)
            .where(e.created_at >= since)
            .group_by(*(k.element if isinstance(k, Label) else k for k in keys))
        )
        return rows.all()

    async def _names(self, groups: dict[str, dict[str, Totals]]) -> dict[str, Named]:
        ids = {k: [UUID(i) for i in groups[k] if i] for k in ("entity", "exploration", "episode")}
        u, ent, x = models.Universe, models.Entity, models.Exploration
        ep, series = models.Episode, models.Series
        names: dict[str, Named] = {}
        for entity_id, name, slug, universe in await self.session.execute(
            select(ent.id, ent.name, ent.slug, u.slug)
            .join(u, u.id == ent.universe_id)
            .where(ent.id.in_(ids["entity"]))
        ):
            names[str(entity_id)] = Named(name, universe=universe, slug=slug)
        for exploration_id, title, universe in await self.session.execute(
            select(x.id, x.title, u.slug)
            .join(u, u.id == x.universe_id)
            .where(x.id.in_(ids["exploration"]))
        ):
            names[str(exploration_id)] = Named(title, universe=universe)
        for episode_id, title, number, universe in await self.session.execute(
            select(ep.id, ep.title, ep.number, u.slug)
            .join(series, series.id == ep.series_id)
            .join(u, u.id == series.universe_id)
            .where(ep.id.in_(ids["episode"]))
        ):
            names[str(episode_id)] = Named(title, universe=universe, number=number)
        return names

    async def _generations(
        self, since: datetime, universe_id: UUID | None, limit: int
    ) -> list[GenerationCost]:
        """The most recent ones, each with its estimate, settlement and corrections."""
        g, x, ent, ep = models.Generation, models.Exploration, models.Entity, models.Episode
        stmt = (
            select(g, x.title, x.entity_id, ent.name, ep.number)
            .outerjoin(x, x.id == g.exploration_id)
            .outerjoin(ent, ent.id == x.entity_id)
            .outerjoin(ep, ep.id == g.episode_id)
            .where(g.created_at >= since)
            .order_by(g.created_at.desc())
            .limit(limit)
        )
        if universe_id is not None:
            stmt = stmt.where(g.universe_id == universe_id)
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
                episode_id=gen.episode_id,
                episode_number=number,
                estimated_usd=gen.estimated_usd,
                provider_request_id=(gen.billing or {}).get("request_id") or gen.provider_job_id,
            )
            for gen, title, entity_id, name, number in await self.session.execute(stmt)
        }
        ledger = models.CostLedgerEntry
        for row in await self.session.scalars(
            select(ledger)
            .where(ledger.generation_id.in_(list(costs)), ledger.kind.in_(models.SPENT_KINDS))
            .order_by(ledger.created_at)
        ):
            item = costs[row.generation_id]  # type: ignore[index]  # filtered above
            if row.kind == "settlement":
                item.settled_usd = (item.settled_usd or _ZERO) + row.usd
                item.settled_basis = row.basis
                item.provider_request_id = row.provider_request_id or item.provider_request_id
            else:
                item.adjustments.append((row.basis, row.usd, row.note))
        return list(costs.values())


def _count(totals: Totals, row: Any) -> None:
    if row.kind == "reservation":
        totals.estimated_usd += row.usd
        if row.open:
            totals.reserved_usd += row.usd
    elif row.kind == "settlement":
        totals.calls += row.n
        totals.settled[row.basis] += row.usd
    elif row.kind == "adjustment":
        totals.adjusted[row.basis] += row.usd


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
            rate = self.prices.rate(row.provider, row.created_at.date())
            if rate.video is not None:  # its price followed the request, which the row does not say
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
