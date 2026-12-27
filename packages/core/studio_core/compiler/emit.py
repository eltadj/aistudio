"""`emit`: a unit and its references as a `GenerationSpec` (docs/plan.md 11; ticket M4-05).

The prompt is written in the dialect of the model, its tags numbered on the very list of
references the spec carries: what @Image3 names is what the provider receives third.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from studio_core.compiler.dialects import UnitWords, render_prompt
from studio_core.errors import ConfigError
from studio_core.ir.generation import GenerationUnitIR
from studio_core.ir.lab import GenerationSpec, SpecReference
from studio_core.providers.base import (
    ModelCapabilities,
    ResolvedReference,
    ResolvedReferences,
)


def tagged(references: Sequence[SpecReference]) -> ResolvedReferences:
    """The references as `build` will see them, to number their tags. Their addresses only
    exist when the request is built."""
    return ResolvedReferences(
        items=[ResolvedReference(item=r.item, url=f"asset:{r.item.asset_id}") for r in references]
    )


def emit(
    unit: GenerationUnitIR,
    references: Sequence[SpecReference],
    model: ModelCapabilities,
    *,
    planner_version: str,
    words: UnitWords | None = None,
    manner: Mapping[str, Any] | None = None,
) -> GenerationSpec:
    """`manner`: how the model works, when it lets anybody choose (its definition…)."""
    if model.prompt_dialect is None:
        raise ConfigError(f"{model.backend_id} has no prompt dialect: it cannot film an episode")
    params: dict[str, Any] = {"duration": unit.duration_s, "ratio": unit.aspect, **(manner or {})}
    return GenerationSpec(
        media="video",
        operator="generate",
        backend_id=model.backend_id,
        prompt=render_prompt(model.prompt_dialect, unit, tagged(references), words),
        references=list(references),
        params={k: v for k, v in params.items() if k in model.params},
        dialect=model.prompt_dialect,
        planner_version=planner_version,
    )


__all__ = ["emit", "tagged"]
