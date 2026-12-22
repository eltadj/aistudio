"""Readable text of what is linted: change set ops, story scripts and shots."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from uuid import UUID

from studio_core.ir.shot import ShotIR
from studio_core.ir.story import StoryIR
from studio_core.ledger.events import (
    AnomalyRecorded,
    ConditionChanged,
    CoreAttributeSet,
    EmotionSet,
    EntityCreated,
    EventOp,
    FactDeclared,
    KnowledgeGained,
    Moved,
    OutfitChanged,
    PropTransferred,
    PropTransformed,
    RelationshipChanged,
    Retcon,
    SurfaceAttributeSet,
    ThreadOpened,
    ThreadPaidOff,
)

Namer = Callable[[UUID | None], str]


def render_op(op: EventOp, name: Namer) -> str:
    ev, who = op.event, name(op.subject_id)
    match ev:
        case EntityCreated():
            return f"New {ev.kind} {ev.name}. {ev.description_short}".strip()
        case CoreAttributeSet() | SurfaceAttributeSet():
            return f"{who}: {ev.attr} = {ev.value}"
        case OutfitChanged():
            return f"{who} wears {ev.outfit_slug}"
        case ConditionChanged():
            where = " ".join(p for p in (ev.side if ev.side != "none" else "", ev.body_part) if p)
            state = "gains" if ev.active else "loses"
            return f"{who} {state} {ev.condition}" + (f" on the {where}" if where else "")
        case Moved():
            mark = f" (mark {ev.mark})" if ev.mark else ""
            return f"{who} goes to {name(ev.location_id)}{mark}"
        case PropTransferred():
            return f"{name(ev.prop_id)} goes from {name(ev.from_ref)} to {name(ev.to_ref)}"
        case PropTransformed():
            return f"{name(ev.prop_id)} becomes {ev.into_slug}: {ev.description}"
        case FactDeclared():
            return ev.statement if ev.truth else f"(false) {ev.statement}"
        case KnowledgeGained():
            verb = "believes" if ev.belief else "disbelieves"
            return f"{name(ev.character_id)} {verb} {ev.fact_id}"
        case RelationshipChanged():
            return f"{name(ev.a)} → {name(ev.b)}: {ev.kind} {ev.value:+.1f}"
        case EmotionSet():
            return f"{name(ev.character_id)} feels {ev.label}"
        case ThreadOpened():
            return ev.setup
        case ThreadPaidOff():
            return ev.payoff
        case AnomalyRecorded():
            return f"Assumed exception to {ev.rule_id}: {ev.description}"
        case Retcon():
            return f"Retcon: {ev.reason}"
        case _:
            return ev.type


def op_segments(ops: Sequence[EventOp], name: Namer) -> list[tuple[int | None, str]]:
    return [(i, render_op(op, name)) for i, op in enumerate(ops)]


def render_story(story: StoryIR) -> str:
    lines = [f"Episode {story.episode_number}: {story.title}", story.logline]
    for scene in story.scenes:
        lines.append(f"[{scene.scene_id}] {scene.location.slug}, {scene.time_of_day}")
        for beat in scene.beats:
            lines.append(f"  ({beat.beat_id}) {beat.summary}")
            for line in beat.dialogue:
                delivery = f" ({line.delivery})" if line.delivery else ""
                lines.append(f"    {line.speaker.slug.upper()}{delivery}: {line.text}")
    return "\n".join(lines)


def render_shot(shot: ShotIR) -> str:
    """What a shot shows and says, as the lint reads it."""
    lines = [f"[{shot.shot_id}] {shot.location.slug}: {shot.description}"]
    lines += [f"  {p.entity.slug} {p.action}" for p in shot.placements if p.action]
    lines += [f"  {line.speaker.slug.upper()}: {line.text}" for line in shot.dialogue]
    return "\n".join(lines)


def shot_entity_ids(shot: ShotIR) -> frozenset[UUID]:
    return frozenset(
        {shot.location.entity_id}
        | {p.entity.entity_id for p in shot.placements}
        | {line.speaker.entity_id for line in shot.dialogue}
    )


def story_entity_ids(story: StoryIR) -> frozenset[UUID]:
    ids: set[UUID] = set()
    for scene in story.scenes:
        ids.add(scene.location.entity_id)
        for beat in scene.beats:
            ids.add(beat.location.entity_id)
            ids.update(c.entity_id for c in beat.cast)
            ids.update(line.speaker.entity_id for line in beat.dialogue)
    return frozenset(ids)
