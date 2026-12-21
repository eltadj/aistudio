"""What the Meta Model API adapters share (docs/plan.md, section 10): the key, the base URL,
the optional `safety_identifier` and the error bodies ({"error": {"code", "message",
"retryable"}})."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import httpx
from pydantic import SecretStr

from studio_core.errors import ConfigError
from studio_core.providers.base import ErrorCode, ModelCapabilities
from studio_core.providers.http import ErrorInfo, HttpBackend
from studio_core.providers.pricing import PriceBook

DEFAULT_BASE_URL = "https://api.meta.ai/v1"


class MetaApiBackend(HttpBackend):
    """Bearer auth and error normalisation of the Meta Model API."""

    codes = {
        "content_policy_violation": ErrorCode.CONTENT_POLICY,
        "service_overloaded": ErrorCode.OVERLOADED,
        "rate_limit_exceeded": ErrorCode.RATE_LIMITED,
        "invalid_request_error": ErrorCode.INVALID,
        "invalid_request": ErrorCode.INVALID,
    }

    def __init__(
        self,
        caps: ModelCapabilities,
        *,
        api_key: str | SecretStr | None,
        base_url: str = DEFAULT_BASE_URL,
        safety_identifier: str | None = None,
        client: httpx.AsyncClient | None = None,
        http_timeout_s: float = 60.0,
        prices: PriceBook | None = None,
    ) -> None:
        secret = api_key.get_secret_value() if isinstance(api_key, SecretStr) else api_key
        if not secret:
            raise ConfigError(f"{caps.backend_id}: META_MODEL_API_KEY is not set")
        if caps.model is None:
            raise ConfigError(f"{caps.backend_id}: capabilities name no model")
        super().__init__(client, http_timeout_s, prices)
        self.caps = caps
        self.backend_id = caps.backend_id
        self.base_url = base_url.rstrip("/")
        self.safety_identifier = safety_identifier
        self._headers = {"Authorization": f"Bearer {secret}"}

    def capabilities(self) -> ModelCapabilities:
        return self.caps

    def url(self, path: str) -> str:
        return f"{self.base_url}/{path.lstrip('/')}"

    @staticmethod
    def error_info(payload: Any) -> ErrorInfo:
        error = payload.get("error") if isinstance(payload, Mapping) else None
        if isinstance(error, Mapping):
            retryable = error.get("retryable")
            return (
                error.get("code") or error.get("type"),
                error.get("message"),
                retryable if isinstance(retryable, bool) else None,
            )
        if isinstance(error, str):
            return None, error, None
        return None, None, None
