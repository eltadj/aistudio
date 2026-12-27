"""The model a person works with for one kind of media, and how it works (ADR 0021, ADR 0024).

One choice for the whole studio, changed from any screen at any time: what is launched next uses
it. Each model keeps its own settings (its quality, its resolution, how much it thinks: `MANNER`),
found again when a person comes back to it. The frame, the length and the number of images belong
to each launch. What is already made keeps the model it was made with.

`lab/image_model.py` and `lab/video_model.py` say what it applies to.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.db import models
from studio_core.errors import ConfigError, InvalidInput
from studio_core.lab.backends import BackendPool
from studio_core.logging import get_logger
from studio_core.providers.base import ModelCapabilities
from studio_core.providers.params import MANNER, ParamSpec, ParamValue, check_params

log = get_logger("lab.model_choice")


def manner_of(caps: ModelCapabilities) -> dict[str, ParamSpec]:
    """The settings of a model that say how it works, not what is made."""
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
class ModelChoice:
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
        """The parameters of a launch at this frame, checked and completed."""
        asked = {**kept_manner(self.model, self.manner, operator), **frame}
        return check_params(self.model.params, asked, operator).params


@dataclass(frozen=True)
class Choices:
    """What a person can choose from, and what they chose."""

    every: Sequence[ModelChoice]  # that can run here, in the order of the catalogue
    chosen: ModelChoice | None = None  # by a person; None: the studio's own choice

    @property
    def current(self) -> ModelChoice | None:
        """The one in force: until a person chooses, or when the model they chose cannot run any
        more, it is the first of the catalogue."""
        return self.chosen or (self.every[0] if self.every else None)


class ModelChoices:
    """The choice for one kind of media, kept in `studio_settings` under `key`:
    {"backend_id": "…", "params": {"<backend_id>": {…}}}."""

    kind: Literal["image", "video"]
    key: str
    missing: str  # what is said when no model of this kind is configured

    def __init__(self, session: AsyncSession, backends: BackendPool) -> None:
        self.session = session
        self.backends = backends

    async def _stored(self) -> dict[str, Any]:
        row = await self.session.get(models.StudioSetting, self.key, populate_existing=True)
        return {} if row is None else dict(row.value)

    def _choice(self, caps: ModelCapabilities, stored: Mapping[str, Any]) -> ModelChoice:
        said = (stored.get("params") or {}).get(caps.backend_id) or {}
        defaults = {n: s.default for n, s in manner_of(caps).items() if s.default is not None}
        return ModelChoice(caps, defaults | kept_manner(caps, said))

    async def choices(self) -> Choices:
        """Every model that can run here with its settings, and the one a person chose."""
        stored = await self._stored()
        every = [self._choice(caps, stored) for caps in self.backends.usable(self.kind)]
        chosen = next((c for c in every if c.backend_id == stored.get("backend_id")), None)
        return Choices(every, chosen)

    async def current(self) -> ModelChoice:
        found = (await self.choices()).current
        if found is None:
            raise ConfigError(self.missing)
        return found

    async def of(self, backend_id: str, manner: Mapping[str, Any] | None = None) -> ModelChoice:
        """This model: working as said, else as a person last set it."""
        caps = self.backends.capabilities(backend_id)
        kept = self._choice(caps, await self._stored())
        if manner is None:
            return kept
        self._check(caps, manner)
        return ModelChoice(caps, dict(kept.manner) | kept_manner(caps, manner))

    @staticmethod
    def _check(caps: ModelCapabilities, manner: Mapping[str, Any]) -> None:
        known = manner_of(caps)
        for name, value in manner.items():
            if name not in known:
                raise InvalidInput(f"{name} is not a setting of this model", field=f"params.{name}")
            if (why := known[name].refuse(value)) is not None:
                raise InvalidInput(f"params.{name} {why}", field=f"params.{name}", value=value)

    async def choose(
        self, backend_id: str | None, manner: Mapping[str, Any], *, by: str
    ) -> Choices:
        """From now on, everything of this kind is made with this model, working like this.
        None: the studio chooses again; what each model was set to stays."""
        stored = await self._stored()
        params = dict(stored.get("params") or {})
        if backend_id is None:
            if manner:
                raise InvalidInput("settings belong to a model", field="params")
        else:
            caps = self.backends.capabilities(backend_id)
            if caps.kind != self.kind:
                raise InvalidInput(f"{backend_id} does not make {self.kind}s", field="backend_id")
            self._check(caps, manner)
            params[backend_id] = {**(params.get(backend_id) or {}), **manner}
        row = {
            "value": {"backend_id": backend_id, "params": params},
            "updated_by": by,
            "updated_at": datetime.now(UTC),
        }
        s = models.StudioSetting
        await self.session.execute(
            insert(s)
            .values(key=self.key, **row)
            .on_conflict_do_update(index_elements=[s.key], set_=row)
        )
        manner = params.get(backend_id) or {} if backend_id else {}
        log.info("model.chosen", kind=self.kind, backend_id=backend_id, manner=manner, by=by)
        return await self.choices()


__all__ = ["Choices", "ModelChoice", "ModelChoices", "kept_manner", "manner_of"]
