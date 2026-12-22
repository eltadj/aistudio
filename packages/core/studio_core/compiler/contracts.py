"""`derive_contracts`: what the canon says each shot must show (docs/plan.md 11; ticket M4-02).

For every entity a shot places, the ledger at that moment of the story gives checkable
predicates: it is there, it wears its outfit, its visible conditions show (Mira's bandage on
her left hand), it holds what it holds, it says its lines. The quality control checks them on
the takes (M6), and the prompt says them (`compiler/dialects`).

The pass is pure and can run again: derived predicates (ids in `<shot>.auto.`) are computed
afresh, the ones a person or an agent added stay.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

from studio_core.ir.base import EntityRef
from studio_core.ir.shot import Predicate, PredicateKind, Severity, ShotContract, ShotIR
from studio_core.ledger.projections import ActiveCondition, WorldState

StateAt = Callable[[int], WorldState]  # the world at a story_pos


def condition_value(condition: ActiveCondition) -> str:
    """Reads bandage:left_hand, or wet: what the value of a `condition` predicate reads."""
    side = condition.side if condition.side not in ("", "none") else ""
    where = "_".join(p for p in (side, condition.body_part.replace(" ", "_")) if p)
    return f"{condition.condition}:{where}" if where else condition.condition


def condition_words(value: str) -> str:
    """The same in plain English: "bandage on the left hand"."""
    what, _, where = value.partition(":")
    words = what.replace("_", " ").replace("-", " ")
    return f"{words} on the {where.replace('_', ' ')}" if where else words


def _auto(shot: ShotIR) -> str:
    return f"{shot.shot_id}.auto."


def is_derived(shot: ShotIR, predicate: Predicate) -> bool:
    return predicate.predicate_id.startswith(_auto(shot))


def derive_contract(shot: ShotIR, world: WorldState) -> ShotContract:
    def add(
        subject: EntityRef, kind: PredicateKind, value: str = "", severity: Severity = "high"
    ) -> Predicate:
        key = f"{_auto(shot)}{subject.slug}.{kind}" + (f".{value}" if value else "")
        return Predicate(
            predicate_id=key, subject=subject, kind=kind, value=value, severity=severity
        )

    placed = {p.entity.entity_id: p.entity for p in shot.placements}
    invariants = []
    for ref in placed.values():
        state = world.entity(ref.entity_id)
        invariants.append(add(ref, "present"))
        if state.outfit:
            invariants.append(add(ref, "wears", state.outfit))
        invariants += [add(ref, "condition", condition_value(c)) for c in state.visible_conditions]
        for prop in sorted(
            (s for s in world.entities.values() if s.kind == "prop" and s.slug),
            key=lambda s: str(s.slug),
        ):
            if prop.holder_id == ref.entity_id:
                # Held but not placed in the shot: it may be in a pocket, out of the frame.
                seen: Severity = "high" if prop.entity_id in placed else "low"
                invariants.append(add(ref, "holds", str(prop.slug), seen))
    said = [
        Predicate(
            predicate_id=f"{_auto(shot)}{line.speaker.slug}.says.{line.line_id}",
            subject=line.speaker,
            kind="says",
            value=line.text,
            severity="high",
        )
        for line in shot.dialogue
    ]

    def kept(predicates: Sequence[Predicate]) -> list[Predicate]:
        return [p for p in predicates if not is_derived(shot, p)]

    old = shot.contract
    return ShotContract(
        pre=kept(old.pre),
        invariants=[*invariants, *kept(old.invariants)],
        post=[*said, *kept(old.post)],  # true once the shot is over
    )


def derive_contracts(shots: Sequence[ShotIR], states: StateAt) -> list[ShotIR]:
    """The shots with their contract read from the canon at each one's time."""
    return [
        shot.model_copy(update={"contract": derive_contract(shot, states(shot.time.pos))})
        for shot in shots
    ]


__all__ = [
    "StateAt",
    "condition_value",
    "condition_words",
    "derive_contract",
    "derive_contracts",
    "is_derived",
]
