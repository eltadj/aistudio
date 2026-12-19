"""Prompt dialects: one Jinja2 template per provider family (`prompt_dialect` in
config/capabilities.yaml). Rendering is pure, so prompts are snapshot-tested."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined, TemplateNotFound

from studio_core.errors import ConfigError
from studio_core.ir.generation import GenerationUnitIR
from studio_core.ir.shot import ShotIR
from studio_core.providers.base import ResolvedReferences

HUMAN = {
    "extreme_close_up": "extreme close-up",
    "close_up": "close-up",
    "medium_close_up": "medium close-up",
    "medium": "medium shot",
    "medium_wide": "medium wide shot",
    "wide": "wide shot",
    "insert": "insert shot",
    "push_in": "slow push-in",
    "pull_out": "slow pull-out",
    "pan_left": "pan left",
    "pan_right": "pan right",
    "tilt_up": "tilt up",
    "tilt_down": "tilt down",
    "handheld": "handheld camera",
    "orbit": "orbit around the subject",
}


@dataclass(frozen=True)
class TimedShot:
    shot: ShotIR
    start_s: float
    end_s: float


def _human(value: object) -> str:
    key = getattr(value, "value", value)
    return HUMAN.get(str(key), str(key).replace("_", " "))


def _name(slug: str) -> str:
    return slug.replace("-", " ").title()


def _seconds(value: float) -> str:
    return f"{value:g}"


@cache
def _environment() -> Environment:
    env = Environment(
        loader=FileSystemLoader(Path(__file__).parent),
        undefined=StrictUndefined,
        autoescape=False,  # plain-text prompts, never HTML
        keep_trailing_newline=False,
    )
    env.filters.update(human=_human, name=_name, seconds=_seconds)
    return env


def timeline(unit: GenerationUnitIR) -> list[TimedShot]:
    out, start = [], 0.0
    for shot in unit.shots:
        out.append(TimedShot(shot=shot, start_s=start, end_s=start + shot.duration_s))
        start += shot.duration_s
    return out


def render_prompt(dialect: str, unit: GenerationUnitIR, refs: ResolvedReferences) -> str:
    try:
        template = _environment().get_template(f"{dialect}.j2")
    except TemplateNotFound:
        raise ConfigError(f"unknown prompt dialect {dialect!r}") from None
    text = template.render(unit=unit, refs=refs, timeline=timeline(unit))
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)
