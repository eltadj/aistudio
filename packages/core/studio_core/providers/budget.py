"""BudgetGuard: the only path to a paid provider call (docs/plan.md, sections 10 and 19).

    guard = BudgetGuard(db, load_budget_config(settings.config_dir))
    submitted = await guard.submit(backend, request, episode_id=..., take_id=..., units=6,
                                   unit="seconds")
    ...                                            # poll until the job is done
    await guard.settle(submitted.reservation.id, actual_usd)

    request = image_backend.build(spec, refs)
    async with guard.spend(provider=request.backend_id, usd=request.estimated_cost_usd,
                           units=3, unit="images", episode_id=...) as spend:
        paths = await image_backend.run(request, dest_dir)
        spend.record(usd=0.12)                     # settled on exit, released on error

    request = backend.build(spec, refs)            # pure: no network
    estimate = await guard.estimate(request, scope="lab", confirm_above_usd=ui.confirm_above_usd)
    estimate.check_confirmation(confirm_usd)       # ConfirmationRequired (409) if too low
    async with guard.spend(..., scope="lab", generation_id=...) as spend: ...

Every row has a scope (revision 2, M3-10): `episode` draws on the episode budget, `lab` (a
Creative Lab generation, no episode) on the Lab's daily cap, `system` (embeddings, upkeep)
on nothing but the global daily cap, which every scope draws on. A `lab` reservation never
touches an episode budget.

Each reservation is checked in its own transaction, with the episode row locked
(`SELECT … FOR UPDATE`) and a transaction-scoped advisory lock for the daily caps, so
concurrent reservations are serialised and can never overshoot. Totals are computed from
`cost_ledger`; `episodes.spent_usd` / `reserved_usd` are a cached copy rounded to cents.

Each amount says what it rests on (`basis`, ST-12, ADR 0006): our price rules (`estimate`),
the provider's own figure (`provider`) or a test back end (`fake`). A settlement is never
changed afterwards: `adjust` writes a signed correction that points at it (`repricing` when
our rules were wrong, `reconciliation` from the provider's billing), and the totals count it.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, time
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any, Literal

from sqlalchemy import Select, and_, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from studio_core.config import BudgetConfig
from studio_core.db import models
from studio_core.db.session import Database
from studio_core.errors import (
    BudgetExceeded,
    ConfirmationRequired,
    InvalidInput,
    InvalidStateTransition,
    NotFound,
)
from studio_core.logging import get_logger
from studio_core.providers.base import (
    AudioBackend,
    ImageBackend,
    JobHandle,
    ProviderRequest,
    VideoBackend,
)

log = get_logger("budget")

# Arbitrary constant naming the advisory lock that serialises daily-cap checks.
_DAILY_LOCK_KEY = 0x5354_5544_494F_0001
_CENTS = Decimal("0.01")
_ZERO = Decimal(0)
TOKENS = "tokens"

Number = Decimal | int | float | str
LedgerScope = Literal["episode", "lab", "system", "distribution"]
Basis = Literal["estimate", "provider", "fake"]
Correction = Literal["repricing", "reconciliation"]
# What a refusal names: a ledger scope's own cap, the global daily cap or the token cap.
Scope = Literal["episode", "lab", "daily", "tokens", "envelope"]


def _dec(value: Number) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))


def _cents(value: Decimal) -> Decimal:
    return value.quantize(_CENTS, rounding=ROUND_HALF_UP)


def default_basis(provider: str) -> Basis:
    return "fake" if provider.startswith("fake.") else "estimate"


def _spent() -> Any:
    """Rows that count as money spent: settlements and their adjustments."""
    return models.CostLedgerEntry.kind.in_(models.SPENT_KINDS)


def _paid_by(episode_id: uuid.UUID) -> tuple[Any, ...]:
    """The rows that count on this episode's budget."""
    e = models.CostLedgerEntry
    return e.episode_id == episode_id, e.scope == "episode"


def _ledger_scope(scope: LedgerScope | None, episode_id: uuid.UUID | None) -> LedgerScope:
    """An episode id means scope `episode`; without one, `lab` or `system` (the default).
    `distribution` names a published episode and never draws on its budget (ADR 0025)."""
    if scope == "distribution":
        return scope
    if episode_id is not None:
        if scope not in (None, "episode"):
            raise InvalidInput(f"a {scope} reservation has no episode", field="scope")
        return "episode"
    if scope == "episode":
        raise InvalidInput("an episode reservation needs episode_id", field="episode_id")
    return scope or "system"


