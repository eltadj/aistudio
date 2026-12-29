"""Prompt dialects: one Jinja2 template per provider family (`prompt_dialect` in
config/capabilities.yaml). Rendering is pure, so prompts are snapshot-tested.

A unit says what is shown; its contracts say what the canon wants seen (outfit, bandage,
what is held); `UnitWords` brings what the unit does not carry: the names of the canon, the
light of the scene, the art direction."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from uuid import UUID

from jinja2 import Environment, FileSystemLoader, StrictUndefined, TemplateNotFound

from studio_core.compiler.contracts import condition_words
from studio_core.compiler.sheet_words import SheetWords, sheet_words
from studio_core.errors import ConfigError
from studio_core.ir.base import EntityRef
from studio_core.ir.continuity import ContinuitySheet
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
class UnitWords:
    """What a prompt says beyond the shots."""

    names: Mapping[UUID, str] = field(default_factory=dict)  # canon names, by entity
    looks: Mapping[UUID, str] = field(default_factory=dict)  # one line each, for want of images
    things: Mapping[str, str] = field(default_factory=dict)  # slug -> name (outfits, props)
    light: str = ""  # "night", "dawn"
    weather: str = ""
    style: str = ""  # the art direction of the universe, in words
    several: str = ""  # said when several people share the clip
    people: frozenset[UUID] = frozenset()  # those who could speak, among who is on screen
    opens: bool = False  # each shot opens on its key image, instead of taking its framing (ST-37)
    one_drawing: str = ""  # said of people and set when no key image shows them (ST-39)
    sharp_set: str = ""
    sheet: ContinuitySheet | None = None  # what stays the same from shot to shot (ST-45)
    carries_on: bool = False  # a film goes on: its key image says how it is drawn, not where it is
    # How long before the end of its clip a gesture is over (TM-05); none: asked before the clip was
    # told its own length, and not only that of its shot.
    settle_s: float | None = None

    def name(self, entity: EntityRef) -> str:
        return self.names.get(entity.entity_id) or _name(entity.slug)

    def thing(self, slug: str) -> str:
        return self.things.get(slug) or slug.replace("-", " ")


@dataclass(frozen=True)
class TimedShot:
    shot: ShotIR
    start_s: float
    end_s: float
    angle: str = ""  # where the camera stands, when it is not facing the subject
    looks: tuple[str, ...] = ()  # what the canon wants seen, said when it is new
    sketch: str = ""  # the tag of its key image, when the storyboard has one
    view: str = ""  # the tag of what its camera sees of the stage, when it was given that view
    sides: tuple[str, ...] = ()  # who is to the left of whom when it opens
    speaks: bool = False  # the lips of somebody on screen are seen saying something
    listens: bool = False  # somebody else is on screen meanwhile
    sheet: SheetWords | None = None  # its line of the continuity sheet
    done_s: float | None = None  # when its gesture is over, if the clip goes on after

    @property
    def on_screen(self) -> frozenset[EntityRef]:
        return frozenset(p.entity for p in self.shot.placements)


def _angle(shot: ShotIR) -> str:
    """The camera in words; facing the subject at eye level says nothing."""
    yaw, pitch = shot.camera.yaw_deg, shot.camera.pitch_deg
    side, turn = ("left" if yaw < 0 else "right"), abs(yaw)
    parts = []
    if turn > 157:
        parts.append("seen from behind")
    elif turn > 112:
        parts.append(f"seen from behind, over the {side} side")
    elif turn > 67:
        parts.append(f"{side} profile")
    elif turn > 22:
        parts.append(f"three-quarter {side} view")
    if abs(pitch) >= 15:
        parts.append("high angle" if pitch < 0 else "low angle")
    return ", ".join(parts)


def camera_words(shot: ShotIR) -> str:
    """How a shot is framed, for somebody who reads the list: "medium shot, left profile"."""
    move = "" if shot.camera.move == "static" else _human(shot.camera.move)
    return ", ".join(p for p in (_human(shot.camera.framing), _angle(shot), move) if p)


def _look_of(
    shot: ShotIR, entity: EntityRef, words: UnitWords, sheet: SheetWords | None = None
) -> str:
    """What the contract wants seen: "wearing yellow raincoat, bandage on the left hand"."""
    said = []
    for p in shot.contract.invariants:
        if p.subject != entity:
            continue
        if p.kind == "wears":
            if sheet is not None:  # it says it, head to toe
                continue
            said.append(f"wearing {words.thing(p.value)}")
        elif p.kind == "condition":
            said.append(condition_words(p.value))
        elif p.kind == "holds" and p.severity != "low":
            if sheet is not None and entity.entity_id in sheet.held_by:
                continue
            said.append(f"holding {words.thing(p.value)}")
    return ", ".join(said)


def _sides(shot: ShotIR, words: UnitWords) -> tuple[str, ...]:
    names = {p.entity.slug: words.name(p.entity) for p in shot.placements}
    return tuple(
        f"{names[p.subject.slug]} is to the left of {names[p.value]}"
        for p in shot.contract.pre
        if p.kind == "left_of" and p.subject.slug in names and p.value in names
    )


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
    env.filters.update(human=_human, seconds=_seconds)
    return env


def sketch_label(shot_id: str) -> str:
    """The label of a key image among the references of its clip."""
    return f"storyboard of {shot_id}"


def view_label(shot_id: str) -> str:
    """The label of what the camera of a shot sees of the stage."""
    return f"stage view of {shot_id}"


def timeline(
    unit: GenerationUnitIR,
    words: UnitWords | None = None,
    refs: ResolvedReferences | None = None,
) -> list[TimedShot]:
    """The shots with their times. What somebody looks like is said at the first shot they
    are in, then only when it changes (the rain has wet them, the bandage is off)."""
    words = words or UnitWords()
    sketches = {} if refs is None else {r.item.label: refs.tag(r) for r in refs.items}
    out: list[TimedShot] = []
    start, known = 0.0, dict[UUID, str]()
    for shot in unit.shots:
        looks = []
        seen = {p.entity.entity_id for p in shot.placements}
        heard = [line.speaker.entity_id for line in shot.dialogue]
        sheet = None if words.sheet is None else sheet_words(words.sheet, shot, words.name)
        for ref in dict.fromkeys(p.entity for p in shot.placements):
            look = _look_of(shot, ref, words, sheet)
            if known.get(ref.entity_id, "") != look:
                looks.append(f"{words.name(ref)}: {look or 'back to their usual look'}")
            known[ref.entity_id] = look
        end, done = start + shot.duration_s, None
        if words.settle_s is not None and shot is unit.shots[-1]:
            # A model makes whole seconds, and its shortest clip at least: what is left after the
            # shot is the margin of the edit, not more of the action.
            whole = max(float(unit.duration_s), end)
            done = None if words.carries_on else min(end, max(start, whole - words.settle_s))
            end = whole
        out.append(
            TimedShot(
                shot=shot,
                start_s=start,
                end_s=end,
                done_s=done,
                angle=_angle(shot),
                looks=tuple(looks),
                sketch=sketches.get(sketch_label(shot.shot_id), ""),
                view=sketches.get(view_label(shot.shot_id), ""),
                sides=_sides(shot, words),
                speaks=any(eid in seen for eid in heard),
                listens=any((seen & words.people) - {eid} for eid in heard),
                sheet=sheet,
            )
        )
        start += shot.duration_s
    return out


def companion_words(companions: Sequence[tuple[str, Sequence[str], bool]]) -> str:
    """What the frames already drawn are for: their tag, who wears the same clothes there, and
    whether it is the same place."""
    template = _environment().get_template("companions.j2")
    return " ".join(template.render(companions=companions).split())


def render_prompt(
    dialect: str,
    unit: GenerationUnitIR,
    refs: ResolvedReferences,
    words: UnitWords | None = None,
) -> str:
    words = words or UnitWords()
    try:
        template = _environment().get_template(f"{dialect}.j2")
    except TemplateNotFound:
        raise ConfigError(f"unknown prompt dialect {dialect!r}") from None
    text = template.render(unit=unit, refs=refs, words=words, timeline=timeline(unit, words, refs))
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)
