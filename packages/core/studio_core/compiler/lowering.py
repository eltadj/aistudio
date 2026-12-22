"""`lower_story`: an approved StoryIR and its shot list become ShotIRs (docs/plan.md 11;
ticket M4-01).

The cinematographer (agents/cinematographer.py) imagines the shots: which beat, which frame,
who does what, which lines are said. This pass, pure and deterministic, makes them the
episode's: the ids, the story time, the dialogue copied word for word from the script, and
lengths that add up to the target. A shot list that leaves a beat or a line out is refused
with the sentences the agent needs to fix it.
"""

from __future__ import annotations

import math
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict

from studio_core.config import ShotsConfig
from studio_core.errors import InvalidInput
from studio_core.ir.base import EntityRef, StoryTime
from studio_core.ir.shot import CameraSpec, Framing, Placement, ShotIR
from studio_core.ir.story import BeatIR, DialogueLine, SceneIR, StoryIR

CameraMove = Literal[
    "static",
    "push_in",
    "pull_out",
    "pan_left",
    "pan_right",
    "tilt_up",
    "tilt_down",
    "handheld",
    "orbit",
]


SHOT_MAX_S = 30  # the longest ShotIR


# ------------------------------------------------------------------ what the agent answers
class _Answer(BaseModel):
    """Closed objects without bounds, as structured outputs take them: this pass checks."""

    model_config = ConfigDict(extra="forbid")


class PlacementDraft(_Answer):
    entity: str  # slug
    mark: str | None
    facing: Literal["camera", "left", "right", "away", "other"]
    action: str


class ShotDraft(_Answer):
    beat_id: str
    duration_s: float
    framing: Framing
    yaw_deg: int
    pitch_deg: int
    lens_mm: int
    move: CameraMove
    placements: list[PlacementDraft]
    line_ids: list[str]
    description: str
    intent: str
    continuous_with_previous: bool


class ShotListDraft(_Answer):
    shots: list[ShotDraft]


@dataclass(frozen=True, slots=True)
class CastEntry:
    """An entity of the canon the shots may show."""

    ref: EntityRef
    kind: str
    name: str
    description: str = ""


class ShotListInvalid(ValueError):
    """The shot list does not cover the script, or names what is not in it."""

    def __init__(self, errors: Sequence[str]) -> None:
        super().__init__("; ".join(errors))
        self.errors = list(errors)


# ------------------------------------------------------------------ the script, in order
@dataclass(frozen=True, slots=True)
class PlacedBeat:
    scene: SceneIR
    beat: BeatIR
    scene_number: int  # from 1, as in StoryTime
    beat_number: int  # from 1, inside its scene


def beats_of(story: StoryIR) -> Iterator[PlacedBeat]:
    for s, scene in enumerate(story.scenes, start=1):
        for b, beat in enumerate(scene.beats, start=1):
            yield PlacedBeat(scene, beat, s, b)


def speech_seconds(lines: Sequence[DialogueLine], config: ShotsConfig) -> float:
    """How long the lines take to say, a breath around each."""
    return sum(
        len(line.text.strip()) / config.speech_chars_per_s + config.speech_margin_s
        for line in lines
    )


def check_length(story: StoryIR, config: ShotsConfig) -> None:
    """Refuse a script whose dialogue cannot fit, before paying anybody to draw its shots."""
    lines = [line for placed in beats_of(story) for line in placed.beat.dialogue]
    for line in lines:
        if (seconds := speech_seconds([line], config)) > SHOT_MAX_S:
            raise InvalidInput(
                f"La réplique « {line.text.strip()[:60]}… » dure environ {math.ceil(seconds)} s, "
                f"et un plan {SHOT_MAX_S} s au plus : coupez-la en plusieurs répliques.",
                field="dialogue",
                line_id=line.line_id,
            )
    spoken = speech_seconds(lines, config)
    if spoken > story.target_seconds + config.tolerance_s:
        raise InvalidInput(
            f"Les répliques durent environ {math.ceil(spoken)} s, pour un épisode de "
            f"{story.target_seconds} s : raccourcissez-les ou allongez l’épisode.",
            field="target_seconds",
            spoken_s=math.ceil(spoken),
        )