@dataclass(frozen=True)
class Reservation:
    id: uuid.UUID
    episode_id: uuid.UUID | None
    take_id: uuid.UUID | None
    generation_id: uuid.UUID | None
    scope: LedgerScope
    provider: str
    usd: Decimal
    units: Decimal
    unit: str
    autopilot_run_id: uuid.UUID | None = None

    @classmethod
    def of(cls, row: models.CostLedgerEntry) -> Reservation:
        return cls(
            id=row.id,
            episode_id=row.episode_id,
            take_id=row.take_id,
            generation_id=row.generation_id,
            scope=row.scope,  # type: ignore[arg-type]  # checked by cost_ledger_scope_check
            provider=row.provider,
            usd=row.usd,
            units=row.units,
            unit=row.unit,
            autopilot_run_id=row.autopilot_run_id,
        )


@dataclass(frozen=True)
class Submitted:
    handle: JobHandle
    reservation: Reservation


@dataclass(frozen=True)
class EpisodeBudget:
    budget_usd: Decimal
    spent_usd: Decimal
    reserved_usd: Decimal

    @property
    def remaining_usd(self) -> Decimal:
        return self.budget_usd - self.spent_usd - self.reserved_usd


@dataclass(frozen=True)
class CapUsage:
    """One cap a reservation draws on: the episode budget, the Lab's or the global daily cap,
    an Autopilot run's envelope. For a daily cap, `spent_usd` is what was settled today."""

    scope: Literal["episode", "lab", "daily", "envelope"]
    cap_usd: Decimal
    spent_usd: Decimal
    reserved_usd: Decimal

    @property
    def remaining_usd(self) -> Decimal:
        return max(_ZERO, self.cap_usd - self.spent_usd - self.reserved_usd)


@dataclass(frozen=True)
class BudgetView:
    """What `GET /budget` shows: today's Lab and global caps, and an episode's budget."""

    day_start: datetime
    lab: CapUsage
    daily: CapUsage
    episode: CapUsage | None


@dataclass(frozen=True)
class Estimate:
    """The cost a reservation for this request would hold, and the caps it would draw on."""

    usd: Decimal
    scope: LedgerScope
    caps: tuple[CapUsage, ...]
    confirm_above_usd: Decimal

    @property
    def requires_confirmation(self) -> bool:
        return self.usd > self.confirm_above_usd

    @property
    def blocking(self) -> CapUsage | None:
        """The first cap this cost would overshoot (a reservation would then be refused)."""
        return next((c for c in self.caps if self.usd > c.remaining_usd), None)

    def check_confirmation(self, confirm_usd: Number | None) -> None:
        """Refuse a launch whose confirmed amount is below an estimate that needs one."""
        if not self.requires_confirmation:
            return
        confirmed = None if confirm_usd is None else _dec(confirm_usd)
        if confirmed is None or confirmed < self.usd:
            raise ConfirmationRequired(
                f"estimated {self.usd} $ is above {self.confirm_above_usd} $: confirm at least "
                f"the estimate (confirmed {confirmed if confirmed is not None else 'nothing'})",
                estimated_usd=str(self.usd),
                confirm_usd=None if confirmed is None else str(confirmed),
                confirm_above_usd=str(self.confirm_above_usd),
            )


class Spend:
    """Handle given by `BudgetGuard.spend`: record the actual cost before leaving the block."""

    def __init__(self, reservation: Reservation) -> None:
        self.reservation = reservation
        self.usd: Decimal | None = None
        self.units: Decimal | None = None
        self.provider_request_id: str | None = None

    def record(self, usd: Number, units: Number | None = None) -> None:
        self.usd = _dec(usd)
        self.units = None if units is None else _dec(units)


def _outstanding() -> Select[models.CostLedgerEntry]:
    """Reservations with no settlement or release yet."""
    entry = models.CostLedgerEntry
    closing = aliased(entry)
    return select(entry).where(
        entry.kind == "reservation",
        ~exists().where(closing.reservation_id == entry.id),
    )


