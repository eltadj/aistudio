"""fal's Platform API, for prices and billing (ST-12). Free calls: no model runs.

    GET  {base}/models/pricing?endpoint_id=a&endpoint_id=b
         -> {"prices": [{"endpoint_id", "unit_price", "unit", "currency"}]}
    GET  {base}/models/billing-events?start=&end=&limit=&cursor=
         -> {"billing_events": [{"request_id", "endpoint_id", "timestamp", "cost_total", ...}],
             "next_cursor", "has_more"}

Billing events need a key with the `billing:usage:read` permission (fal's BILLING or FULL
key preset); a 401/403 is reported in words, with what to change.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx
from pydantic import SecretStr

from studio_core.errors import Forbidden, InvalidInput, ProviderError

DEFAULT_PLATFORM_URL = "https://api.fal.ai/v1"
_PAGE = 100
_MAX_PAGES = 50


@dataclass(frozen=True)
class FalPrice:
    endpoint_id: str
    unit_price: Decimal
    unit: str
    currency: str


@dataclass(frozen=True)
class BillingEvent:
    request_id: str
    endpoint_id: str
    timestamp: datetime | None
    cost_usd: Decimal


def _decimal(value: Any) -> Decimal | None:
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


class FalPlatform:
    def __init__(
        self,
        api_key: str | SecretStr | None,
        *,
        base_url: str = DEFAULT_PLATFORM_URL,
        client: httpx.AsyncClient | None = None,
        timeout_s: float = 30.0,
    ) -> None:
        secret = api_key.get_secret_value() if isinstance(api_key, SecretStr) else api_key
        if not secret:
            raise InvalidInput(
                "La clé fal (FAL_KEY) n'est pas configurée : les prix et la facturation de fal "
                "ne peuvent pas être lus.",
                field="FAL_KEY",
            )
        self.base_url = base_url.rstrip("/")
        self._headers = {"Authorization": f"Key {secret}"}
        self._client = client or httpx.AsyncClient(timeout=timeout_s)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _get(
        self, path: str, params: list[tuple[str, str | int | float | bool | None]]
    ) -> dict[str, Any]:
        try:
            response = await self._client.get(
                f"{self.base_url}{path}", params=params, headers=self._headers
            )
        except httpx.HTTPError as exc:
            raise ProviderError(f"fal platform API unreachable: {exc}", retryable=True) from exc
        if response.status_code in (401, 403):
            raise Forbidden(
                "La clé fal ne permet pas de lire la facturation : créez une clé avec la "
                "permission billing:usage:read (préréglage BILLING ou FULL) et mettez-la dans "
                "FAL_KEY.",
                status_code=response.status_code,
            )
        if response.status_code >= 400:
            raise ProviderError(
                f"fal platform API {path}: HTTP {response.status_code}",
                retryable=response.status_code >= 500,
            )
        data = response.json()
        if not isinstance(data, dict):
            raise ProviderError(f"fal platform API {path}: unreadable answer")
        return data

    async def prices(self, endpoint_ids: Sequence[str]) -> list[FalPrice]:
        if not endpoint_ids:
            return []
        params: list[tuple[str, str | int | float | bool | None]] = [
            ("endpoint_id", e) for e in endpoint_ids
        ]
        data = await self._get("/models/pricing", params)
        found = []
        for item in data.get("prices") or []:
            if not isinstance(item, dict):
                continue
            price = _decimal(item.get("unit_price"))
            if price is None or not isinstance(item.get("endpoint_id"), str):
                continue
            found.append(
                FalPrice(
                    endpoint_id=item["endpoint_id"],
                    unit_price=price,
                    unit=str(item.get("unit", "")),
                    currency=str(item.get("currency", "USD")),
                )
            )
        return found

    async def billing_events(self, start: datetime, end: datetime) -> list[BillingEvent]:
        """Every billing event between `start` and `end`, page after page."""
        events: list[BillingEvent] = []
        cursor: str | None = None
        for _ in range(_MAX_PAGES):
            params: list[tuple[str, str | int | float | bool | None]] = [
                ("start", start.isoformat()),
                ("end", end.isoformat()),
                ("limit", _PAGE),
            ]
            if cursor:
                params.append(("cursor", cursor))
            data = await self._get("/models/billing-events", params)
            for item in data.get("billing_events") or []:
                if not isinstance(item, dict) or not isinstance(item.get("request_id"), str):
                    continue
                cost = _decimal(item.get("cost_total"))
                if cost is None:
                    continue
                stamp = item.get("timestamp")
                try:
                    when = datetime.fromisoformat(stamp) if isinstance(stamp, str) else None
                except ValueError:
                    when = None
                events.append(
                    BillingEvent(
                        request_id=item["request_id"],
                        endpoint_id=str(item.get("endpoint_id", "")),
                        timestamp=when,
                        cost_usd=cost,
                    )
                )
            cursor = data.get("next_cursor") if data.get("has_more") else None
            if not cursor:
                break
        return events
