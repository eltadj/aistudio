"""`route`: which video model films a clip (docs/plan.md 11, pass 6; ADR 0020; ticket M9-07).

The first model of `config/capabilities.yaml` films everything until another one has shown that it
does better on this kind of shot, for a price that stays close. What a model is worth is read in
`model_evals`: the clips a person kept the first time, and the trial clips. Few clips of one kind
say little, so they are read next to what the model does on all of them.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.compiler.units import clip_seconds
from studio_core.config import RouterConfig
from studio_core.db import models
from studio_core.ir.generation import GenerationUnitIR
from studio_core.providers.base import ModelCapabilities

FIRST_PASS = "first_pass_accept"  # clips of episodes whose first version was kept
CANARY = "canary_right"  # trial clips without a fault
METRICS = (FIRST_PASS, CANARY)


@dataclass(frozen=True, slots=True)
class Mark:
    """A line of `model_evals`."""

    backend_id: str
    shot_class: str
    metric: str
    value: float
    n: int


async def marks_of(session: AsyncSession) -> list[Mark]:
    e = models.ModelEval
    rows = await session.scalars(select(e).where(e.metric.in_(METRICS)))
    return [Mark(r.backend_id, r.shot_class, r.metric, r.value, r.n) for r in rows]


def can_film(model: ModelCapabilities, unit: GenerationUnitIR) -> bool:
    """At its own shortest at least: what is too long is cut at the edit."""
    lengths = model.duration_s
    return (
        model.prompt_dialect is not None
        and lengths is not None
        and clip_seconds(unit.shots, lengths) <= lengths.max
        and (not model.ratios or unit.aspect in model.ratios)
    )


class Router:
    def __init__(self, config: RouterConfig, marks: Iterable[Mark]) -> None:
        self.config = config
        self._seen: Mapping[str, dict[str, tuple[float, float]]] = defaultdict(dict)
        for m in marks:
            if m.metric not in METRICS:
                continue
            weight = m.n if m.metric == FIRST_PASS else m.n * config.canary_weight
            right, clips = self._seen[m.backend_id].get(m.shot_class, (0.0, 0.0))
            self._seen[m.backend_id][m.shot_class] = (right + m.value * weight, clips + weight)

    def known(self, backend_id: str) -> float:
        """How many clips speak for this model."""
        return sum(clips for _, clips in self._seen.get(backend_id, {}).values())

    def reliability(self, backend_id: str, shot_class: str) -> float | None:
        """The chance that it films this kind of shot right; None: too little is known."""
        if self.known(backend_id) < self.config.needed:
            return None
        seen = self._seen[backend_id]
        right, clips = (sum(v[i] for v in seen.values()) for i in (0, 1))
        overall = (right + 1) / (clips + 2)
        own_right, own = seen.get(shot_class, (0.0, 0.0))
        return (own_right + self.config.prior * overall) / (own + self.config.prior)

    def too_dear(self, model: ModelCapabilities, default: ModelCapabilities) -> bool:
        """Whatever it does, it is never chosen by itself: only a person launches it."""
        return model.cost.usd_per_unit > default.cost.usd_per_unit * self.config.max_cost

    def choose(self, models: Sequence[ModelCapabilities], shot_class: str) -> ModelCapabilities:
        """Among models that can film it, in the order of the configuration."""
        default, *others = models
        best = self.reliability(default.backend_id, shot_class)
        if best is None:
            return default
        chosen, best = default, best + self.config.min_gain
        for model in others:
            found = self.reliability(model.backend_id, shot_class)
            if found is not None and found >= best and not self.too_dear(model, default):
                chosen, best = model, found
        return chosen


__all__ = ["CANARY", "FIRST_PASS", "METRICS", "Mark", "Router", "can_film", "marks_of"]