class BudgetGuard:
    def __init__(
        self,
        db: Database,
        config: BudgetConfig,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.db = db
        self.config = config
        self.clock = clock

    # ------------------------------------------------------------ queries
    def _day_start(self) -> datetime:
        local = self.clock().astimezone(self.config.zone)
        return datetime.combine(local.date(), time.min, tzinfo=self.config.zone)

    @staticmethod
    async def _sum(session: AsyncSession, stmt: Select[Any]) -> Decimal:
        return _dec(await session.scalar(stmt) or 0)

    async def _episode_spent(self, s: AsyncSession, episode_id: uuid.UUID) -> Decimal:
        e = models.CostLedgerEntry
        return await self._sum(s, select(func.sum(e.usd)).where(*_paid_by(episode_id), _spent()))

    async def _episode_reserved(self, s: AsyncSession, episode_id: uuid.UUID) -> Decimal:
        out = _outstanding().where(*_paid_by(episode_id)).subquery()
        return await self._sum(s, select(func.sum(out.c.usd)))

    async def _episode_tokens(self, s: AsyncSession, episode_id: uuid.UUID) -> Decimal:
        e = models.CostLedgerEntry
        settled = await self._sum(
            s,
            select(func.sum(e.units)).where(
                *_paid_by(episode_id), e.kind == "settlement", e.unit == TOKENS
            ),
        )
        out = _outstanding().where(*_paid_by(episode_id), e.unit == TOKENS).subquery()
        return settled + await self._sum(s, select(func.sum(out.c.units)))

    async def _today(
        self, s: AsyncSession, scope: LedgerScope | None = None
    ) -> tuple[Decimal, Decimal]:
        """(settled today in the configured zone, every outstanding reservation), for one
        scope or for all of them."""
        e = models.CostLedgerEntry
        start = self._day_start()
        # An adjustment counts on the day of the settlement it corrects, so a correction of
        # last month never frees or uses today's cap.
        settled = aliased(models.CostLedgerEntry)
        settled_today = select(settled.id).where(
            settled.kind == "settlement", settled.created_at >= start
        )
        settled_stmt = select(func.sum(e.usd)).where(
            or_(
                and_(e.kind == "settlement", e.created_at >= start),
                and_(e.kind == "adjustment", e.corrects_id.in_(settled_today)),
            )
        )
        outstanding = _outstanding()
        if scope is not None:
            settled_stmt = settled_stmt.where(e.scope == scope)
            outstanding = outstanding.where(e.scope == scope)
        out = outstanding.subquery()
        return await self._sum(s, settled_stmt), await self._sum(s, select(func.sum(out.c.usd)))

    async def _daily(self, s: AsyncSession) -> Decimal:
        return sum(await self._today(s), _ZERO)

    async def _lab(self, s: AsyncSession) -> Decimal:
        return sum(await self._today(s, "lab"), _ZERO)

    async def _envelope(self, s: AsyncSession, run_id: uuid.UUID) -> CapUsage:
        """What an Autopilot run may spend, spent and holds (L2-09)."""
        run = await s.get(models.AutopilotRun, run_id)
        if run is None:
            raise NotFound(f"autopilot run {run_id} not found")
        e = models.CostLedgerEntry
        spent = await self._sum(
            s, select(func.sum(e.usd)).where(e.autopilot_run_id == run_id, _spent())
        )
        out = _outstanding().where(e.autopilot_run_id == run_id).subquery()
        reserved = await self._sum(s, select(func.sum(out.c.usd)))
        return CapUsage("envelope", _dec(run.envelope["budget_usd"]), spent, reserved)

    async def envelope(self, run_id: uuid.UUID) -> CapUsage:
        async with self.db.session() as s:
            return await self._envelope(s, run_id)

    async def _lock_episode(self, s: AsyncSession, episode_id: uuid.UUID) -> models.Episode:
        episode = await s.scalar(
            select(models.Episode).where(models.Episode.id == episode_id).with_for_update()
        )
        if episode is None:
            raise NotFound(f"episode {episode_id} not found")
        return episode

    async def _refresh_cache(self, s: AsyncSession, episode: models.Episode) -> None:
        await s.flush()
        episode.spent_usd = _cents(await self._episode_spent(s, episode.id))
        episode.reserved_usd = _cents(await self._episode_reserved(s, episode.id))

    async def episode_budget(self, episode_id: uuid.UUID) -> EpisodeBudget:
        async with self.db.session() as s:
            episode = await s.get(models.Episode, episode_id)
            if episode is None:
                raise NotFound(f"episode {episode_id} not found")
            return EpisodeBudget(
                budget_usd=episode.budget_usd,
                spent_usd=await self._episode_spent(s, episode_id),
                reserved_usd=await self._episode_reserved(s, episode_id),
            )

    async def daily_spend(self) -> Decimal:
        async with self.db.session() as s:
            return await self._daily(s)

    async def lab_spend(self) -> Decimal:
        """Lab generations settled today plus outstanding Lab reservations."""
        async with self.db.session() as s:
            return await self._lab(s)

    async def _caps(
        self, s: AsyncSession, scope: LedgerScope, episode_id: uuid.UUID | None
    ) -> tuple[CapUsage, ...]:
        caps = []
        if episode_id is not None and scope != "distribution":
            episode = await s.get(models.Episode, episode_id)
            if episode is None:
                raise NotFound(f"episode {episode_id} not found")
            caps.append(
                CapUsage(
                    "episode",
                    episode.budget_usd,
                    await self._episode_spent(s, episode_id),
                    await self._episode_reserved(s, episode_id),
                )
            )
        if scope == "lab":
            lab_cap = self.config.lab_daily_cap_usd
            caps.append(CapUsage("lab", lab_cap, *await self._today(s, "lab")))
        caps.append(CapUsage("daily", self.config.daily_cap_usd, *await self._today(s)))
        return tuple(caps)

    async def view(self, *, episode_id: uuid.UUID | None = None) -> BudgetView:
        """Today's Lab and global caps, and the episode's budget when one is named."""
        async with self.db.session() as s:
            caps = await self._caps(s, "lab", episode_id)
        return BudgetView(
            day_start=self._day_start(),
            episode=caps[0] if episode_id is not None else None,
            lab=caps[-2],
            daily=caps[-1],
        )

    async def estimate(
        self,
        request: ProviderRequest,
        *,
        confirm_above_usd: Number,
        episode_id: uuid.UUID | None = None,
        scope: LedgerScope | None = None,
    ) -> Estimate:
        """What reserving `request` would hold: its `estimated_cost_usd`, the very amount
        `submit` and `spend` reserve, so an estimate and its reservation always agree.

        `request` comes from `backend.build(spec, refs)`, which is pure (no network)."""
        return await self.estimate_usd(
            request.estimated_cost_usd,
            confirm_above_usd=confirm_above_usd,
            episode_id=episode_id,
            scope=scope,
        )

    async def estimate_usd(
        self,
        usd: Number,
        *,
        confirm_above_usd: Number,
        episode_id: uuid.UUID | None = None,
        scope: LedgerScope | None = None,
    ) -> Estimate:
        """The same for an amount computed elsewhere (an LLM call's most expensive case)."""
        ledger_scope = _ledger_scope(scope, episode_id)
        async with self.db.session() as s:
            caps = await self._caps(s, ledger_scope, episode_id)
        return Estimate(
            usd=_dec(usd),
            scope=ledger_scope,
            caps=caps,
            confirm_above_usd=_dec(confirm_above_usd),
        )

    # ------------------------------------------------------------ reservations
    def _refuse(self, scope: Scope, detail: str, **extra: object) -> BudgetExceeded:
        log.warning("budget.refused", scope=scope, detail=detail, **extra)
        return BudgetExceeded(detail, scope=scope, **extra)

    async def reserve(
        self,
        *,
        provider: str,
        usd: Number,
        units: Number,
        unit: str,
        episode_id: uuid.UUID | None = None,
        take_id: uuid.UUID | None = None,
        generation_id: uuid.UUID | None = None,
        scope: LedgerScope | None = None,
        autopilot_run_id: uuid.UUID | None = None,
    ) -> Reservation:
        """Hold `usd` against the caps of its scope (the episode budget, or the Lab's daily
        cap), the envelope of its Autopilot run and the global daily cap, or raise
        BudgetExceeded."""
        amount, quantity = _dec(usd), _dec(units)
        if amount < 0 or quantity < 0:
            raise InvalidInput("a reservation cannot be negative")
        ledger_scope = _ledger_scope(scope, episode_id)
        async with self.db.session() as s:
            pays = episode_id is not None and ledger_scope == "episode"
            episode = await self._lock_episode(s, episode_id) if episode_id and pays else None
            await s.execute(select(func.pg_advisory_xact_lock(_DAILY_LOCK_KEY)))

            if episode is not None:
                if unit == TOKENS:
                    used = await self._episode_tokens(s, episode.id)
                    cap = self.config.llm_tokens_per_episode
                    if used + quantity > cap:
                        raise self._refuse(
                            "tokens",
                            f"episode {episode.id}: {used + quantity} tokens > {cap}",
                            episode_id=str(episode.id),
                        )
                spent = await self._episode_spent(s, episode.id)
                reserved = await self._episode_reserved(s, episode.id)
                if spent + reserved + amount > episode.budget_usd:
                    raise self._refuse(
                        "episode",
                        f"episode {episode.id}: spent {spent} + reserved {reserved} + "
                        f"{amount} > budget {episode.budget_usd}",
                        episode_id=str(episode.id),
                        budget_usd=str(episode.budget_usd),
                        spent_usd=str(spent),
                        reserved_usd=str(reserved),
                        requested_usd=str(amount),
                    )
            if ledger_scope == "lab":
                lab = await self._lab(s)
                if lab + amount > self.config.lab_daily_cap_usd:
                    raise self._refuse(
                        "lab",
                        f"Lab daily cap: {lab} + {amount} > {self.config.lab_daily_cap_usd}",
                        lab_usd=str(lab),
                        lab_daily_cap_usd=str(self.config.lab_daily_cap_usd),
                        requested_usd=str(amount),
                    )
            if autopilot_run_id is not None:
                envelope = await self._envelope(s, autopilot_run_id)
                if amount > envelope.cap_usd - envelope.spent_usd - envelope.reserved_usd:
                    raise self._refuse(
                        "envelope",
                        f"Autopilot envelope: spent {envelope.spent_usd} + reserved "
                        f"{envelope.reserved_usd} + {amount} > {envelope.cap_usd}",
                        autopilot_run_id=str(autopilot_run_id),
                        budget_usd=str(envelope.cap_usd),
                        requested_usd=str(amount),
                    )
            daily = await self._daily(s)
            if daily + amount > self.config.daily_cap_usd:
                raise self._refuse(
                    "daily",
                    f"daily cap: {daily} + {amount} > {self.config.daily_cap_usd}",
                    daily_usd=str(daily),
                    daily_cap_usd=str(self.config.daily_cap_usd),
                    requested_usd=str(amount),
                )

            row = models.CostLedgerEntry(
                episode_id=episode_id,
                take_id=take_id,
                generation_id=generation_id,
                scope=ledger_scope,
                autopilot_run_id=autopilot_run_id,
                provider=provider,
                kind="reservation",
                units=quantity,
                unit=unit,
                usd=amount,
                basis=default_basis(provider),
                created_at=self.clock(),
            )
            s.add(row)
            if episode is not None:
                await self._refresh_cache(s, episode)
            await s.flush()
            reservation = Reservation.of(row)
        log.info(
            "budget.reserved",
            reservation_id=str(reservation.id),
            provider=provider,
            usd=str(amount),
            scope=ledger_scope,
            episode_id=str(episode_id) if episode_id else None,
            generation_id=str(generation_id) if generation_id else None,
        )
        return reservation

    async def _close(
        self,
        reservation_id: uuid.UUID,
        kind: Literal["settlement", "release"],
        usd: Decimal | None,
        units: Decimal | None,
        *,
        basis: Basis | None = None,
        provider_request_id: str | None = None,
        note: str = "",
    ) -> models.CostLedgerEntry:
        entry = models.CostLedgerEntry
        async with self.db.session() as s:
            found = await s.scalar(
                select(entry).where(entry.id == reservation_id, entry.kind == "reservation")
            )
            if found is None:
                raise NotFound(f"reservation {reservation_id} not found")
            # Lock order everywhere: episode, then reservation row, then advisory lock.
            episode = await self._lock_episode(s, found.episode_id) if found.episode_id else None
            reservation = await s.scalar(
                select(entry).where(entry.id == reservation_id).with_for_update()
            )
            assert reservation is not None
            closed = await s.scalar(select(entry).where(entry.reservation_id == reservation_id))
            if closed is not None:
                if closed.kind == kind == "settlement":
                    return closed  # a retried settle is a no-op
                raise InvalidStateTransition(
                    f"reservation {reservation_id} is already "
                    f"{'settled' if closed.kind == 'settlement' else 'released'}"
                )
            row = entry(
                episode_id=reservation.episode_id,
                take_id=reservation.take_id,
                generation_id=reservation.generation_id,
                scope=reservation.scope,
                autopilot_run_id=reservation.autopilot_run_id,
                provider=reservation.provider,
                kind=kind,
                units=reservation.units if units is None else units,
                unit=reservation.unit,
                usd=reservation.usd if usd is None else usd,
                reservation_id=reservation.id,
                basis=basis or default_basis(reservation.provider),
                provider_request_id=provider_request_id,
                note=note,
                created_at=self.clock(),
            )
            s.add(row)
            if episode is not None:
                await self._refresh_cache(s, episode)
            await s.flush()
        log.info(
            f"budget.{'settled' if kind == 'settlement' else 'released'}",
            reservation_id=str(reservation_id),
            usd=str(row.usd),
            reserved_usd=str(reservation.usd),
        )
        return row

    async def settle(
        self,
        reservation_id: uuid.UUID,
        usd: Number,
        *,
        units: Number | None = None,
        basis: Basis | None = None,
        provider_request_id: str | None = None,
        note: str = "",
    ) -> models.CostLedgerEntry:
        """Record the cost of a reserved call: the provider's figure (`basis="provider"`) or,
        without one, the estimate. Settling twice returns the first row."""
        amount = _dec(usd)
        if amount < 0:
            raise InvalidInput("an actual cost cannot be negative")
        return await self._close(
            reservation_id,
            "settlement",
            amount,
            None if units is None else _dec(units),
            basis=basis,
            provider_request_id=provider_request_id,
            note=note,
        )

    async def adjust(
        self,
        settlement_id: uuid.UUID,
        usd: Number,
        *,
        basis: Correction,
        note: str,
        provider_request_id: str | None = None,
    ) -> models.CostLedgerEntry:
        """Correct a settlement by a signed amount, without changing it. One correction of
        each basis per settlement: a second call returns the first row."""
        delta = _dec(usd)
        if not note.strip():
            raise InvalidInput("a correction says why", field="note")
        entry = models.CostLedgerEntry
        async with self.db.session() as s:
            found = await s.scalar(
                select(entry).where(entry.id == settlement_id, entry.kind == "settlement")
            )
            if found is None:
                raise NotFound(f"settlement {settlement_id} not found")
            episode = await self._lock_episode(s, found.episode_id) if found.episode_id else None
            existing = await s.scalar(
                select(entry).where(entry.corrects_id == settlement_id, entry.basis == basis)
            )
            if existing is not None:
                return existing
            row = entry(
                episode_id=found.episode_id,
                take_id=found.take_id,
                generation_id=found.generation_id,
                scope=found.scope,
                autopilot_run_id=found.autopilot_run_id,
                provider=found.provider,
                kind="adjustment",
                units=_ZERO,
                unit=found.unit,
                usd=delta,
                basis=basis,
                note=note.strip(),
                provider_request_id=provider_request_id or found.provider_request_id,
                corrects_id=found.id,
                created_at=self.clock(),
            )
            s.add(row)
            if found.generation_id is not None:
                generation = await s.get(models.Generation, found.generation_id)
                if generation is not None:
                    generation.cost_usd = generation.cost_usd + delta
            if episode is not None:
                await self._refresh_cache(s, episode)
            await s.flush()
        log.info(
            "budget.adjusted",
            settlement_id=str(settlement_id),
            usd=str(delta),
            basis=basis,
        )
        return row

    async def release(self, reservation_id: uuid.UUID) -> models.CostLedgerEntry:
        """Give back a reservation whose call never ran (or was refused before any charge)."""
        return await self._close(reservation_id, "release", None, None)

    async def outstanding(self, *, generation_id: uuid.UUID) -> Reservation | None:
        """The reservation of a generation that is neither settled nor released yet."""
        async with self.db.session() as s:
            row = await s.scalar(
                _outstanding()
                .where(models.CostLedgerEntry.generation_id == generation_id)
                .order_by(models.CostLedgerEntry.created_at.desc())
                .limit(1)
            )
            return None if row is None else Reservation.of(row)

    async def _check_reserved(self, reservation: Reservation, request: ProviderRequest) -> None:
        """A call made on an earlier reservation (LabGenerationWorkflow reserves, then calls in
        another step): it must still be open, for this provider, and cover the request."""
        async with self.db.session() as s:
            still_open = await s.scalar(
                _outstanding().where(models.CostLedgerEntry.id == reservation.id)
            )
        if still_open is None:
            raise InvalidStateTransition(
                f"reservation {reservation.id} is already settled or released"
            )
        if request.backend_id != reservation.provider:
            raise InvalidInput(
                f"request built for {request.backend_id}, reserved for {reservation.provider}"
            )
        if _dec(request.estimated_cost_usd) > reservation.usd:
            raise InvalidInput(
                f"request estimated at {request.estimated_cost_usd} $, {reservation.usd} $ reserved"
            )

    async def submit_reserved(
        self, reservation: Reservation, backend: VideoBackend, request: ProviderRequest
    ) -> JobHandle:
        """Submit on an open reservation. A failure keeps it: the caller retries, or closes it
        when it gives up (release, or settle what the provider billed)."""
        if request.backend_id != backend.backend_id:
            raise InvalidInput(
                f"request built for {request.backend_id}, submitted to {backend.backend_id}"
            )
        await self._check_reserved(reservation, request)
        return await backend.submit(request)

    async def run_reserved(
        self,
        reservation: Reservation,
        backend: ImageBackend | AudioBackend,
        request: ProviderRequest,
        dest_dir: Path,
    ) -> list[Path]:
        """A synchronous call (image, audio) on an open reservation; the caller settles."""
        if request.backend_id != backend.backend_id:
            raise InvalidInput(
                f"request built for {request.backend_id}, sent to {backend.backend_id}"
            )
        await self._check_reserved(reservation, request)
        return await backend.run(request, dest_dir)

    # ------------------------------------------------------------ guarded calls
    async def submit(
        self,
        backend: VideoBackend,
        request: ProviderRequest,
        *,
        units: Number,
        unit: str,
        episode_id: uuid.UUID | None = None,
        take_id: uuid.UUID | None = None,
        generation_id: uuid.UUID | None = None,
        scope: LedgerScope | None = None,
    ) -> Submitted:
        """Reserve the request's estimated cost, then submit it. A failed submit releases."""
        if request.backend_id != backend.backend_id:
            raise InvalidInput(
                f"request built for {request.backend_id}, submitted to {backend.backend_id}"
            )
        reservation = await self.reserve(
            provider=request.backend_id,
            usd=request.estimated_cost_usd,
            units=units,
            unit=unit,
            episode_id=episode_id,
            take_id=take_id,
            generation_id=generation_id,
            scope=scope,
        )
        try:
            handle = await backend.submit(request)
        except BaseException:
            await self.release(reservation.id)
            raise
        return Submitted(handle=handle, reservation=reservation)

    @asynccontextmanager
    async def spend(
        self,
        *,
        provider: str,
        usd: Number,
        units: Number,
        unit: str,
        episode_id: uuid.UUID | None = None,
        take_id: uuid.UUID | None = None,
        generation_id: uuid.UUID | None = None,
        scope: LedgerScope | None = None,
        autopilot_run_id: uuid.UUID | None = None,
    ) -> AsyncIterator[Spend]:
        """Reserve around a synchronous paid call: settled on exit (at the recorded cost, or
        the estimate), released if the block raises."""
        reservation = await self.reserve(
            provider=provider,
            usd=usd,
            units=units,
            unit=unit,
            episode_id=episode_id,
            take_id=take_id,
            generation_id=generation_id,
            scope=scope,
            autopilot_run_id=autopilot_run_id,
        )
        handle = Spend(reservation)
        try:
            yield handle
        except BaseException:
            await self.release(reservation.id)
            raise
        await self.settle(
            reservation.id,
            reservation.usd if handle.usd is None else handle.usd,
            units=handle.units,
            provider_request_id=handle.provider_request_id,
        )
