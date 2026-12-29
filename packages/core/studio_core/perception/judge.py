"""What a person would check with their eyes, asked to a vision model (docs/plan.md 15; M6-03).

The contract of each shot (`compiler/contracts.py`) becomes questions, all worded so that « yes »
means the clip is right. Claude answers them all at once on a few images of the clip, next to
the official reference of everybody expected: a measure answers better where there is one
(`identity.py`, `dialogue.py`), and its questions are then left out.

What stays the same is asked too (ST-47): the line of the continuity sheet for each shot, what
exists from one image to the next, and the shots before and after, shown beside the references.

Pure module: the call itself is `agents/production.py`.
"""

from __future__ import annotations

from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from studio_core.compiler.companions import Beside
from studio_core.compiler.contracts import condition_words
from studio_core.ir.continuity import ContinuitySheet, Look
from studio_core.ir.qc import DefectCode
from studio_core.ir.shot import Predicate, Severity, ShotIR
from studio_core.perception.cuts import ShotWindow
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
class Neighbour:
    """The picture of the shot before or after a clip, among those shown with it."""

    beside: Beside
    picture: int  # its number among the references
    ends: bool = False  # the last image of that shot, not the one it opens on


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
    watched: list[str] = Field(
        description="One line per image of the clip, in order, before any answer: what each hand "
        "touches, what everybody wears down to the shoes, which objects and furniture are there "
        "and on which side"
    )
    answers: list[Answer]
    action_over: list[int] = Field(
        description="One number per shot, in order: the first image where the gesture the shot "
        "asks for is finished; the first image of the shot when no gesture has to finish; 0 when "
        "the last image of the shot still shows it under way"
    )


@dataclass(frozen=True)
class Judgement:
    """What Claude made of a clip: an answer to each question, and when each shot has said what
    it had to (TM-05), as image numbers."""

    answers: list[Answer]
    action_over: tuple[int, ...] = ()  # none: a clip judged before this was asked


def ends_of_action(
    judged: Judgement, windows: Sequence[ShotWindow], frames: Sequence[tuple[str, float]]
) -> dict[str, float]:
    """When the gesture of each shot is over, in seconds of the clip: the end of the shot when it
    is still going on there. A shot without a gesture to finish is left out. `frames`: the shot
    and the time of each image that was looked at."""
    found: dict[str, float] = {}
    for window, image in zip(windows, judged.action_over, strict=False):
        times = {n: at for n, (shot, at) in enumerate(frames, start=1) if shot == window.shot_id}
        if image == 0:
            found[window.shot_id] = window.end_s
        elif image in times and image != min(times):
            found[window.shot_id] = times[image]
    return found


# ---------------------------------------------------------------- the questions
_Asked = Iterator[tuple[DefectCode, str, Severity, UUID | None]]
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


def _dressed(name: str, look: Look, *topics: str) -> str:
    worn = [f"{t}: {_plain(w)}" for t, w in look.details.items() if t in topics]
    return f"{name} ({'; '.join(worn)})" if worn else ""


def _plain(words: str) -> str:
    return " ".join(words.split()).rstrip(" .;")


def _of_sheet(label: str, shot: ShotIR, sheet: ContinuitySheet, of: Mapping[str, Known]) -> _Asked:
    """What the sheet says of a shot, one question for each thing a viewer would see change."""
    line = sheet.shot(shot.shot_id)
    if line is None:
        return
    after = sheet.shots[sheet.shots.index(line) + 1 :][:1]
    changes = bool(after) and after[0].change == "shown"  # they are seen changing, here
    until = "as the shot opens" if changes else "from its first image to its last"
    for look in sheet.worn(shot.shot_id):
        if (who := of.get(look.entity.slug)) is None:
            continue
        if worn := _dressed(who.name, look, "clothes", "shoes"):
            yield (
                DefectCode.OUTFIT_MISMATCH,
                f"{label}, {until}: is everything somebody wears the right one, feet included: "
                f"{worn}? What is out of the picture is not wrong.",
                "high",
                who.entity_id,
            )
        if worn := _dressed(who.name, look, "hair", "jewellery"):
            yield (
                DefectCode.OUTFIT_MISMATCH,
                f"{label}, {until}: same hair and same jewellery, on the same side: {worn}? A "
                "mirror reverses the sides; what is out of the picture is not wrong.",
                "medium",
                who.entity_id,
            )
    for hands in line.hands:
        if (who := of.get(hands.entity.slug)) is None:
            continue
        held = [f"on the first image, {_plain(hands.opens)}"] if hands.opens else []
        held += [f"on the last one, {_plain(hands.ends)}"] if hands.ends else []
        if held:
            yield (
                DefectCode.CONTINUITY_BREAK,
                f"{label}: do {who.name}'s hands hold and touch what they should: "
                f"{'; '.join(held)}?",
                "high",
                who.entity_id,
            )
    if line.things:
        yield (
            DefectCode.CONTINUITY_BREAK,
            f"{label}: are these objects there, in this state, as long as no gesture changes "
            f"them: {_plain(line.things)}?",
            "high",
            None,
        )
    if line.behind:
        yield (
            DefectCode.CONTINUITY_BREAK,
            f"{label}: is the furniture where this camera should see it: {_plain(line.behind)}? "
            "What is hidden or out of the picture is not wrong.",
            "high",
            shot.location.entity_id,
        )
    if line.light:
        yield (
            DefectCode.CONTINUITY_BREAK,
            f"{label}: is it this light, the same all along: {_plain(line.light)}?",
            "medium",
            None,
        )
    if line.action:
        yield (
            DefectCode.CONTINUITY_BREAK,
            f"{label}: does the gesture go in this order: {_plain(line.action)}? Look at the "
            "images in the middle: each hand is on the very part it pulls, turns or holds, and "
            "nothing closes that should open.",
            "high",
            None,
        )


