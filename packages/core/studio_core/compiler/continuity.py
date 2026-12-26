"""`lower_sheet`: the continuity sheet of an episode (ADR 0023; ticket ST-44).

Claude writes it once, from the script, the shot list and the approved images, before anything
is drawn. This pass refuses a sheet with a hole or with a change nobody explains, and says to the
creator what no image shows yet. It is pure: the call itself is `agents/production.py`.

    a look belongs to a person, and has the same words in every shot
    what the canon says somebody wears is what they wear
    a look changes on screen, between two scenes, or because the script says so: never by itself
"""

from __future__ import annotations

import uuid
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from pydantic import BaseModel, ConfigDict, Field

from studio_core.compiler.lowering import CastEntry
from studio_core.config import ContinuityConfig
from studio_core.ir.base import EntityRef
from studio_core.ir.continuity import (
    Change,
    ContinuityNote,
    ContinuitySheet,
    ContinuityTopic,
    Hands,
    Look,
    NoteVerdict,
    RoomPlan,
    ShotSheet,
)
from studio_core.ir.shot import Severity, ShotIR

PERSONS = ("character", "creature")
USUAL, MISSING = "usual", "missing"  # what `LookDraft.outfit` says when it is no outfit


# ---------------------------------------------------------------- the answer
class _Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LookDraft(_Answer):
    id: str = Field(description="A short name of your own, reused by every shot it is in")
    who: str
    name: str
    outfit: str = Field(description="The slug of an approved outfit, `usual` or `missing`")
    clothes: str
    shoes: str
    hair: str
    jewellery: str


class RoomDraft(_Answer):
    place: str
    layout: str


class HandsDraft(_Answer):
    who: str
    opens: str
    ends: str


class ShotSheetDraft(_Answer):
    shot: str
    looks: list[str]
    hands: list[HandsDraft]
    things: str
    light: str
    behind: str
    action: str
    change: Change
    why: str


class Concern(_Answer):
    """Something that does not follow, as Claude says it."""

    topic: ContinuityTopic
    verdict: NoteVerdict
    severity: Severity
    shots: list[str]
    said: str
    fix: str


class Found(Concern):
    """The same, said of images: one of them is wrong."""

    redo: str = Field(description="The shot to draw or film again; empty: none of them")


class SheetDraft(_Answer):
    looks: list[LookDraft]
    rooms: list[RoomDraft]
    shots: list[ShotSheetDraft]
    problems: list[Concern]


class SheetInvalid(ValueError):
    def __init__(self, errors: Sequence[str]) -> None:
        super().__init__("; ".join(errors))
        self.errors = list(errors)


# ---------------------------------------------------------------- what it is checked against
@dataclass(frozen=True)
class Wardrobe:
    """What somebody may be seen in: the outfits with approved images, by slug, and their names."""

    entry: CastEntry
    outfits: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Written:
    """A sheet, and what Claude says the script contradicts by itself."""

    sheet: ContinuitySheet
    notes: list[ContinuityNote]


def note(
    topic: ContinuityTopic,
    shots: Sequence[str],
    said: str,
    *,
    severity: Severity = "high",
    verdict: NoteVerdict = "contradiction",
    fix: str = "",
    entity: EntityRef | None = None,
    look_id: str | None = None,
    at_s: float | None = None,
    redo: str | None = None,
    note_id: str = "",
) -> ContinuityNote:
    """`note_id`: for what is worked out again at each reading, always the same."""
    return ContinuityNote(
        note_id=note_id or uuid.uuid4().hex[:12],
        topic=topic,
        verdict=verdict,
        severity=severity,
        shots=list(shots),
        redo=redo or None,
        said=" ".join(said.split()),
        fix=" ".join(fix.split()),
        entity=entity,
        look_id=look_id,
        at_s=at_s,
    )


def people_of(shot: ShotIR, wardrobes: Mapping[str, Wardrobe]) -> list[str]:
    """The slugs of who is on screen, each once."""
    slugs = dict.fromkeys(p.entity.slug for p in shot.placements)
    return [s for s in slugs if s in wardrobes]


def concerns_wrong(concerns: Sequence[Concern], shots: Sequence[str]) -> list[str]:
    """What is wrong with the problems an answer lists: sent back to the model."""
    errors = []
    for n, c in enumerate(concerns, start=1):
        if unknown := [s for s in c.shots if s not in shots]:
            errors.append(f"problem {n}: unknown shot(s) {', '.join(unknown)}")
        if not c.shots:
            errors.append(f"problem {n}: name the shots it is about")
        if not c.said.strip():
            errors.append(f"problem {n}: say what is wrong")
        if isinstance(c, Found) and c.redo and c.redo not in c.shots:
            errors.append(f"problem {n}: `redo` is one of its own shots, or empty")
    return errors


