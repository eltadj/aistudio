"""How the adapters of the publishing services speak HTTP (ADR 0025): what was asked and answered is
kept for the journal without the key or a signed address, and a lost answer says whether something
may have left."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Mapping
from pathlib import Path
from typing import Any

import httpx
from pydantic import SecretStr

from studio_core.config import PublishingService
from studio_core.distribution.base import Exchange, Quota
from studio_core.errors import DeliveryUnavailable, DeliveryUncertain

CHUNK = 1 << 20  # the worker has 1 GB for everything
NEVER_SENT = (
    httpx.ConnectError,
    httpx.ConnectTimeout,
    httpx.PoolTimeout,
    httpx.UnsupportedProtocol,
)
SAID = 400  # characters kept of a service's own words


def size_of(path: Path) -> int:
    return path.stat().st_size


def _part(path: Path, start: int, size: int) -> bytes:
    with path.open("rb") as file:
        file.seek(start)
        return file.read(size)


async def pieces(path: Path, start: int, size: int) -> AsyncIterator[bytes]:
    """`size` bytes of a file from `start`, a megabyte at a time."""
    end = start + size
    while start < end:
        data = await asyncio.to_thread(_part, path, start, min(CHUNK, end - start))
        if not data:
            return
        start += len(data)
        yield data


def seconds_of(value: str | None) -> float | None:
    """A `Retry-After` in seconds; a date there is not worth reading."""
    try:
        return max(float(value), 0.0) if value else None
    except ValueError:
        return None


def object_of(response: httpx.Response) -> dict[str, Any]:
    """The JSON object of an answer; anything else is an empty one."""
    try:
        found = response.json()
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}


class Wire:
    """One task's conversation with a service."""

    def __init__(
        self,
        service: PublishingService,
        key: SecretStr,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.service = service
        self.exchanges: list[Exchange] = []
        self._key = key
        self._transport = transport

    def note(
        self,
        asked: str,
        status: int | None,
        request: Mapping[str, Any] | None = None,
        answer: Mapping[str, Any] | None = None,
        quota: Quota | None = None,
    ) -> None:
        self.exchanges.append(Exchange(asked, status, request or {}, answer or {}, quota))

    async def ask(
        self,
        asked: str,
        method: str,
        url: str,
        *,
        noted: Mapping[str, Any] | None = None,
        may_leave: bool = False,
        with_key: bool = True,
        headers: Mapping[str, str] | None = None,
        params: Mapping[str, str | int] | None = None,
        json: Any = None,
        content: AsyncIterator[bytes] | None = None,
        timeout_s: float | None = None,
    ) -> httpx.Response:
        """One request. `noted` is what the journal keeps of it. No answer means that nothing left,
        but for a request that publishes (`may_leave`) whose bytes had gone out."""
        sent = dict(headers or {})
        if with_key:
            sent["Authorization"] = f"Bearer {self._key.get_secret_value()}"
        try:
            async with httpx.AsyncClient(
                transport=self._transport, timeout=timeout_s or self.service.timeout_s
            ) as client:
                return await client.request(
                    method, url, headers=sent, params=params, json=json, content=content
                )
        except httpx.TransportError as exc:
            failure = type(exc).__name__
            self.note(asked, None, noted, {"failure": failure})
            if may_leave and not isinstance(exc, NEVER_SENT):
                raise DeliveryUncertain(f"{self.service.label}: no answer ({failure})") from exc
            raise DeliveryUnavailable(f"{self.service.label}: no answer ({failure})") from exc
