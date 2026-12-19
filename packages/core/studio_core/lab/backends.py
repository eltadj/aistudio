"""Back ends of the Lab, built once per process (docs/plan.md, section 10).

The API builds requests with them to estimate a cost (`build` is pure); the worker also
calls them, always through BudgetGuard. A fake keeps its jobs in memory, so one instance per
process serves the submit, poll and download of a job.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from pydantic import SecretStr

from studio_core.errors import InvalidInput
from studio_core.media import MediaTools
from studio_core.providers.base import (
    AudioBackend,
    ImageBackend,
    ModelCapabilities,
    VideoBackend,
)
from studio_core.providers.registry import CapabilityRegistry

Backend = VideoBackend | ImageBackend | AudioBackend
SecretLookup = Callable[[str], SecretStr | str | None]


def _no_secret(_: str) -> None:
    return None


class BackendPool:
    def __init__(
        self,
        registry: CapabilityRegistry,
        *,
        include_fakes: bool,
        secret: SecretLookup = _no_secret,
        media: MediaTools | None = None,
        adapters: Mapping[str, Backend] | None = None,
    ) -> None:
        """`secret` reads a key by its environment name (META_MODEL_API_KEY); `adapters`
        replaces built adapters (tests give fakes that fail on purpose)."""
        self.registry = registry
        self.include_fakes = include_fakes
        self.secret = secret
        self.media = media
        self._adapters: dict[str, Backend] = dict(adapters or {})

    def capabilities(self, backend_id: str) -> ModelCapabilities:
        """The model's entry, if it can run here (NotFound if unknown, 422 if unavailable)."""
        caps = self.registry.get(backend_id)
        if backend_id in self._adapters:
            return caps
        if caps.is_fake and not self.include_fakes:
            raise InvalidInput(f"{backend_id} is a fake back end, refused here", field="backend_id")
        if not caps.is_fake and not self._key(caps):
            raise InvalidInput(
                f"{backend_id} is not configured: {caps.secret} is not set", field="backend_id"
            )
        return caps

    def _key(self, caps: ModelCapabilities) -> str | None:
        value = self.secret(caps.secret) if caps.secret else None
        if isinstance(value, SecretStr):
            value = value.get_secret_value()
        return value or None

    def get(self, backend_id: str) -> Backend:
        if (adapter := self._adapters.get(backend_id)) is not None:
            return adapter
        caps = self.capabilities(backend_id)
        deps: dict[str, Any] = {}
        if caps.is_fake:
            if caps.kind == "video" and self.media is not None:
                deps["media"] = self.media
        else:
            deps["api_key"] = self._key(caps)
        built: Backend = self.registry.build(backend_id, **deps)
        self._adapters[backend_id] = built
        return built
