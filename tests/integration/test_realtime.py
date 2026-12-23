"""U1-05: live updates published with NOTIFY reach the subscribers of their universe."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI

from services.api.main import create_app
from studio_core.db import models
from studio_core.db.session import Database
from studio_core.errors import InvalidInput
from studio_core.realtime import RealtimeHub, StreamEvent, publish
from tests.conftest import make_settings, make_token

pytestmark = pytest.mark.integration

TIMEOUT_S = 5.0


def event(universe_id: UUID | None, kind: str = "entity.updated", **data: Any) -> StreamEvent:
    return StreamEvent(type=kind, universe_id=universe_id, data=data)  # type: ignore[arg-type]


async def make_universe(db: Database, slug: str) -> UUID:
    async with db.session() as session:
        universe = models.Universe(slug=slug, name=slug.title())
        session.add(universe)
        await session.flush()
        return universe.id


@asynccontextmanager
async def hub_for(migrated_url: str) -> AsyncIterator[RealtimeHub]:
    hub = RealtimeHub(migrated_url)
    try:
        yield hub
    finally:
        await hub.stop()


async def next_event(queue: asyncio.Queue[StreamEvent]) -> StreamEvent:
    return await asyncio.wait_for(queue.get(), TIMEOUT_S)


async def test_a_committed_event_reaches_its_universe_only(db: Database, migrated_url: str) -> None:
    moon, other = uuid4(), uuid4()
    async with (
        hub_for(migrated_url) as hub,
        hub.subscribe(moon) as mine,
        hub.subscribe(other) as theirs,
        hub.subscribe(None) as every,
    ):
        async with db.session() as session:
            await publish(session, event(moon, entity_id="e1"))
        got = await next_event(mine)
        assert got.type == "entity.updated"
        assert got.universe_id == moon
        assert got.data == {"entity_id": "e1"}
        # A global notice reaches both; the other universe never saw moon's.
        async with db.session() as session:
            await publish(session, event(None, "autopilot.stopped", reason="budget"))
        assert (await next_event(mine)).type == "autopilot.stopped"
        assert (await next_event(theirs)).type == "autopilot.stopped"
        assert theirs.empty()
        # « À valider » shows every universe, and hears them all.
        assert [(await next_event(every)).universe_id for _ in range(2)] == [moon, None]


async def test_a_rolled_back_event_is_never_delivered(db: Database, migrated_url: str) -> None:
    moon = uuid4()
    async with hub_for(migrated_url) as hub, hub.subscribe(moon) as queue:
        with pytest.raises(RuntimeError):
            async with db.session() as session:
                await publish(session, event(moon, entity_id="lost"))
                raise RuntimeError("abort the unit of work")
        async with db.session() as session:
            await publish(session, event(moon, entity_id="kept"))
        assert (await next_event(queue)).data == {"entity_id": "kept"}
        assert queue.empty()


async def test_an_oversized_event_is_refused(db: Database) -> None:
    async with db.session() as session:
        with pytest.raises(InvalidInput):
            await publish(session, event(None, blob="x" * 8000))


async def test_a_slow_reader_keeps_the_newest_notices(migrated_url: str) -> None:
    queue: asyncio.Queue[StreamEvent]
    async with hub_for(migrated_url) as hub, hub.subscribe(None) as queue:
        for i in range(300):
            hub.dispatch(event(None, n=i).model_dump_json())
        assert queue.qsize() == 256
        assert (await next_event(queue)).data == {"n": 44}
    hub.dispatch("not json")  # ignored, logged


# ------------------------------------------------------------------- SSE over ASGI
Receive = Callable[[], Awaitable[dict[str, Any]]]


@asynccontextmanager
async def open_stream(app: FastAPI, query: str, token: str | None = None):  # type: ignore[no-untyped-def]
    """GET /api/v1/stream as a client that reads the body while it arrives."""
    headers = [(b"authorization", f"Bearer {token or make_token()}".encode())]
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/api/v1/stream",
        "raw_path": b"/api/v1/stream",
        "root_path": "",
        "query_string": query.encode(),
        "headers": headers,
        "server": ("test", 80),
        "client": ("test", 1234),
    }
    gone = asyncio.Event()
    requested = False
    status: asyncio.Future[int] = asyncio.get_running_loop().create_future()
    chunks: asyncio.Queue[bytes] = asyncio.Queue()

    async def receive() -> dict[str, Any]:
        nonlocal requested
        if not requested:
            requested = True
            return {"type": "http.request", "body": b"", "more_body": False}
        await gone.wait()
        return {"type": "http.disconnect"}

    async def send(message: dict[str, Any]) -> None:
        if message["type"] == "http.response.start":
            status.set_result(message["status"])
        elif message["type"] == "http.response.body":
            await chunks.put(message.get("body", b""))

    task = asyncio.create_task(app(scope, receive, send))  # type: ignore[arg-type]

    async def read_until(marker: str) -> str:
        text = ""
        while marker not in text:
            text += (await asyncio.wait_for(chunks.get(), TIMEOUT_S)).decode()
        return text

    try:
        yield await asyncio.wait_for(status, TIMEOUT_S), read_until
    finally:
        gone.set()
        await asyncio.wait_for(task, TIMEOUT_S)
        if app.state.realtime is not None:
            await app.state.realtime.stop()


def messages(text: str) -> list[dict[str, str]]:
    out = []
    for block in text.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        if "event" in fields:
            out.append(fields)
    return out


async def test_the_stream_sends_ready_then_each_committed_notice(
    db: Database, migrated_url: str
) -> None:
    app = create_app(settings=make_settings(migrated_url), db=db)
    moon = await make_universe(db, "moon")
    async with open_stream(app, f"universe_id={moon}") as (status, read_until):
        assert status == 200
        first = await read_until("event: ready")
        assert first.startswith("retry: 3000\n")
        async with db.session() as session:
            await publish(session, event(moon, "output.added", output_id="o1"))
        text = await read_until("event: output.added")
        [message] = [m for m in messages(text) if m["event"] == "output.added"]
        assert message["id"] == "1"
        assert json.loads(message["data"]) == {
            "universe_id": str(moon),
            "data": {"output_id": "o1"},
        }
    # The subscription ends with the connection.
    assert app.state.realtime is None or app.state.realtime.subscriber_count == 0


async def test_the_stream_needs_a_known_universe_and_a_token(
    db: Database, migrated_url: str
) -> None:
    app = create_app(settings=make_settings(migrated_url), db=db)
    async with open_stream(app, f"universe_id={uuid4()}") as (status, read_until):
        assert status == 404
        assert "not found" in (await read_until("}")).lower()
    async with open_stream(app, "", token="not-a-jwt") as (status, _):
        assert status == 401


async def test_a_fake_job_plays_queued_running_completed(db: Database, migrated_url: str) -> None:
    import httpx

    app = create_app(settings=make_settings(migrated_url), db=db)
    moon = await make_universe(db, "moon")
    async with hub_for(migrated_url) as hub, hub.subscribe(moon) as queue:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            r = await client.post(
                "/api/v1/dev/fake-jobs",
                json={"universe_id": str(moon), "steps": 2, "interval_ms": 20},
                headers={"authorization": f"Bearer {make_token()}"},
            )
        assert r.status_code == 202
        job_id = r.json()["id"]
        statuses = []
        while not statuses or statuses[-1] != "completed":
            got = await next_event(queue)
            assert got.type == "generation.updated"
            assert got.data["id"] == job_id
            statuses.append(got.data["status"])
        assert statuses == ["queued", "running", "running", "completed"]
        assert got.data["progress"] == 1.0
        assert got.data["settled_usd"] == "0"


async def test_dev_routes_are_absent_in_production(db: Database, migrated_url: str) -> None:
    import httpx

    settings = make_settings(migrated_url, studio_env="prod")
    app = create_app(settings=settings, db=db)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r = await client.post(
            "/api/v1/dev/events",
            json={"type": "entity.updated", "universe_id": None, "data": {}},
            headers={"authorization": f"Bearer {make_token()}"},
        )
    assert r.status_code == 404