def said_by(concerns: Sequence[Concern], order: Sequence[str]) -> list[ContinuityNote]:
    """The same as notes, their shots in the order of the film."""
    return [
        note(
            c.topic,
            sorted(dict.fromkeys(c.shots), key=order.index),
            c.said,
            severity=c.severity,
            verdict=c.verdict,
            fix=c.fix,
            redo=c.redo if isinstance(c, Found) else None,
        )
        for c in concerns
    ]


# ---------------------------------------------------------------- the pass
def lower_sheet(
    draft: SheetDraft,
    shots: Sequence[ShotIR],
    wardrobes: Mapping[str, Wardrobe],
    places: Mapping[str, CastEntry],
    canon: Mapping[tuple[str, str], str],
) -> Written:
    """The sheet of these shots. `canon`: what the ledger says somebody wears, by shot and slug.
    Raises SheetInvalid with every error, to send back."""
    order = [s.shot_id for s in shots]
    looks = {look.id.strip(): look for look in draft.looks}
    lines = {line.shot: line for line in draft.shots}
    errors = _looks_wrong(draft, wardrobes)
    if [line.shot for line in draft.shots] != order:
        errors.append(f"shots: one line per shot, in this order: {', '.join(order)}")
    rooms = {r.place: r for r in draft.rooms if r.layout.strip()}
    for slug in dict.fromkeys(s.location.slug for s in shots):
        if slug not in rooms:
            errors.append(f"rooms: say where the furniture of {slug} stands")
    before: ShotIR | None = None
    worn: dict[str, str] = {}  # the look each person had last
    for shot in shots:
        line = lines.get(shot.shot_id)
        if line is None:
            continue
        errors += _line_wrong(shot, line, looks, wardrobes, canon)
        changed = []
        for look_id in line.looks:
            look = looks.get(look_id)
            if look is None:
                continue
            if worn.get(look.who, look_id) != look_id:
                changed.append(look.who)
            worn[look.who] = look_id
        if changed:
            errors += _change_wrong(shot, before, line, changed)
        before = shot
    errors += concerns_wrong(draft.problems, order)
    if errors:
        raise SheetInvalid(errors)

    used = {i for line in draft.shots for i in line.looks}
    sheet = ContinuitySheet(
        looks=[_look(look, wardrobes) for look in draft.looks if look.id.strip() in used],
        rooms=[
            RoomPlan(place=places[slug].ref, layout=" ".join(room.layout.split()))
            for slug, room in rooms.items()
            if slug in places
        ],
        shots=[_line(line, wardrobes) for line in draft.shots],
    )
    return Written(sheet, said_by(draft.problems, order))


def _looks_wrong(draft: SheetDraft, wardrobes: Mapping[str, Wardrobe]) -> list[str]:
    errors = []
    twice = [i for i, n in Counter(look.id.strip() for look in draft.looks).items() if n > 1]
    errors += [f"look {i}: two looks have this id" for i in twice]
    for look in draft.looks:
        known = wardrobes.get(look.who)
        if known is None:
            errors.append(f"look {look.id}: {look.who!r} is not a character you were given")
            continue
        if look.outfit not in (USUAL, MISSING, *known.outfits):
            offered = ", ".join([USUAL, *known.outfits])
            errors.append(
                f"look {look.id}: {look.who} has approved images in {offered}; for any other "
                f"clothes, outfit is `{MISSING}`"
            )
        if not look.clothes.strip():
            errors.append(f"look {look.id}: describe every garment")
    return errors


def _line_wrong(
    shot: ShotIR,
    line: ShotSheetDraft,
    looks: Mapping[str, LookDraft],
    wardrobes: Mapping[str, Wardrobe],
    canon: Mapping[tuple[str, str], str],
) -> list[str]:
    at = f"shot {shot.shot_id}"
    errors = [
        f"{at}: look {i!r} is not in your list of looks" for i in line.looks if i not in looks
    ]
    dressed = Counter(looks[i].who for i in line.looks if i in looks)
    for slug in people_of(shot, wardrobes):
        if dressed[slug] != 1:
            errors.append(f"{at}: give exactly one look to {slug}")
            continue
        look = next(looks[i] for i in line.looks if i in looks and looks[i].who == slug)
        told = canon.get((shot.shot_id, slug))
        if told in wardrobes[slug].outfits and look.outfit != told and not line.why.strip():
            errors.append(
                f"{at}: the canon says {slug} wears {told} here: use that outfit, or say in `why` "
                "what in the story has them dressed otherwise"
            )
    errors += [f"{at}: {h.who!r} is not a character" for h in line.hands if h.who not in wardrobes]
    for what, words in (("light", line.light), ("behind", line.behind), ("action", line.action)):
        if not words.strip():
            errors.append(f"{at}: say its {what}")
    return errors


