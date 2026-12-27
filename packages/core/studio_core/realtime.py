"""Live updates (docs/plan.md 17.13): events published with Postgres NOTIFY, fanned out to SSE.

    await publish(session, StreamEvent(type="entity.updated", universe_id=u, data={...}))
    # delivered to listeners when the session commits; never if it rolls back

Each API process keeps one LISTEN connection (`RealtimeHub`) and hands every event to the
subscribers of its universe. Events are small notices (ids, status, progress): clients
refetch what they show. LISTEN has no SQLAlchemy form, so this module also holds the one
psycopg statement that issues it.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

import psycopg
from psycopg import sql
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import func, select
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.errors import InvalidInput
from studio_core.logging import get_logger

CHANNEL = "studio_events"
# Postgres refuses NOTIFY payloads of 8,000 bytes or more.
MAX_PAYLOAD_BYTES = 7_900
# Events kept for a subscriber that reads slowly; the oldest go first.
QUEUE_SIZE = 256

StreamEventType = Literal[
    "generation.updated",
    "output.added",
    "entity.updated",
    "job.progress",
    "autopilot.stopped",
    "workflow.progress",  # an episode moved: {episode_id, status}
    "take.updated",  # {take_id, unit_id, episode_id, status}
    "publication.updated",  # what leaves for a network moved: {id, episode_id, state}
]

JobStatus = Literal[
    "queued", "submitted", "running", "completed", "failed", "cancelled", "budget_blocked"
]

log = get_logger("realtime")


class StreamEvent(BaseModel):
    """A notice for the console. `universe_id` None reaches every subscriber."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    type: StreamEventType
    universe_id: UUID | None
    data: dict[str, Any] = Field(default_factory=dict)


class JobUpdate(BaseModel):
    """`data` of `generation.updated` and `job.progress`: one card of the jobs drawer."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: UUID
    label: str
    status: JobStatus
    progress: float | None = Field(default=None, ge=0, le=1)
    done: int | None = None
    total: int | None = None
    estimate_usd: Decimal | None = None
    settled_usd: Decimal | None = None
    reason: str | None = None
    thumbnail_asset_id: UUID | None = None
    created_at: datetime | None = Field(default=None, description="When it was launched")
    workflow_id: str | None = Field(
        default=None, description="What pauses, amends or cancels it (POST /workflows/{id}/signal)"
    )
    group: str | None = Field(default=None, description="The set it belongs to (Vues…)")


def job_event(universe_id: UUID | None, update: JobUpdate) -> StreamEvent:
    return StreamEvent(
        type="generation.updated",
        universe_id=universe_id,
        data=update.model_dump(mode="json", exclude_none=True),
    )


async def publish(session: AsyncSession, event: StreamEvent) -> None:
    """Queue `event` in the session's transaction; listeners get it on commit."""
    payload = event.model_dump_json()
    if len(payload.encode()) >= MAX_PAYLOAD_BYTES:
        raise InvalidInput(f"stream event too large for NOTIFY ({len(payload)} bytes)")
    await session.execute(select(func.pg_notify(CHANNEL, payload)))


def libpq_dsn(database_url: str) -> str:
    """A SQLAlchemy URL (`postgresql+psycopg://…`) as a libpq connection string."""
    return make_url(database_url).set(drivername="postgresql").render_as_string(hide_password=False)


Subscriber = tuple[UUID | None, "asyncio.Queue[StreamEvent]"]


class RealtimeHub:
    """One LISTEN connection for the process, started by the first subscriber."""

    def __init__(self, database_url: str, *, reconnect_delay_s: float = 1.0) -> None:
        self._dsn = libpq_dsn(database_url)
        self._reconnect_delay_s = reconnect_delay_s
        self._subscribers: set[Subscriber] = set()
        self._task: asyncio.Task[None] | None = None
        self._listening = asyncio.Event()

    async def start(self, timeout_s: float = 10.0) -> None:
        """Start listening (once) and wait until LISTEN is active."""
        if self._task is None or self._task.done():
            self._listening.clear()
            self._task = asyncio.create_task(self._listen(), name="realtime-listen")
        await asyncio.wait_for(self._listening.wait(), timeout_s)

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    @contextlib.asynccontextmanager
    async def subscribe(
        self, universe_id: UUID | None
    ) -> AsyncIterator[asyncio.Queue[StreamEvent]]:
        """Events of `universe_id` and global ones (None: of every universe), from now until the
        block exits."""
        await self.start()
        queue: asyncio.Queue[StreamEvent] = asyncio.Queue(maxsize=QUEUE_SIZE)
        subscriber: Subscriber = (universe_id, queue)
        self._subscribers.add(subscriber)
        try:
            yield queue
        finally:
            self._subscribers.discard(subscriber)

    @property
    def subscriber_count(self) -> int:
        return len(self._subscribers)

    def dispatch(self, payload: str) -> None:
        try:
            event = StreamEvent.model_validate_json(payload)
        except ValidationError:
            log.warning("realtime.bad_payload", size=len(payload))
            return
        for universe_id, queue in list(self._subscribers):
            if None not in (event.universe_id, universe_id) and universe_id != event.universe_id:
                continue
            if queue.full():
                queue.get_nowait()  # a slow reader loses the oldest notice, not the newest
                log.warning("realtime.queue_full", universe_id=str(universe_id))
            queue.put_nowait(event)

    async def _listen(self) -> None:
        while True:
            try:
                conn = await psycopg.AsyncConnection.connect(self._dsn, autocommit=True)
                async with conn:
                    await conn.execute(sql.SQL("LISTEN {}").format(sql.Identifier(CHANNEL)))
                    self._listening.set()
                    log.info("realtime.listening", channel=CHANNEL)
                    async for notice in conn.notifies():
                        self.dispatch(notice.payload)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # connection lost: listen again after a pause
                self._listening.clear()
                log.warning("realtime.reconnect", error=type(exc).__name__)
                await asyncio.sleep(self._reconnect_delay_s)


def sse_message(event: StreamEvent, seq: int) -> str:
    """One Server-Sent Events message: `id`, `event` (the type) and `data` (JSON)."""
    data = event.model_dump_json(include={"universe_id", "data"})
    return f"id: {seq}\nevent: {event.type}\ndata: {data}\n\n"
