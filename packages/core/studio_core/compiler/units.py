"""`group_units`: the shots generated together, in one clip (docs/plan.md 11; ticket M4-03).

A unit holds consecutive shots of one scene and one place, with at most one new face from a
shot to the next, no more shots than the configuration says and no longer than the model's
longest clip. It says one (ST-37, ADR 0022): each clip starts from the validated image of its
shot, which keeps faces and light steady better than a clip of several shots did.

An episode being worked on keeps its groups (`keep`): a line changed in shot 3 must not move
shot 9 into another clip, and a clip already filmed holds the shots it was filmed with, however
many. A group that no longer fits is grouped again, alone.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from uuid import UUID

from studio_core.config import UnitsConfig
from studio_core.errors import InvalidInput
from studio_core.ir.generation import Aspect, GenerationUnitIR
from studio_core.ir.shot import ShotIR
from studio_core.providers.base import DurationRange


def cast_of(shot: ShotIR) -> set[UUID]:
    """Everybody and everything a shot places or hears."""
    return {p.entity.entity_id for p in shot.placements} | {
        line.speaker.entity_id for line in shot.dialogue
    }


def unit_key(episode: int, index: int) -> str:
    """ep14.uA … ep14.uZ, ep14.uAA: the units of an episode, from 0."""
    letters = ""
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        letters = chr(ord("A") + rest) + letters
    return f"ep{episode}.u{letters}"


def clip_seconds(shots: Sequence[ShotIR], durations: DurationRange) -> int:
    """The whole seconds asked of the model for these shots: rounded up, its minimum at
    least. What is too long is cut at the edit."""
    return max(durations.min, math.ceil(sum(s.duration_s for s in shots) - 1e-6))


def fitted(unit: GenerationUnitIR, durations: DurationRange | None) -> GenerationUnitIR:
    """This clip, as long as the model that films it can make it."""
    if durations is None:  # pragma: no cover - checked when the registry loads
        return unit
    return unit.model_copy(update={"duration_s": clip_seconds(unit.shots, durations)})


def _together(current: Sequence[ShotIR], shot: ShotIR, durations: DurationRange, most: int) -> bool:
    """Whether `shot` can join the group `current`."""
    last = current[-1]
    seen = {i for s in current for i in cast_of(s)}
    return (
        shot.location == last.location
        and shot.time.scene == last.time.scene
        and len(cast_of(shot) - seen) <= 1
        and sum(s.duration_s for s in current) + shot.duration_s <= durations.max + 1e-6
        and len(current) < most
    )


def _group(shots: Sequence[ShotIR], durations: DurationRange, most: int) -> list[list[ShotIR]]:
    groups: list[list[ShotIR]] = []
    for shot in shots:
        if groups and _together(groups[-1], shot, durations, most):
            groups[-1].append(shot)
        else:
            groups.append([shot])
    return groups


def _still_fits(shots: Sequence[ShotIR], durations: DurationRange) -> bool:
    return len(_group(shots, durations, len(shots))) == 1


def group_units(
    shots: Sequence[ShotIR],
    durations: DurationRange,
    config: UnitsConfig,
    *,
    aspect: Aspect,
    keep: Sequence[Sequence[str]] = (),
) -> list[GenerationUnitIR]:
    """The units of an episode, its shots in order. `keep` are the groups it already has, as
    lists of shot ids: each one stays while its shots still go together."""
    if not shots:
        return []
    for shot in shots:
        if shot.duration_s > durations.max:
            raise InvalidInput(
                f"{shot.shot_id} dure {shot.duration_s:g} s, le modèle de vidéo fait des clips de "
                f"{durations.max} s au plus : coupez ce plan en deux.",
                field="duration_s",
                shot_id=shot.shot_id,
            )
    ids = [s.shot_id for s in shots]
    kept: dict[int, int] = {}  # first index -> length
    for group in keep:
        if not group or group[0] not in ids:
            continue
        start = ids.index(group[0])
        if ids[start : start + len(group)] == list(group) and _still_fits(
            shots[start : start + len(group)], durations
        ):
            kept[start] = len(group)

    groups: list[list[ShotIR]] = []
    at = 0
    while at < len(shots):
        if at in kept:
            groups.append(list(shots[at : at + kept[at]]))
            at += kept[at]
            continue
        end = next((i for i in sorted(kept) if i > at), len(shots))
        groups += _group(shots[at:end], durations, config.max_shots)
        at = end

    episode = shots[0].time.episode
    return [
        GenerationUnitIR(
            unit_id=unit_key(episode, n),
            shot_ids=[s.shot_id for s in group],
            duration_s=clip_seconds(group, durations),
            aspect=aspect,
            shots=group,
            previous_unit_id=unit_key(episode, n - 1)
            if n and group[0].continuous_with_previous
            else None,
        )
        for n, group in enumerate(groups)
    ]


__all__ = ["cast_of", "clip_seconds", "fitted", "group_units", "unit_key"]
