"""Live updates as Server-Sent Events (docs/plan.md 16 and 17.13; U1-05).

The console opens one EventSource per universe. A first `ready` message says the
subscription is active, a comment every few seconds keeps proxies from closing the
connection, and each NOTIFY of the universe (or a global one) becomes one message.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from uuid import UUID

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from services.api.deps import RealtimeDep, SessionDep, require_user
from services.api.routers.universes import get_universe
from studio_core.realtime import RealtimeHub, sse_message

router = APIRouter(tags=["stream"], dependencies=[Depends(require_user)])

# Comment sent when nothing happened for this long, so idle proxies keep the stream open.
HEARTBEAT_S = 15.0
# Delay an EventSource waits before reconnecting.
RETRY_MS = 3000


async def sse_events(
    hub: RealtimeHub, universe_id: UUID | None, heartbeat_s: float = HEARTBEAT_S
) -> AsyncIterator[str]:
    async with hub.subscribe(universe_id) as queue:
        yield f"retry: {RETRY_MS}\nevent: ready\ndata: {{}}\n\n"
        seq = 0
        while True:
            try:
                event = await asyncio.wait_for(queue.get(), heartbeat_s)
            except TimeoutError:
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
    session: SessionDep, hub: RealtimeDep, universe_id: UUID | None = None
) -> StreamingResponse:
    """`generation.updated`, `output.added`, `entity.updated`, `job.progress` and
    `autopilot.stopped` notices of a universe (and global ones), as they are committed."""
    if universe_id is not None:
        await get_universe(session, universe_id)
    return StreamingResponse(
        sse_events(hub, universe_id),
        media_type="text/event-stream",
        headers={"cache-control": "no-cache, no-transform", "x-accel-buffering": "no"},
    )
