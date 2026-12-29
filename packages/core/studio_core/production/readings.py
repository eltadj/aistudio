"""What the studio read in a take, moment after moment (docs/plan.md 17.5, S15; ticket M7-03).

The checks are rows written once by `takes.py`; a reading puts them on the time of the clip:
when each shot is on screen, how much everybody looks like themself, and every thing looked at,
right, wrong or impossible to tell.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.db import models
from studio_core.ir.generation import GenerationUnitIR
from studio_core.perception.cuts import ShotWindow
from studio_core.production.repairs import windows_of

# Rows that say where or why, and not that something was right.
_NOT_LOOKED_AT = ("shot", "missing", "place", "action")


@dataclass(frozen=True)
class Likeness:
    entity_id: UUID
    mean: float
    curve: list[tuple[float, float]]  # (second, likeness to their official references)


@dataclass(frozen=True)
class TakeReading:
    windows: list[ShotWindow]
    likeness: list[Likeness]
    looked_at: list[models.QcCheck]


async def reading_of(
    session: AsyncSession, take: models.Take, unit: models.GenerationUnit
) -> TakeReading:
    c = models.QcCheck
    rows: Sequence[models.QcCheck] = list(
        await session.scalars(
            select(c)
            .where(c.take_id == take.id, c.check_type.not_in(_NOT_LOOKED_AT))
            .order_by(c.t_start_ms.nulls_first(), c.check_type, c.id)
        )
    )
    return TakeReading(
        windows=await windows_of(session, take, GenerationUnitIR.model_validate(unit.unit_ir)),
        likeness=[
            Likeness(r.entity_id, r.score or 0.0, [(at, value) for at, value in curve])
            for r in rows
            if r.check_type == "identity" and r.entity_id and (curve := r.details.get("curve"))
        ],
        looked_at=list(rows),
    )


__all__ = ["Likeness", "TakeReading", "reading_of"]
