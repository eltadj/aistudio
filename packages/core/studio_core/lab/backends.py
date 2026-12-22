"""Back ends of the Lab, built once per process (docs/plan.md, section 10).

The API builds requests with them to estimate a cost (`build` is pure); the worker also
calls them, always through BudgetGuard. A fake keeps its jobs in memory, so one instance per
process serves the submit, poll and download of a job.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

import httpx
from pydantic import SecretStr

from studio_core.errors import InvalidInput
from studio_core.media import MediaTools
from studio_core.providers.base import (
    AudioBackend,
    BackendKind,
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
        client: httpx.AsyncClient | None = None,
    ) -> None:
        """`secret` reads a key by its environment name (META_MODEL_API_KEY); `adapters`
        replaces built adapters (tests give fakes that fail on purpose); `client` is the HTTP
        client of the real ones (the production rehearsal answers from recordings)."""
        self.registry = registry
        self.include_fakes = include_fakes
        self.secret = secret
        self.media = media
        self.client = client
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

    def usable(self, kind: BackendKind | None = None) -> list[ModelCapabilities]:
        """The models that can run here, in the catalogue's order."""
        return [
            m
            for m in self.registry
            if (kind is None or m.kind == kind)
            and (
                m.backend_id in self._adapters
                or (self.include_fakes if m.is_fake else self._key(m) is not None)
            )
        ]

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
            if self.client is not None:
                deps["client"] = self.client
            if getattr(self.registry.adapter_class(backend_id), "takes_media", False):
                deps["media"] = self.media
        built: Backend = self.registry.build(backend_id, **deps)
        self._adapters[backend_id] = built
        return built
