"""Spending today and an episode's budget (docs/plan.md, sections 10 and 16; M3-10).

The interface shows these totals next to every paid action, with its estimate (hard rule 12).
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy import select

from services.api.deps import BudgetGuardDep, SessionDep, UiConfigDep, require_user
from services.api.routers.universes import get_universe
from services.api.schemas import BudgetOut
from studio_core.db import models
from studio_core.errors import NotFound

router = APIRouter(tags=["budget"], dependencies=[Depends(require_user)])


@router.get("/budget", response_model=BudgetOut)
async def get_budget(
    session: SessionDep,
    guard: BudgetGuardDep,
    ui: UiConfigDep,
    universe_id: UUID | None = None,
    episode_id: UUID | None = None,
) -> BudgetOut:
    """Spent and reserved today (Creative Lab, all scopes) and, with `episode_id`, that
    episode's budget. The Lab cap is shared by every universe; `universe_id` only checks
    that the episode belongs to it."""
    if universe_id is not None:
        await get_universe(session, universe_id)
    if episode_id is not None:
        owner = await session.scalar(
            select(models.Series.universe_id)
            .join(models.Episode, models.Episode.series_id == models.Series.id)
            .where(models.Episode.id == episode_id)
        )
        if owner is None or (universe_id is not None and owner != universe_id):
            raise NotFound(f"episode {episode_id} does not exist in this universe")
    view = await guard.view(episode_id=episode_id)
    return BudgetOut.of(view, ui.confirm_above_usd)