def _change_wrong(
    shot: ShotIR, before: ShotIR | None, line: ShotSheetDraft, changed: Sequence[str]
) -> list[str]:
    at, who = f"shot {shot.shot_id}", " and ".join(dict.fromkeys(changed))
    if line.change == "none" or not line.why.strip():
        return [
            f"{at}: {who} changed look since they were last seen: keep the look they had, or say "
            "in `change` and `why` how it changed"
        ]
    same_scene = before is not None and before.time.scene == shot.time.scene
    if line.change == "ellipsis" and same_scene:
        return [
            f"{at}: no time passes inside a scene: {who} keep the look they had, unless a shot "
            "shows the change"
        ]
    return []


def _look(draft: LookDraft, wardrobes: Mapping[str, Wardrobe]) -> Look:
    def words(text: str) -> str:
        return " ".join(text.split()).rstrip(".")

    return Look(
        look_id=draft.id.strip(),
        entity=wardrobes[draft.who].entry.ref,
        name=words(draft.name) or draft.id.strip(),
        outfit=None if draft.outfit in (USUAL, MISSING) else draft.outfit,
        pictured=draft.outfit != MISSING,
        clothes=words(draft.clothes),
        shoes=words(draft.shoes),
        hair=words(draft.hair),
        jewellery=words(draft.jewellery),
    )


def _line(draft: ShotSheetDraft, wardrobes: Mapping[str, Wardrobe]) -> ShotSheet:
    def words(text: str) -> str:
        return " ".join(text.split())

    return ShotSheet(
        shot_id=draft.shot,
        looks=list(dict.fromkeys(draft.looks)),
        hands=[
            Hands(entity=wardrobes[h.who].entry.ref, opens=words(h.opens), ends=words(h.ends))
            for h in draft.hands
        ],
        things=words(draft.things),
        light=words(draft.light),
        behind=words(draft.behind),
        action=words(draft.action),
        change=draft.change,
        why=words(draft.why),
    )


# ---------------------------------------------------------------- what the creator should know
def missing_outfits(sheet: ContinuitySheet) -> list[ContinuityNote]:
    """The clothes the story needs and no approved image shows: nothing is drawn before the
    creator has made them, or said that words are enough."""
    out = []
    for look in sheet.looks:
        worn = [s.shot_id for s in sheet.shots if look.look_id in s.looks]
        if look.pictured or not worn:
            continue
        out.append(
            note(
                "clothes",
                worn,
                f"Il manque une tenue : « {look.name} ». Aucune image validée ne la montre, "
                "chaque plan l’inventerait à sa façon.",
                entity=look.entity,
                look_id=look.look_id,
                note_id=f"outfit.{look.look_id}",
            )
        )
    return out


_MOVES = {
    "push_in": "avancent vers le sujet",
    "pull_out": "reculent",
    "pan_left": "tournent vers la gauche",
    "pan_right": "tournent vers la droite",
    "tilt_up": "montent le regard",
    "tilt_down": "baissent le regard",
    "handheld": "sont à l’épaule",
    "orbit": "tournent autour du sujet",
}


def same_moves(shots: Sequence[ShotIR], config: ContinuityConfig) -> list[ContinuityNote]:
    """The same camera move again and again: said before the clips are paid for."""
    if len(shots) < config.moves.least_shots:
        return []
    out = []
    for move, count in Counter(s.camera.move for s in shots if s.camera.move != "static").items():
        if count / len(shots) <= config.moves.same_at_most:
            continue
        words = _MOVES.get(str(move), "ont le même mouvement de caméra")
        out.append(
            note(
                "rhythm",
                [s.shot_id for s in shots if s.camera.move == move],
                f"{count} plans sur {len(shots)} {words} : l’épisode paraîtra monotone.",
                severity="medium",
                note_id=f"moves.{move}",
            )
        )
    return out


__all__ = [
    "MISSING",
    "PERSONS",
    "USUAL",
    "Concern",
    "Found",
    "HandsDraft",
    "LookDraft",
    "RoomDraft",
    "SheetDraft",
    "SheetInvalid",
    "ShotSheetDraft",
    "Wardrobe",
    "Written",
    "concerns_wrong",
    "lower_sheet",
    "missing_outfits",
    "note",
    "people_of",
    "said_by",
    "same_moves",
]
