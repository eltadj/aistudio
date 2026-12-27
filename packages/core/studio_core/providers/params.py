"""Parameters a person can set in the Lab's model picker (docs/plan.md, section 10; M3-11).

Each model of config/capabilities.yaml declares them under `params`:

    params:
      duration: {type: int, min: 4, max: 30, default: 6, label: "Durée (s)", operators: [generate]}
      ratio:    {type: enum, values: ["9:16", "16:9"], default: "9:16", label: "Format"}

A name the generation spec does not know (`PARAM_NAMES`) stops the start-up, and so does a
bound the model cannot honour (checked by `ModelCapabilities`). `check_params` refuses a
value out of bounds with InvalidInput (422) before any estimate. `n_outputs` is the spec's
own field; every other value goes to `GenerationSpec.params`.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from studio_core.errors import InvalidInput
from studio_core.ir.lab import Operator

# How a model works, whatever the picture is: what a person keeps from one image or video to the
# next (ADR 0021, 0024). The frame, the length, the number and the seed belong to each launch.
MANNER = ("quality", "resolution", "thinking", "enhancement")

ParamType = Literal["int", "number", "enum", "bool", "text"]
ParamValue = int | float | str | bool

# What an adapter reads, by kind of model: `n_outputs` (the spec field) plus spec.params keys.
PARAM_NAMES: dict[str, frozenset[str]] = {
    "video": frozenset({"n_outputs", "duration", "ratio", "resolution", "enhancement", "seed"}),
    "image": frozenset({"n_outputs", "size", "ratio", "resolution", "quality", "thinking", "seed"}),
    "voice": frozenset({"n_outputs", "seed", "language_code", "guidance_scale", "loudness"}),
}


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


class ParamSpec(BaseModel):
    """One adjustable parameter: its type, bounds or values, default and label."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    type: ParamType
    label: str = Field(min_length=1)
    default: ParamValue | None = None  # None: optional, left out of the spec when unset
    min: float | None = None
    max: float | None = None
    values: list[str] | None = None  # enum only
    value_labels: dict[str, str] | None = None  # what the screen shows for a value
    max_length: int | None = Field(default=None, ge=1)  # text only
    help: str | None = None
    operators: list[Operator] | None = None  # None: every operator the model supports

    @model_validator(mode="after")
    def _coherent(self) -> ParamSpec:
        numeric = self.type in ("int", "number")
        if (self.min is not None or self.max is not None) and not numeric:
            raise ValueError(f"min and max apply to int and number, not {self.type}")
        if self.min is not None and self.max is not None and self.min > self.max:
            raise ValueError("min is greater than max")
        if self.type == "int" and any(
            b is not None and not float(b).is_integer() for b in (self.min, self.max)
        ):
            raise ValueError("an int parameter has whole bounds")
        if (self.type == "enum") != bool(self.values):
            raise ValueError("an enum parameter, and only an enum, lists its values")
        if self.values is not None and len(set(self.values)) != len(self.values):
            raise ValueError("enum values repeat")
        if self.value_labels is not None and set(self.value_labels) != set(self.values or []):
            raise ValueError("value_labels names every value of the enum, and nothing else")
        if self.max_length is not None and self.type != "text":
            raise ValueError("max_length applies to text")
        if self.default is not None and (why := self.refuse(self.default)) is not None:
            raise ValueError(f"default {self.default!r}: {why}")
        return self

    def refuse(self, value: object) -> str | None:
        """Why `value` is refused, or None when it is allowed."""
        match self.type:
            case "int" | "number":
                if not (_is_int(value) if self.type == "int" else _is_number(value)):
                    return "must be an integer" if self.type == "int" else "must be a number"
                assert isinstance(value, int | float)
                if (self.min is not None and value < self.min) or (
                    self.max is not None and value > self.max
                ):
                    return f"must be between {self._bound(self.min)} and {self._bound(self.max)}"
            case "enum":
                if value not in (self.values or []):
                    return f"must be one of {', '.join(self.values or [])}"
            case "bool":
                if not isinstance(value, bool):
                    return "must be true or false"
            case "text":
                if not isinstance(value, str):
                    return "must be text"
                if self.max_length is not None and len(value) > self.max_length:
                    return f"has at most {self.max_length} characters"
        return None

    def _bound(self, bound: float | None) -> str:
        if bound is None:
            return "any"
        return str(int(bound)) if self.type == "int" else f"{bound:g}"

    def applies_to(self, operator: str) -> bool:
        return self.operators is None or operator in self.operators


@dataclass(frozen=True)
class CheckedParams:
    """Picker values checked and completed with defaults, split as the spec stores them."""

    params: dict[str, Any]
    n_outputs: int


def check_params(
    declared: Mapping[str, ParamSpec], values: Mapping[str, Any], operator: str
) -> CheckedParams:
    """Check the picker's values for `operator`; fill unset ones with their defaults.

    A key the model does not declare, a parameter that does not apply to the operator or a
    value out of bounds is refused with InvalidInput (422)."""
    out: dict[str, Any] = {}
    for name, value in values.items():
        spec = declared.get(name)
        if spec is None:
            raise InvalidInput(f"unknown parameter {name!r}", field=f"params.{name}")
        if not spec.applies_to(operator):
            raise InvalidInput(
                f"params.{name} does not apply to {operator}", field=f"params.{name}"
            )
        if value is None:
            continue
        if (why := spec.refuse(value)) is not None:
            raise InvalidInput(f"params.{name} {why}", field=f"params.{name}", value=value)
        out[name] = value
    for name, spec in declared.items():
        if name not in out and spec.default is not None and spec.applies_to(operator):
            out[name] = spec.default
    n_outputs = out.pop("n_outputs", 1)
    return CheckedParams(params=out, n_outputs=int(n_outputs))


def frame_of(params: Mapping[str, Any]) -> tuple[int, int] | None:
    """The frame these parameters ask for ("16:9" or "1216x832"), as two sides."""
    for name, separator in (("ratio", ":"), ("size", "x")):
        w, found, h = str(params.get(name) or "").partition(separator)
        if found and w.isdigit() and h.isdigit():
            return int(w), int(h)
    return None


def framed_like(
    specs: Mapping[str, ParamSpec], width: int, height: int, operator: str
) -> dict[str, ParamValue]:
    """The frame a model offers that is closest to a `width` x `height` image: the value of
    its `ratio` ("16:9") or `size` ("1216x832") list. Empty when it lets nobody choose."""
    for name, separator in (("ratio", ":"), ("size", "x")):
        spec = specs.get(name)
        if spec is None or not spec.values or not spec.applies_to(operator):
            continue

        def distance(value: str, separator: str = separator) -> float:
            w, h = value.split(separator)
            return abs(math.log(int(w) / int(h)) - math.log(width / height))

        return {name: min(spec.values, key=distance)}
    return {}
