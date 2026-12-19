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

Each reservation is checked in its own transaction, with the episode row locked
(`SELECT … FOR UPDATE`) and a transaction-scoped advisory lock for the daily cap, so
concurrent reservations are serialised and can never overshoot. Totals are computed from
`cost_ledger`; `episodes.spent_usd` / `reserved_usd` are a cached copy rounded to cents.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, time
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal

from sqlalchemy import Select, and_, exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from studio_core.config import BudgetConfig
from studio_core.db import models
from studio_core.db.session import Database
from studio_core.errors import BudgetExceeded, InvalidInput, InvalidStateTransition, NotFound
from studio_core.logging import get_logger
from studio_core.providers.base import JobHandle, ProviderRequest, VideoBackend

log = get_logger("budget")

# Arbitrary constant naming the advisory lock that serialises daily-cap checks.
_DAILY_LOCK_KEY = 0x5354_5544_494F_0001
_CENTS = Decimal("0.01")
_ZERO = Decimal(0)
TOKENS = "tokens"

Number = Decimal | int | float | str
Scope = Literal["episode", "daily", "tokens"]


def _dec(value: Number) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))


def _cents(value: Decimal) -> Decimal:
    return value.quantize(_CENTS, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class Reservation:
    id: uuid.UUID
    episode_id: uuid.UUID | None
    take_id: uuid.UUID | None
    provider: str
    usd: Decimal
    units: Decimal
    unit: str

    @classmethod
    def of(cls, row: models.CostLedgerEntry) -> Reservation:
        return cls(
            id=row.id,
            episode_id=row.episode_id,
            take_id=row.take_id,
            provider=row.provider,
            usd=row.usd,
            units=row.units,
            unit=row.unit,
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


class Spend:
    """Handle given by `BudgetGuard.spend`: record the actual cost before leaving the block."""

    def __init__(self, reservation: Reservation) -> None:
        self.reservation = reservation
        self.usd: Decimal | None = None
        self.units: Decimal | None = None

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
        return await self._sum(
            s, select(func.sum(e.usd)).where(e.episode_id == episode_id, e.kind == "settlement")
        )

    async def _episode_reserved(self, s: AsyncSession, episode_id: uuid.UUID) -> Decimal:
        out = _outstanding().where(models.CostLedgerEntry.episode_id == episode_id).subquery()
        return await self._sum(s, select(func.sum(out.c.usd)))

    async def _episode_tokens(self, s: AsyncSession, episode_id: uuid.UUID) -> Decimal:
        e = models.CostLedgerEntry
        settled = await self._sum(
            s,
            select(func.sum(e.units)).where(
                e.episode_id == episode_id, e.kind == "settlement", e.unit == TOKENS
            ),
        )
        out = _outstanding().where(e.episode_id == episode_id, e.unit == TOKENS).subquery()
        return settled + await self._sum(s, select(func.sum(out.c.units)))

    async def _daily(self, s: AsyncSession) -> Decimal:
        """Settled today (in the configured zone) plus every outstanding reservation."""
        e = models.CostLedgerEntry
        settled = await self._sum(
            s,
            select(func.sum(e.usd)).where(
                and_(e.kind == "settlement", e.created_at >= self._day_start())
            ),
        )
        out = _outstanding().subquery()
        return settled + await self._sum(s, select(func.sum(out.c.usd)))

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
    ) -> Reservation:
        """Hold `usd` against the episode budget and the daily cap, or raise BudgetExceeded."""
        amount, quantity = _dec(usd), _dec(units)
        if amount < 0 or quantity < 0:
            raise InvalidInput("a reservation cannot be negative")
        async with self.db.session() as s:
            episode = await self._lock_episode(s, episode_id) if episode_id else None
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
                provider=provider,
                kind="reservation",
                units=quantity,
                unit=unit,
                usd=amount,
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
            episode_id=str(episode_id) if episode_id else None,
        )
        return reservation

    async def _close(
        self,
        reservation_id: uuid.UUID,
        kind: Literal["settlement", "release"],
        usd: Decimal | None,
        units: Decimal | None,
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
                provider=reservation.provider,
                kind=kind,
                units=reservation.units if units is None else units,
                unit=reservation.unit,
                usd=reservation.usd if usd is None else usd,
                reservation_id=reservation.id,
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
        self, reservation_id: uuid.UUID, usd: Number, *, units: Number | None = None
    ) -> models.CostLedgerEntry:
        """Record the actual cost of a reserved call. Settling twice returns the first row."""
        amount = _dec(usd)
        if amount < 0:
            raise InvalidInput("an actual cost cannot be negative")
        return await self._close(
            reservation_id, "settlement", amount, None if units is None else _dec(units)
        )

    async def release(self, reservation_id: uuid.UUID) -> models.CostLedgerEntry:
        """Give back a reservation whose call never ran (or was refused before any charge)."""
        return await self._close(reservation_id, "release", None, None)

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
        )
