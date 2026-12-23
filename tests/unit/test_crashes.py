"""Sentry gets the error and nothing about the person or their work (M8-07)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import pytest
import sentry_sdk
from sentry_sdk.transport import Transport

from services.worker.activities.lab import guarded
from studio_core.crashes import report_crash, watch_crashes
from studio_core.errors import InvalidInput
from studio_core.logging import configure_logging
from studio_core.settings import Settings

KEY = "sk-not-a-real-key-0123456789"


class Kept(Transport):
    def __init__(self) -> None:
        super().__init__({"dsn": None})
        self.events: list[dict[str, Any]] = []

    def capture_envelope(self, envelope: Any) -> None:
        self.events.append(envelope.get_event())


@pytest.fixture
def kept() -> Iterator[Kept]:
    transport = Kept()
    settings = Settings(
        studio_env="test", sentry_dsn="https://public@sentry.invalid/1", studio_release="abc123"
    )
    configure_logging(secrets=[KEY])
    assert watch_crashes(settings, "worker", transport=transport)
    yield transport
    configure_logging()
    sentry_sdk.init(dsn="")


def crash() -> None:
    prompt = "Arthur trouve une lettre"
    raise RuntimeError(f"insert failed with {KEY}\n[parameters: ('{prompt}',)]")


async def test_an_unexpected_error_of_the_worker_is_sent_bare(kept: Kept) -> None:
    async def step() -> None:
        crash()

    with pytest.raises(RuntimeError):
        await guarded(step)
    (event,) = kept.events
    error = event["exception"]["values"][-1]
    assert (error["type"], error["value"]) == ("RuntimeError", "insert failed with [REDACTED]")
    assert error["stacktrace"]["frames"][-1]["function"] == "crash"
    assert (event["release"], event["environment"]) == ("abc123", "test")
    assert event["tags"] == {"service": "worker"}
    sent = json.dumps(event, default=str)
    assert KEY not in sent and "Arthur" not in sent
    assert not {"request", "user", "breadcrumbs", "server_name", "contexts"} & event.keys()


async def test_what_the_studio_says_itself_is_not_sent(kept: Kept) -> None:
    async def step() -> None:
        raise InvalidInput("Ce clip est trop long")

    with pytest.raises(Exception, match="trop long"):
        await guarded(step)
    assert kept.events == []


def test_nothing_is_sent_without_a_key() -> None:
    assert not watch_crashes(Settings(studio_env="test", sentry_dsn=None), "api")
    report_crash(RuntimeError("nobody listens"))
