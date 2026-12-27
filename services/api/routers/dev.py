"""Development helpers, absent in production (404 when STUDIO_ENV=prod).

`POST /dev/fake-jobs` plays the notices of a fake generation (queued, running, completed)
so the console's live updates can be exercised before the Creative Lab writes real
`generations` rows (L1-01). `POST /dev/events` publishes one notice as given.
`POST /dev/published-episodes` makes a published episode of small test films (D-07).
`GET /dev/cost-ledger` sums the ledger's settlements straight from `cost_ledger`, so the
vertical slice (L1-13) can check that the budget shown and the ledger agree.
"""

from __future__ import annotations

import asyncio
import tempfile
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select

from services.api.deps import get_database, get_settings, require_user
from services.api.studio import StudioDep
from studio_core.db import models
from studio_core.db.session import Database
from studio_core.distribution.demo import released
from studio_core.errors import NotFound
from studio_core.realtime import JobUpdate, StreamEvent, job_event, publish
from studio_core.settings import Settings


def not_in_production(settings: Annotated[Settings, Depends(get_settings)]) -> None:
    if settings.studio_env == "prod":
        raise NotFound("not found")


router = APIRouter(
    prefix="/dev",
    tags=["dev"],
    dependencies=[Depends(not_in_production), Depends(require_user)],
)


class FakeJobIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    universe_id: UUID
    label: str = "Génération factice"
    steps: int = Field(default=3, ge=1, le=20)
    interval_ms: int = Field(default=400, ge=10, le=5000)
    estimate_usd: Decimal = Decimal("0.04")


class FakeJobOut(BaseModel):
    id: UUID


async def play_fake_job(db: Database, body: FakeJobIn, job_id: UUID) -> None:
    """Queued, then `steps` progress notices, then completed (no provider, no cost)."""
    pause = body.interval_ms / 1000

    async def send(**fields: object) -> None:
        update = JobUpdate(id=job_id, label=body.label, estimate_usd=body.estimate_usd, **fields)
        async with db.session() as session:
            await publish(session, job_event(body.universe_id, update))

    await send(status="queued")
    for step in range(body.steps):
        await asyncio.sleep(pause)
        await send(status="running", progress=round(step / body.steps, 3))
    await asyncio.sleep(pause)
    await send(status="completed", progress=1.0, settled_usd=Decimal("0"))


@router.post("/fake-jobs", status_code=202, response_model=FakeJobOut)
async def fake_job(
    body: FakeJobIn, request: Request, db: Annotated[Database, Depends(get_database)]
) -> FakeJobOut:
    job_id = uuid4()
    task = asyncio.create_task(play_fake_job(db, body, job_id))
    # Keep a reference until it ends: the event loop holds tasks only weakly.
    tasks: set[asyncio.Task[None]] = request.app.state.background_tasks
    tasks.add(task)
    task.add_done_callback(tasks.discard)
    return FakeJobOut(id=job_id)


@router.post("/events", status_code=202)
async def publish_event(
    event: StreamEvent, db: Annotated[Database, Depends(get_database)]
) -> dict[str, str]:
    async with db.session() as session:
        await publish(session, event)
    return {"status": "published"}


class PublishedEpisodeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    universe_id: UUID | None = Field(default=None, description="None: a universe of its own")
    title: str = "Le phare s’éteint"


class PublishedEpisodeOut(BaseModel):
    episode_id: UUID


@router.post("/published-episodes", status_code=201, response_model=PublishedEpisodeOut)
async def published_episode(body: PublishedEpisodeIn, deps: StudioDep) -> PublishedEpisodeOut:
    """An episode whose files are made at once (small test films): what the distribution starts
    from (D-07)."""
    with tempfile.TemporaryDirectory(prefix="released-") as tmp:
        episode = await released(
            deps, Path(tmp), universe_id=body.universe_id, title=body.title, size="540x960"
        )
    return PublishedEpisodeOut(episode_id=episode)


class LedgerTotalOut(BaseModel):
    since: datetime
    settled_usd: Decimal = Field(description="Every settlement since `since`, all scopes")
    lab_settled_usd: Decimal = Field(description="Settlements of the `lab` scope since `since`")
    settlements: int


@router.get("/cost-ledger", response_model=LedgerTotalOut)
async def ledger_total(
    since: datetime, db: Annotated[Database, Depends(get_database)]
) -> LedgerTotalOut:
    """Settled spending since `since` (settlements and their adjustments, ST-12), read from
    `cost_ledger` itself (not BudgetGuard); `settlements` counts the settlements alone."""
    entry = models.CostLedgerEntry
    lab = func.coalesce(func.sum(entry.usd).filter(entry.scope == "lab"), 0)
    async with db.session() as session:
        row = (
            await session.execute(
                select(
                    func.coalesce(func.sum(entry.usd), 0),
                    lab,
                    func.count().filter(entry.kind == "settlement"),
                ).where(entry.kind.in_(models.SPENT_KINDS), entry.created_at >= since)
            )
        ).one()
    return LedgerTotalOut(
        since=since, settled_usd=row[0], lab_settled_usd=row[1], settlements=row[2]
    )