# ------------------------------------------------------------------ lengths
def _steps(seconds: float, config: ShotsConfig, *, up: bool = False) -> int:
    ratio = seconds / config.step_s
    return math.ceil(ratio - 1e-9) if up else round(ratio)


def fit_durations(
    wanted: Sequence[float], spoken: Sequence[float], target_s: float, config: ShotsConfig
) -> list[float]:
    """Lengths close to the ones wanted, multiples of `step_s`, never shorter than what is
    said, whose sum is the target ± `tolerance_s`. The change is spread so that every shot
    keeps its share of the rhythm. Raises ShotListInvalid when no choice fits."""
    floor = [max(_steps(config.min_s, config), _steps(s, config, up=True)) for s in spoken]
    ceiling = [max(_steps(config.max_s, config), low) for low in floor]
    target, tolerance = _steps(target_s, config), config.tolerance_s / config.step_s
    if sum(floor) > target + tolerance:
        raise ShotListInvalid(
            [
                f"the shots cannot be shorter than {sum(floor) * config.step_s:g} s (what is said, "
                f"and {config.min_s:g} s per shot) for a target of {target_s:g} s: use fewer shots"
            ]
        )
    if sum(ceiling) < target - tolerance:
        raise ShotListInvalid(
            [
                f"{len(wanted)} shots of {config.max_s:g} s at most cannot fill {target_s:g} s: "
                "add shots"
            ]
        )
    lengths = [
        min(max(_steps(w, config), low), high)
        for w, low, high in zip(wanted, floor, ceiling, strict=True)
    ]
    if abs(sum(lengths) - target) <= tolerance:
        return [n * config.step_s for n in lengths]
    ideal = [max(w, config.step_s) / config.step_s for w in wanted]
    scale = target / sum(ideal)
    while (gap := target - sum(lengths)) != 0:
        step = 1 if gap > 0 else -1
        movable = [
            i for i, n in enumerate(lengths) if (n < ceiling[i] if step > 0 else n > floor[i])
        ]
        if not movable:
            break  # within the tolerance: checked above
        # The shot furthest from its share of the target moves first; ties go to the first.
        lengths[max(movable, key=lambda i: (step * (ideal[i] * scale - lengths[i]), -i))] += step
    return [n * config.step_s for n in lengths]


# ------------------------------------------------------------------ the pass
def lower_story(
    story: StoryIR,
    draft: ShotListDraft,
    known: Mapping[str, CastEntry],
    config: ShotsConfig,
) -> list[ShotIR]:
    """The ShotIRs of an episode. `known` maps the slugs a shot may place to their entity."""
    beats = list(beats_of(story))
    order = {placed.beat.beat_id: n for n, placed in enumerate(beats)}
    errors = _coverage(beats, order, draft)
    for number, shot in enumerate(draft.shots, start=1):
        if shot.beat_id in order:
            errors += _placing(number, shot, beats[order[shot.beat_id]].beat, known)
        if not shot.description.strip():
            errors.append(f"shot {number}: describe the visible action")
        if (seconds := speech_seconds(_said(shot, beats, order), config)) > SHOT_MAX_S:
            errors.append(
                f"shot {number}: its lines take {seconds:.0f} s to say, a shot lasts "
                f"{SHOT_MAX_S} s at most: share them between shots"
            )
    if errors:
        raise ShotListInvalid(errors)

    lines = {line.line_id: line for placed in beats for line in placed.beat.dialogue}
    said = [[lines[i] for i in shot.line_ids] for shot in draft.shots]
    lengths = fit_durations(
        [s.duration_s for s in draft.shots],
        [speech_seconds(s, config) for s in said],
        story.target_seconds,
        config,
    )
    shots: list[ShotIR] = []
    for number, (shot, dialogue, length) in enumerate(
        zip(draft.shots, said, lengths, strict=True), start=1
    ):
        placed = beats[order[shot.beat_id]]
        previous = shots[-1] if shots else None
        shots.append(
            ShotIR(
                shot_id=shot_key(story.episode_number, number),
                time=StoryTime(
                    episode=story.episode_number,
                    scene=placed.scene_number,
                    beat=placed.beat_number,
                    shot=number,
                ),
                duration_s=length,
                camera=CameraSpec(
                    framing=shot.framing,
                    yaw_deg=normalise_yaw(shot.yaw_deg),
                    pitch_deg=max(-90, min(90, shot.pitch_deg)),
                    lens_mm=max(8, min(200, shot.lens_mm)),
                    move=shot.move,
                ),
                location=placed.beat.location,
                placements=[
                    Placement(
                        entity=known[p.entity].ref,
                        mark=(p.mark or "").strip() or None,
                        facing=p.facing,
                        action=p.action.strip().rstrip("."),
                    )
                    for p in shot.placements
                ],
                dialogue=dialogue,
                description=shot.description.strip(),
                intent=shot.intent.strip(),
                # A shot carries on from the one before only in the same place and scene.
                continuous_with_previous=shot.continuous_with_previous
                and previous is not None
                and previous.location == placed.beat.location
                and previous.time.scene == placed.scene_number,
            )
        )
    return shots


