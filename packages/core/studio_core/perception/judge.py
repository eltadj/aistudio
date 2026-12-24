"""What a person would check with their eyes, asked to a vision model (docs/plan.md 15; M6-03).

The contract of each shot (`compiler/contracts.py`) becomes questions, all worded so that « yes »
means the clip is right. Claude answers them all at once on a few images of the clip, next to
the official reference of everybody expected: a measure answers better where there is one
(`identity.py`, `dialogue.py`), and its questions are then left out.

Pure module: the call itself is `agents/production.py`.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from studio_core.compiler.contracts import condition_words
from studio_core.ir.qc import DefectCode
from studio_core.ir.shot import Predicate, Severity, ShotIR
from studio_core.perception.places import side_of
from studio_core.stages.model import Placed

OF_PREDICATE: dict[str, DefectCode] = {
    "present": DefectCode.MISSING_ENTITY,
    "absent": DefectCode.EXTRA_ENTITY,
    "wears": DefectCode.OUTFIT_MISMATCH,
    "holds": DefectCode.PROP_WRONG,
    "condition": DefectCode.CONTRACT_VIOLATION,
    "expression": DefectCode.CONTRACT_VIOLATION,
    "at_mark": DefectCode.SPATIAL_MISMATCH,
    "left_of": DefectCode.SPATIAL_MISMATCH,
}


@dataclass(frozen=True)
class Known:
    """What the questions say of an entity."""

    entity_id: UUID
    slug: str
    name: str
    kind: str
    look: str = ""  # in one line


@dataclass(frozen=True)
class Question:
    number: int
    code: DefectCode
    text: str
    severity: Severity
    shot_id: str | None = None  # None: about the whole clip
    entity_id: UUID | None = None
    predicate_id: str | None = None


# ---------------------------------------------------------------- the answer
class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Answer(_Strict):
    question: int = Field(description="The number of the question")
    verdict: Literal["yes", "no", "cannot_tell"]
    confidence: float = Field(ge=0, le=1, description="How sure you are of this verdict")
    images: list[int] = Field(description="The numbers of the images that show the problem")
    seen: str = Field(description="What the images show, in one sentence; empty when yes")
    fix: str = Field(description="The one change that would repair it; empty when yes")


class JudgeAnswer(_Strict):
    answers: list[Answer]


# ---------------------------------------------------------------- the questions
_SIDES = {
    "left": "on the left side of the picture",
    "middle": "near the middle of the picture",
    "right": "on the right side of the picture",
}


def _of_predicate(
    p: Predicate, shot: str, of: Mapping[str, Known], x: float | None = None
) -> str | None:
    """`x`: where the view of the stage puts them, when the shot has one."""
    who = of[p.subject.slug]
    name = who.name
    thing = of.get(p.value)
    match p.kind:
        case "present":
            return f"{shot}: is {name} on screen at some moment?"
        case "absent":
            return f"{shot}: is {name} out of the picture, all along?"
        case "wears":
            worn = thing.name if thing else p.value.replace("-", " ").replace("_", " ")
            look = f" ({thing.look})" if thing and thing.look else ""
            return f"{shot}: when {name} is on screen, are they wearing {worn}{look}?"
        case "holds":
            held = thing.name if thing else p.value.replace("-", " ").replace("_", " ")
            look = f" ({thing.look})" if thing and thing.look else ""
            return f"{shot}: does {name} have {held}{look}, as it should look?"
        case "condition":
            state = condition_words(p.value)
            return f"{shot}: can this be seen on {name}, at the right place: {state}?"
        case "expression":
            return f"{shot}: does {name}'s face show {p.value.replace('_', ' ')}?"
        case "at_mark":
            where = p.value.replace("_", " ") if x is None else _SIDES[side_of(x)]
            return f"{shot}: does {name} stand {where}?"
        case "left_of":
            other = thing.name if thing else p.value
            return f"{shot}: is {name} to the left of {other}, as the viewer sees it?"
    return None  # says: heard, not seen


def questions(
    shots: Sequence[ShotIR],
    known: Mapping[str, Known],
    *,
    compared: Collection[UUID],
    style: str = "",
    measured: Collection[DefectCode] = (),
    seen: Mapping[str, Sequence[Placed]] | None = None,
    at_most: int,
) -> list[Question]:
    """What to ask of a clip, the most serious first when there are too many. `compared`: the
    entities whose reference goes with the images. `measured`: what something else tells.
    `seen`: where the view of each shot puts everybody."""
    asked: list[Question] = []

    def ask(
        code: DefectCode,
        text: str,
        severity: Severity,
        *,
        shot: ShotIR | None = None,
        entity_id: UUID | None = None,
        predicate_id: str | None = None,
    ) -> None:
        if code not in measured:
            shot_id = shot.shot_id if shot else None
            asked.append(Question(0, code, text, severity, shot_id, entity_id, predicate_id))

    people: dict[UUID, Known] = {}
    for n, shot in enumerate(shots, start=1):
        label = f"Shot {n}"
        contract = shot.contract
        at = {p.entity_id: p.x for p in (seen or {}).get(shot.shot_id, ())}
        opening = {p.predicate_id for p in contract.pre}
        for p in [*contract.pre, *contract.invariants, *contract.post]:
            code = OF_PREDICATE.get(p.kind)
            if code is None or p.subject.slug not in known or p.severity == "low":
                continue
            when = f"{label}, on its first image" if p.predicate_id in opening else label
            if text := _of_predicate(p, when, known, at.get(p.subject.entity_id)):
                ask(
                    code,
                    text,
                    p.severity,
                    shot=shot,
                    entity_id=p.subject.entity_id,
                    predicate_id=p.predicate_id,
                )
        for placement in shot.placements:
            if (who := known.get(placement.entity.slug)) and who.kind in ("character", "creature"):
                people[who.entity_id] = who
        if shot.intent.strip():
            ask(
                DefectCode.INTENT_MISMATCH,
                f"{label}: does it serve what the viewer must feel or understand: "
                f"{shot.intent.strip()}?",
                "medium",
                shot=shot,
            )
        place = known.get(shot.location.slug)
        if place is not None and place.entity_id in compared:
            ask(
                DefectCode.CONTRACT_VIOLATION,
                f"{label}: does it happen in {place.name}, the place of the reference image "
                "(same layout, materials and colours; another angle or light is fine)?",
                "medium",
                shot=shot,
                entity_id=place.entity_id,
            )
    for who in people.values():
        if who.entity_id in compared:
            ask(
                DefectCode.ID_DRIFT,
                f"Every time {who.name} is on screen, are they the {who.kind} of the reference "
                "image: same face, hair, build, proportions and colours, from the first image "
                "to the last?",
                "high",
                entity_id=who.entity_id,
            )
    if len(people) > 1:
        names = " and ".join(w.name for w in people.values())
        ask(
            DefectCode.ID_SWAP,
            f"Does each of {names} keep their own body, clothes and role in every shot, none "
            "having taken the looks of another?",
            "high",
        )
    if people:
        names = " and ".join(w.name for w in people.values())
        verb = "do" if len(people) > 1 else "does"
        ask(
            DefectCode.COMPOSITE_LOOK,
            f"From the first image to the last, {verb} {names} belong to the same picture as the "
            "set: drawn by the same hand (line, grain, detail), in the same light, standing in it, "
            "the set as sharp as they are? It is « no » when somebody looks cut out and pasted "
            "on, or in front of a blurred background.",
            "high",
        )
    ask(
        DefectCode.EXTRA_ENTITY,
        "Is there nobody on screen besides "
        + (", ".join(w.name for w in people.values()) or "the set")
        + " (a crowd in the distance is fine)?",
        "medium",
    )
    ask(
        DefectCode.ARTIFACT,
        "Are bodies, hands, faces and objects free of visible faults: extra or melted limbs, "
        "things that merge or change shape, garbled text?",
        "high",
    )
    if style.strip():
        ask(
            DefectCode.STYLE_DRIFT,
            f"Is the whole clip drawn in this one look: {' '.join(style.split())[:600]}?",
            "medium",
        )
    order = {"blocker": 0, "high": 1, "medium": 2, "low": 3}
    kept = sorted(range(len(asked)), key=lambda i: (order[asked[i].severity], i))[:at_most]
    return [
        Question(
            number,
            asked[i].code,
            asked[i].text,
            asked[i].severity,
            asked[i].shot_id,
            asked[i].entity_id,
            asked[i].predicate_id,
        )
        for number, i in enumerate(sorted(kept), start=1)
    ]


def problems(answer: JudgeAnswer, asked: Sequence[Question], images: int) -> list[str]:
    """What is wrong with an answer: sent back to the model."""
    errors = []
    numbers = [a.question for a in answer.answers]
    if missing := sorted({q.number for q in asked} - set(numbers)):
        errors.append(f"no answer to question(s) {', '.join(map(str, missing))}")
    if unknown := sorted(set(numbers) - {q.number for q in asked}):
        errors.append(f"unknown question(s) {', '.join(map(str, unknown))}")
    if len(numbers) != len(set(numbers)):
        errors.append("one answer per question")
    for a in answer.answers:
        if any(not 1 <= i <= images for i in a.images):
            errors.append(f"question {a.question}: images go from 1 to {images}")
        if a.verdict == "no" and not a.seen.strip():
            errors.append(f"question {a.question}: say what the images show")
    return errors


__all__ = ["OF_PREDICATE", "Answer", "JudgeAnswer", "Known", "Question", "problems", "questions"]
