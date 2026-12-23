"""Live updates as Server-Sent Events (docs/plan.md 16 and 17.13; U1-05, ST-02).

The console opens one EventSource, on every universe. A first `ready` message says the
subscription is active, a comment every few seconds keeps proxies from closing the
connection, and each NOTIFY of the universe (or a global one) becomes one message.

A stream ends by itself after `stream.max_s` (config/ui.yaml), before the console's proxy
function reaches its limit; the browser reconnects and reads `GET /jobs` again, so nothing
that happened in between is lost.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from datetime import timedelta
from uuid import UUID

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from services.api.deps import RealtimeDep, SessionDep, UiConfigDep, require_user
from services.api.routers.universes import get_universe
from studio_core.config import StreamConfig
from studio_core.lab.jobs import recent_jobs
from studio_core.realtime import JobUpdate, RealtimeHub, sse_message

router = APIRouter(tags=["stream"], dependencies=[Depends(require_user)])


async def sse_events(
    hub: RealtimeHub, universe_id: UUID | None, config: StreamConfig | None = None
) -> AsyncIterator[str]:
    config = config or StreamConfig()
    deadline = time.monotonic() + config.max_s
    async with hub.subscribe(universe_id) as queue:
        yield f"retry: {config.retry_ms}\nevent: ready\ndata: {{}}\n\n"
        seq = 0
        while (left := deadline - time.monotonic()) > 0:
            try:
                event = await asyncio.wait_for(queue.get(), min(config.heartbeat_s, left))
            except TimeoutError:
                if deadline - time.monotonic() > 0:
                    yield ": ping\n\n"
                continue
            seq += 1
            yield sse_message(event, seq)


@router.get(
    "/stream",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}, "description": "Event stream"}},
)
async def stream(
    session: SessionDep, hub: RealtimeDep, ui: UiConfigDep, universe_id: UUID | None = None
) -> StreamingResponse:
    """`generation.updated`, `output.added`, `entity.updated`, `job.progress` and
    `autopilot.stopped` notices of a universe (and global ones), as they are committed; without
    `universe_id`, those of every universe: « À valider » shows them all.
    The stream ends after `stream.max_s`; the browser reconnects by itself."""
    if universe_id is not None:
        await get_universe(session, universe_id)
    return StreamingResponse(
        sse_events(hub, universe_id, ui.stream),
        media_type="text/event-stream",
        headers={"cache-control": "no-cache, no-transform", "x-accel-buffering": "no"},
    )


@router.get("/jobs", response_model=list[JobUpdate])
async def list_jobs(
    session: SessionDep, ui: UiConfigDep, universe_id: UUID | None = None
) -> list[JobUpdate]:
    """The jobs drawer as it stands: every running generation of the universe, and those
    started within `jobs.recent_h`, newest first. Read on each (re)connection of the stream."""
    if universe_id is not None:
        await get_universe(session, universe_id)
    return await recent_jobs(
        session,
        universe_id,
        recent=timedelta(hours=ui.jobs.recent_h),
        limit=ui.jobs.limit,
    )