def _of_neighbour(n: Neighbour, first: str, last: str, of: Mapping[str, Known]) -> str:
    before = n.beside.when == "before"
    names = [of[p.slug].name for p in n.beside.people if p.slug in of]
    kept = []
    if names:
        kept.append(
            f"the same {' and '.join(names)} (face, hair, clothes with their fastenings, shoes, "
            "jewellery on the same side)"
        )
    if n.beside.place:
        kept.append(
            "the same place (each piece of furniture with its shape and colour, against the same "
            "wall, seen from wherever the camera now stands)"
        )
    if n.beside.at_once:
        kept.append("the same light, and the same things in the same hands")
    other = "ends on" if n.ends else "opens on"
    here = f"{first}, on its first image" if before else f"{last}, on its last image"
    return (
        f"{here}, next to picture {n.picture}, which the shot {n.beside.when} it {other}: is it "
        f"{'; '.join(kept)}? The framing and the pose may differ, and what one of them does not "
        "show is not wrong."
    )


def questions(
    shots: Sequence[ShotIR],
    known: Mapping[str, Known],
    *,
    compared: Collection[UUID],
    style: str = "",
    measured: Collection[DefectCode] = (),
    seen: Mapping[str, Sequence[Placed]] | None = None,
    sheet: ContinuitySheet | None = None,
    neighbours: Sequence[Neighbour] = (),
    at_most: int,
) -> list[Question]:
    """What to ask of a clip, the most serious first when there are too many. `compared`: the
    entities whose reference goes with the images. `measured`: what something else tells.
    `seen`: where the view of each shot puts everybody. `sheet`: what stays the same from shot to
    shot; it dresses everybody, whatever the canon says they usually wear."""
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
        dressed = {k.entity.entity_id for k in sheet.worn(shot.shot_id)} if sheet else set()
        for p in [*contract.pre, *contract.invariants, *contract.post]:
            code = OF_PREDICATE.get(p.kind)
            if code is None or p.subject.slug not in known or p.severity == "low":
                continue
            if p.kind == "wears" and p.subject.entity_id in dressed:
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
        if sheet is not None:
            for kind, text, severity, entity_id in _of_sheet(label, shot, sheet, known):
                ask(kind, text, severity, shot=shot, entity_id=entity_id)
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
                + (
                    "image, whatever they wear: same face (its shape, the size and colour of the "
                    "eyes, the age it looks), hair, build and proportions, from the first image "
                    "to the last?"
                    if sheet is not None
                    else "image: same face, hair, build, proportions and colours, from the first "
                    "image to the last?"
                ),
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
    ask(
        DefectCode.CONTINUITY_BREAK,
        "From each image to the next, does everything go on existing: nothing appears, vanishes, "
        "doubles, changes hands, side, colour or shape, or goes through something solid, unless "
        "a gesture shows it?",
        "high",
    )
    for one in neighbours:
        text = _of_neighbour(one, "Shot 1", f"Shot {len(shots)}", known)
        shot = shots[0] if one.beside.when == "before" else shots[-1]
        ask(DefectCode.CONTINUITY_BREAK, text, "high", shot=shot)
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


def problems(
    answer: JudgeAnswer, asked: Sequence[Question], images: int, shots: int = 1
) -> list[str]:
    """What is wrong with an answer: sent back to the model."""
    errors = []
    if len(answer.action_over) != shots:
        errors.append(f"`action_over`: one number per shot, {shots} in all")
    if any(not 0 <= n <= images for n in answer.action_over):
        errors.append(f"`action_over`: images go from 1 to {images}, 0 when it is not over")
    if len(answer.watched) < images:
        errors.append(f"`watched`: one line per image of the clip, {images} in all")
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


__all__ = [
    "OF_PREDICATE",
    "Answer",
    "JudgeAnswer",
    "Judgement",
    "Known",
    "Neighbour",
    "Question",
    "ends_of_action",
    "problems",
    "questions",
]
