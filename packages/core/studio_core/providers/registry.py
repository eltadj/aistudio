"""Capability registry: config/capabilities.yaml, validated once at start-up.

An unknown key, a missing field or a bad `extends` stops the process with a ConfigError
naming the model. Adapters are imported lazily, when a back end is first built, so the API
does not load provider SDKs it never uses.
"""

from __future__ import annotations

import importlib
from collections.abc import Collection, Iterator, Mapping
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from studio_core.config import load_yaml
from studio_core.errors import ConfigError, NotFound
from studio_core.providers.base import BackendKind, ModelCapabilities

CAPABILITIES_FILE = "capabilities.yaml"
_TOP_LEVEL = {"models"}
_ENTRY_KEYS = (set(ModelCapabilities.model_fields) - {"backend_id"}) | {"extends"}


def _merge(base: Mapping[str, Any], override: Mapping[str, Any]) -> dict[str, Any]:
    """Deep merge for `extends`: nested mappings merge, everything else is replaced."""
    out = dict(base)
    for key, value in override.items():
        if isinstance(value, Mapping) and isinstance(out.get(key), Mapping):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def _resolve(
    raw: Mapping[str, Mapping[str, Any]], backend_id: str, seen: tuple[str, ...]
) -> dict[str, Any]:
    if backend_id in seen:
        cycle = " -> ".join((*seen, backend_id))
        raise ConfigError(f"{CAPABILITIES_FILE}: circular extends ({cycle})")
    entry = dict(raw[backend_id])
    parent = entry.pop("extends", None)
    if parent is None:
        return entry
    if not isinstance(parent, str) or parent not in raw:
        raise ConfigError(f"{CAPABILITIES_FILE}: {backend_id} extends unknown model {parent!r}")
    return _merge(_resolve(raw, parent, (*seen, backend_id)), entry)


def _format(exc: ValidationError) -> str:
    parts = []
    for err in exc.errors():
        where = ".".join(str(p) for p in err["loc"]) or "(entry)"
        what = "unknown key" if err["type"] == "extra_forbidden" else err["msg"]
        parts.append(f"{where}: {what}")
    return "; ".join(parts)


class CapabilityRegistry:
    def __init__(self, models: Mapping[str, ModelCapabilities]) -> None:
        self._models = dict(models)

    @classmethod
    def from_mapping(
        cls, data: Mapping[str, Any], source: str = CAPABILITIES_FILE
    ) -> CapabilityRegistry:
        unknown = set(data) - _TOP_LEVEL
        if unknown:
            raise ConfigError(f"{source}: unknown top-level key(s) {', '.join(sorted(unknown))}")
        raw = data.get("models")
        if not isinstance(raw, Mapping) or not raw:
            raise ConfigError(f"{source}: 'models' must be a non-empty mapping")
        for backend_id, entry in raw.items():
            if not isinstance(entry, Mapping):
                raise ConfigError(f"{source}: {backend_id} must be a mapping")
            # Checked before `extends` so the error names the entry that wrote the key.
            extra = sorted(set(entry) - _ENTRY_KEYS)
            if extra:
                raise ConfigError(f"{source}: {backend_id}: {', '.join(extra)}: unknown key")
        models: dict[str, ModelCapabilities] = {}
        for backend_id in raw:
            entry = _resolve(raw, backend_id, ())
            try:
                models[backend_id] = ModelCapabilities.model_validate(
                    {**entry, "backend_id": backend_id}
                )
            except ValidationError as exc:
                raise ConfigError(f"{source}: {backend_id}: {_format(exc)}") from exc
        return cls(models)

    def __contains__(self, backend_id: object) -> bool:
        return backend_id in self._models

    def __iter__(self) -> Iterator[ModelCapabilities]:
        return iter(self._models.values())

    def __len__(self) -> int:
        return len(self._models)

    def get(self, backend_id: str) -> ModelCapabilities:
        try:
            return self._models[backend_id]
        except KeyError:
            raise NotFound(f"no model '{backend_id}' in {CAPABILITIES_FILE}") from None

    def of_kind(self, kind: BackendKind) -> list[ModelCapabilities]:
        return [m for m in self._models.values() if m.kind == kind]

    def check_secrets(self, known: Collection[str]) -> None:
        """Every `secret` names a known secret setting (checked at start-up)."""
        unknown = sorted(
            f"{m.backend_id}: {m.secret}" for m in self if m.secret and m.secret not in known
        )
        if unknown:
            raise ConfigError(f"{CAPABILITIES_FILE}: unknown secret ({'; '.join(unknown)})")

    def available(
        self,
        configured: Collection[str],
        *,
        include_fakes: bool,
        kind: BackendKind | None = None,
    ) -> list[ModelCapabilities]:
        """Back ends that can run here: real ones whose secret is configured, plus the fakes
        when `include_fakes` (every environment but production)."""
        return [
            m
            for m in self
            if (kind is None or m.kind == kind)
            and (include_fakes if m.is_fake else m.secret in configured)
        ]

    def adapter_class(self, backend_id: str) -> type[Any]:
        """Import the adapter class named by the entry (`package.module:Class`)."""
        path = self.get(backend_id).adapter
        module_name, _, class_name = path.partition(":")
        try:
            module = importlib.import_module(module_name)
        except ImportError as exc:
            raise ConfigError(
                f"{backend_id}: cannot import adapter module {module_name}: {exc}"
            ) from exc
        cls = getattr(module, class_name, None)
        if not isinstance(cls, type):
            raise ConfigError(f"{backend_id}: {module_name} has no class {class_name}")
        return cls

    def build(self, backend_id: str, **deps: Any) -> Any:
        """Instantiate the adapter: `Adapter(capabilities, **deps)`."""
        return self.adapter_class(backend_id)(self.get(backend_id), **deps)


def load_capabilities(config_dir: Path) -> CapabilityRegistry:
    return CapabilityRegistry.from_mapping(
        load_yaml(CAPABILITIES_FILE, config_dir), source=str(config_dir / CAPABILITIES_FILE)
    )
