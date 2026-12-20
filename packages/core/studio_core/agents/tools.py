"""Read tools of the agents (docs/plan.md 14): ledger functions exposed as they are.

The showrunner and the production planner read the canon only through these. Drafts and
candidates are not in the canon (`models.NOT_IN_CANON`): an agent never sees them here, and
an entity is found only on a branch where its `EntityCreated` is visible.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.db import models
from studio_core.errors import NotFound
from studio_core.ir import StoryTime
from studio_core.ledger.projections import EntityState, Projector
from studio_core.ledger.store import MAIN, EventStore


async def get_entity_state(
    session: AsyncSession,
    universe_id: UUID,
    entity_slug: str,
    at: StoryTime | None = None,
    branch: str = MAIN,
) -> EntityState:
    """Projected state of a canon entity (core, surface, outfit, conditions, place, capsule
    version) at a story time, the branch head when `at` is None."""
    entity = await session.scalar(
        select(models.Entity).where(
            models.Entity.universe_id == universe_id,
            models.Entity.slug == entity_slug,
            models.Entity.lifecycle.not_in((*models.NOT_IN_CANON, "archived")),
        )
    )
    if entity is None or not await EventStore(session).entity_visible(
        universe_id, branch, entity.id
    ):
        raise NotFound(
            f"no entity '{entity_slug}' in the canon of branch '{branch}'", slug=entity_slug
        )
    return await Projector(session).entity_state(
        universe_id, entity.id, at=None if at is None else at.pos, branch=branch
    )