def _said(
    shot: ShotDraft, beats: Sequence[PlacedBeat], order: Mapping[str, int]
) -> list[DialogueLine]:
    if shot.beat_id not in order:
        return []
    return [i for i in beats[order[shot.beat_id]].beat.dialogue if i.line_id in shot.line_ids]


def shot_key(episode: int, number: int) -> str:
    return f"ep{episode}.sh{number:02d}"


def normalise_yaw(yaw: float) -> float:
    """An angle in ]-180, 180], as `capsule_items.view_yaw`."""
    turned = yaw % 360
    return turned - 360 if turned > 180 else turned


def _coverage(
    beats: Sequence[PlacedBeat], order: Mapping[str, int], draft: ShotListDraft
) -> list[str]:
    """Every beat shown, in order; every line said once, in its beat, in the script's order."""
    if not draft.shots:
        return ["shots: the list is empty"]
    errors = []
    for number, shot in enumerate(draft.shots, start=1):
        if shot.beat_id not in order:
            errors.append(f"shot {number}: beat {shot.beat_id!r} is not in the script")
    positions = [order[s.beat_id] for s in draft.shots if s.beat_id in order]
    if positions != sorted(positions):
        errors.append("shots: follow the order of the beats of the script")
    for n, placed in enumerate(beats):
        beat = placed.beat
        if n not in positions:
            errors.append(f"beat {beat.beat_id}: no shot shows it")
            continue
        script = [line.line_id for line in beat.dialogue]
        said = [i for s in draft.shots if s.beat_id == beat.beat_id for i in s.line_ids]
        if said == script:
            continue
        for line_id in script:
            if said.count(line_id) != 1:
                errors.append(
                    f"beat {beat.beat_id}: line {line_id} must be said in exactly one of its "
                    f"shots, found {said.count(line_id)}"
                )
        for line_id in dict.fromkeys(said):
            if line_id not in script:
                errors.append(f"beat {beat.beat_id}: line {line_id!r} is not one of its lines")
        if sorted(said) == sorted(script):
            errors.append(f"beat {beat.beat_id}: say its lines in the order of the script")
    return errors


def _placing(
    number: int, shot: ShotDraft, beat: BeatIR, known: Mapping[str, CastEntry]
) -> list[str]:
    errors = []
    cast = {ref.entity_id for ref in beat.cast} | {line.speaker.entity_id for line in beat.dialogue}
    slugs = [p.entity for p in shot.placements]
    for slug in dict.fromkeys(slugs):
        entry = known.get(slug)
        if entry is None:
            errors.append(f"shot {number}: {slug!r} is not an entity you were given")
        elif entry.kind == "location":
            errors.append(f"shot {number}: {slug} is a place: the shot is already set there")
        elif entry.kind in ("character", "creature") and entry.ref.entity_id not in cast:
            errors.append(f"shot {number}: {slug} is not in the cast of beat {beat.beat_id}")
        if slugs.count(slug) > 1:
            errors.append(f"shot {number}: {slug} is placed twice")
    return errors


__all__ = [
    "CastEntry",
    "PlacedBeat",
    "PlacementDraft",
    "ShotDraft",
    "ShotListDraft",
    "ShotListInvalid",
    "beats_of",
    "check_length",
    "fit_durations",
    "lower_story",
    "normalise_yaw",
    "shot_key",
    "speech_seconds",
]
