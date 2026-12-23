"""The ways of making somebody speak, side by side (ADR 0022; ticket ST-43).

`config/evals/dialogue.yaml` describes the steps: a call to an endpoint of fal, or something
FFmpeg does here. A step names the ones it needs as `{step}` in what it sends, so a way of making
a clip is the name of its last step, and what two ways share is made and paid once. Run by a
person (`scripts/compare_dialogue.py`): it is paid. Pure module.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import date
from decimal import ROUND_UP, Decimal
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from studio_core.errors import ConfigError

FILE = Path("evals") / "dialogue.yaml"
SOURCE = "source"  # the picture the person gives
_NAME = re.compile(r"\{([a-z_]+)\}")
_PICK = re.compile(r"^(\w+)\[(?:(\d+)|(\w+)(!?=)([\w-]+))\]$")

Media = Literal["image", "audio", "video", "words"]  # words: when each one is said
Words = Mapping[str, Any]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Price(_Strict):
    """What fal publishes for an endpoint."""

    usd: Decimal = Field(gt=0)
    per: Literal["second", "minute", "1k_chars", "call"]
    source: str
    checked: date
    note: str = ""


class Step(_Strict):
    """One thing made: by an endpoint (`endpoint`, `input`, `output`), or here (`local`)."""

    makes: Media
    endpoint: str | None = None
    input: dict[str, Any] = {}
    output: str = ""  # where the answer keeps the address of what was made
    sent_s: int = 0  # seconds of video it receives and bills too
    times: int = 1  # how many it bills for one call
    optional: bool = False  # nothing in the answer: carry on without it
    local: Literal["cast", "fit", "still", "sound", "mix"] | None = None
    of: dict[str, str] = {}  # what a local step works on: its use, then {step}
    with_: dict[str, float] = Field(default={}, alias="with")

    @model_validator(mode="after")
    def _one_way(self) -> Step:
        if (self.endpoint is None) == (self.local is None):
            raise ValueError("a step is a call to an endpoint, or something made here")
        if self.endpoint is not None and not self.output and self.makes != "words":
            raise ValueError(f"{self.endpoint}: say where its answer keeps the result")
        return self

    def names(self) -> set[str]:
        return set(_names([self.input, self.of]))


class Way(_Strict):
    label: str
    says: str  # in one sentence, for the person who judges
    last: str  # the step that ends it


class Shot(_Strict):
    label: str
    why: str
    ways: list[str]
    seconds: int = Field(ge=4, le=30)
    words: dict[str, Any]  # what the steps read as {name}; a value may name a step


class DialogueSet(_Strict):
    version: int = Field(ge=1)
    questions: dict[str, str]  # what the person marks, from 1 to 5
    prices: dict[str, Price]
    shots: dict[str, Shot]
    ways: dict[str, Way]
    steps: dict[str, Step]

    @model_validator(mode="after")
    def _known(self) -> DialogueSet:
        for name, step in self.steps.items():
            if step.endpoint is not None and step.endpoint not in self.prices:
                raise ValueError(f"step {name}: no price for {step.endpoint}")
        for name, shot in self.shots.items():
            if unknown := set(shot.ways) - set(self.ways):
                raise ValueError(f"shot {name}: unknown ways {sorted(unknown)}")
            if twice := set(shot.words) & {SOURCE, "seconds", "seconds_text", *self.steps}:
                raise ValueError(f"shot {name}: {sorted(twice)} already mean something")
            for way in shot.ways:
                self.needed(name, way)
        return self

    def words_of(self, shot: str) -> dict[str, Any]:
        found = self.shots[shot]
        return {**found.words, "seconds": found.seconds, "seconds_text": str(found.seconds)}

    def needed(self, shot: str, way: str) -> list[str]:
        """The steps of a way of making this shot, each after the ones it needs."""
        words, order = self.words_of(shot), []

        def visit(name: str, path: tuple[str, ...]) -> None:
            if name in path:
                raise ValueError(f"steps in a circle: {' > '.join([*path, name])}")
            if name in order or name == SOURCE:
                return
            if name in words:
                for inner in _names(words[name]):
                    visit(inner, (*path, name))
                return
            if name not in self.steps:
                raise ValueError(f"shot {shot}, way {way}: nothing is called {name!r}")
            for inner in sorted(self.steps[name].names()):
                visit(inner, (*path, name))
            order.append(name)

        visit(self.ways[way].last, ())
        return order

    def plan(self, shot: str, ways: Sequence[str]) -> list[str]:
        """Every step of these ways, once."""
        return list(dict.fromkeys(name for way in ways for name in self.needed(shot, way)))

    def price(self, shot: str, name: str) -> Decimal:
        """What one step costs, rounded up to the cent of a cent."""
        step = self.steps[name]
        if step.endpoint is None:
            return Decimal(0)
        price, seconds = self.prices[step.endpoint], self.shots[shot].seconds + step.sent_s
        words = self.words_of(shot)
        match price.per:
            case "second":
                units = Decimal(seconds)
            case "minute":
                units = Decimal(seconds) / 60
            case "1k_chars":
                units = Decimal(len(str(fill(step.input.get("text", ""), words)))) / 1000
            case "call":
                units = Decimal(1)
        return (price.usd * units * step.times).quantize(Decimal("0.0001"), ROUND_UP)

    def total(self, shot: str, names: Iterable[str]) -> Decimal:
        return sum((self.price(shot, n) for n in names), Decimal(0))


def _names(value: Any) -> list[str]:
    """Every {name} in what a step sends."""
    if isinstance(value, str):
        return _NAME.findall(value)
    if isinstance(value, Mapping):
        value = value.values()
    if isinstance(value, Iterable):
        return [n for v in value for n in _names(v)]
    return []


def fill(value: Any, words: Words) -> Any:
    """`value` with each {name} replaced. A text that is only a name takes the value as it is
    (a number stays a number); an entry whose value is None is left out."""
    if isinstance(value, str):
        if whole := _NAME.fullmatch(value):
            found = words.get(whole[1], value)
            return found if found == value else fill(found, words)
        return _NAME.sub(lambda m: str(fill(words.get(m[1], m[0]), words)), value)
    if isinstance(value, Mapping):
        filled = {k: fill(v, words) for k, v in value.items()}
        return {k: v for k, v in filled.items() if v is not None}
    if isinstance(value, list):
        return [v for v in (fill(v, words) for v in value) if v is not None]
    return value


def pick(answer: Any, path: str) -> str | None:
    """The address at `path` in an answer: `video.url`, `images[0].url`,
    `stems[type!=speaker].audio.url` (the first that fits)."""
    for part in path.split("."):
        name, test = part, None
        if chosen := _PICK.match(part):
            name, test = chosen[1], chosen
        answer = answer.get(name) if isinstance(answer, Mapping) else None
        if test is not None:
            answer = next(filter(_fits(test), enumerate(answer or [])), (0, None))[1]
        if answer is None:
            return None
    return answer if isinstance(answer, str) and answer else None


def _fits(test: re.Match[str]) -> Callable[[tuple[int, Any]], bool]:
    _, at, key, sign, wanted = test.groups()

    def fits(entry: tuple[int, Any]) -> bool:
        if at is not None:
            return entry[0] == int(at)
        return (str(entry[1].get(key)) == wanted) == (sign == "=")

    return fits


def load_dialogue_set(config_dir: Path) -> DialogueSet:
    path = config_dir / FILE
    try:
        return DialogueSet.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    except (OSError, ValueError) as exc:
        raise ConfigError(f"{path}: {exc}") from exc


__all__ = [
    "SOURCE",
    "DialogueSet",
    "Price",
    "Shot",
    "Step",
    "Way",
    "fill",
    "load_dialogue_set",
    "pick",
]
