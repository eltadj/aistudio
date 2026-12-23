"""The image model a person works with, and how it works (ST-35, ADR 0021).

One choice for the whole studio, changed from any screen at any time: what is launched next uses
it, the Lab, the sheets, Claude's cards, the Autopilot and the storyboard alike. Each model keeps
its own settings (its quality, its resolution, how much it thinks: `MANNER`), found again when a
person comes back to it. The frame and the number of images belong to each launch.

What is already made keeps the model it was made with. Until a person chooses, or when the model
they chose cannot run any more, it is the first of the catalogue.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.db import models
from studio_core.errors import ConfigError, InvalidInput
from studio_core.lab.backends import BackendPool
from studio_core.logging import get_logger
from studio_core.providers.base import ModelCapabilities
from studio_core.providers.params import MANNER, ParamSpec, ParamValue, check_params

log = get_logger("lab.image_model")
KEY = "image_model"  # `studio_settings`: {"backend_id": "…", "params": {"<backend_id>": {…}}}


def manner_of(caps: ModelCapabilities) -> dict[str, ParamSpec]:
    """The settings of a model that say how it works, not what the picture is."""
    return {name: caps.params[name] for name in MANNER if name in caps.params}


def kept_manner(
    caps: ModelCapabilities, values: Mapping[str, Any], operator: str | None = None
) -> dict[str, ParamValue]:
    """Of these values, the ones this model still takes (for this operator)."""
    return {
        name: values[name]
        for name, spec in manner_of(caps).items()
        if values.get(name) is not None
        and spec.refuse(values[name]) is None
        and (operator is None or spec.applies_to(operator))
    }


@dataclass(frozen=True)
class ImageChoice:
    """A model, and how it works."""

    model: ModelCapabilities
    manner: Mapping[str, ParamValue] = field(default_factory=dict)

    @property
    def backend_id(self) -> str:
        return self.model.backend_id

    @property
    def label(self) -> str:
        return self.model.label or self.model.backend_id

    def params(self, frame: Mapping[str, Any], operator: str = "generate") -> dict[str, Any]:
        """The parameters of an image at this frame, checked and completed."""
        asked = {**kept_manner(self.model, self.manner, operator), **frame}
        return check_params(self.model.params, asked, operator).params


class ImageModels:
    def __init__(self, session: AsyncSession, backends: BackendPool) -> None:
        self.session = session
        self.backends = backends

    async def _stored(self) -> dict[str, Any]:
        row = await self.session.get(models.StudioSetting, KEY, populate_existing=True)
        return {} if row is None else dict(row.value)

    def _choice(self, caps: ModelCapabilities, stored: Mapping[str, Any]) -> ImageChoice:
        said = (stored.get("params") or {}).get(caps.backend_id) or {}
        defaults = {n: s.default for n, s in manner_of(caps).items() if s.default is not None}
        return ImageChoice(caps, defaults | kept_manner(caps, said))

    async def choices(self) -> tuple[ImageChoice | None, list[ImageChoice]]:
        """The one in force, and every model that can run here with its settings."""
        usable = self.backends.usable("image")
        stored = await self._stored()
        every = [self._choice(caps, stored) for caps in usable]
        chosen = next((c for c in every if c.backend_id == stored.get("backend_id")), None)
        return chosen or (every[0] if every else None), every

    async def current(self) -> ImageChoice:
        chosen, _ = await self.choices()
        if chosen is None:
            raise ConfigError(
                "Aucun modèle d’image n’est configuré : ajoutez sa clé dans les réglages"
            )
        return chosen

    async def of(self, backend_id: str, manner: Mapping[str, Any] | None = None) -> ImageChoice:
        """This model: working as said, else as a person last set it."""
        caps = self.backends.capabilities(backend_id)
        kept = self._choice(caps, await self._stored())
        if manner is None:
            return kept
        self._check(caps, manner)
        return ImageChoice(caps, dict(kept.manner) | kept_manner(caps, manner))

    @staticmethod
    def _check(caps: ModelCapabilities, manner: Mapping[str, Any]) -> None:
        known = manner_of(caps)
        for name, value in manner.items():
            if name not in known:
                raise InvalidInput(f"{name} is not a setting of this model", field=f"params.{name}")
            if (why := known[name].refuse(value)) is not None:
                raise InvalidInput(f"params.{name} {why}", field=f"params.{name}", value=value)

    async def choose(self, backend_id: str, manner: Mapping[str, Any], *, by: str) -> ImageChoice:
        """From now on, images are made with this model, working like this."""
        caps = self.backends.capabilities(backend_id)
        if caps.kind != "image":
            raise InvalidInput(f"{backend_id} does not make images", field="backend_id")
        self._check(caps, manner)
        stored = await self._stored()
        params = dict(stored.get("params") or {})
        params[backend_id] = {**(params.get(backend_id) or {}), **manner}
        row = {
            "value": {"backend_id": backend_id, "params": params},
            "updated_by": by,
            "updated_at": datetime.now(UTC),
        }
        s = models.StudioSetting
        await self.session.execute(
            insert(s).values(key=KEY, **row).on_conflict_do_update(index_elements=[s.key], set_=row)
        )
        log.info("image_model.chosen", backend_id=backend_id, manner=params[backend_id], by=by)
        return self._choice(caps, row["value"])  # type: ignore[arg-type]


__all__ = ["ImageChoice", "ImageModels", "kept_manner", "manner_of"]
