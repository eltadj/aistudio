"""How well the studio sees what does not follow from shot to shot (ADR 0023; ticket ST-49).

`config/evals/continuity.yaml` holds small drawn films whose mistakes are known; a file of the same
shape, kept out of the repository, describes a real one by its video and its cuts. Each goes through
the eyes of production, and `mark` compares what was said with what is wrong:

    sheet   the script supervisor reading the shot list, before anything is drawn
    board   the storyboard, one image per shot, before anything is filmed
    clips   each clip with its line of the sheet and its neighbours
    film    the whole film, before it is published

The earlier a mistake is seen, the less it costs. Run by a person: it is paid
(`scripts/eval_continuity.py`). Pure module.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import groupby
from pathlib import Path
from typing import Literal
from uuid import NAMESPACE_URL, UUID, uuid5

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from studio_core.compiler.comparing import Moment
from studio_core.ir.base import EntityRef, StoryTime
from studio_core.ir.continuity import (
    Change,
    ContinuityNote,
    ContinuitySheet,
    ContinuityTopic,
    Look,
    RoomPlan,
    ShotSheet,
)
from studio_core.ir.qc import DefectCode
from studio_core.ir.shot import (
    CameraSpec,
    Framing,
    Placement,
    Predicate,
    ShotContract,
    ShotIR,
)
from studio_core.ir.story import BeatIR, DialogueLine, SceneIR, StoryIR
from studio_core.perception.cuts import ShotWindow, sample_times
from studio_core.perception.judge import Known

FILE = Path("evals") / "continuity.yaml"
Eye = Literal["sheet", "board", "clips", "film"]
EYES: tuple[Eye, ...] = ("sheet", "board", "clips", "film")  # in the order of an episode

# What a defect of a clip is about, in the words of a remark.
_REST: frozenset[ContinuityTopic] = frozenset(
    {"hands", "props", "room", "light", "action", "story", "drawing"}
)
OF_CODE: Mapping[DefectCode, frozenset[ContinuityTopic]] = {
    DefectCode.OUTFIT_MISMATCH: frozenset({"clothes", "shoes", "jewellery"}),
    DefectCode.ID_DRIFT: frozenset({"face", "hair"}),
    DefectCode.ID_SWAP: frozenset({"face", "hair"}),
    DefectCode.CONTRACT_VIOLATION: _REST,
    DefectCode.PROP_WRONG: frozenset({"props", "hands", "drawing"}),
    DefectCode.SPATIAL_MISMATCH: frozenset({"room"}),
    DefectCode.CONTINUITY_BREAK: _REST,
    DefectCode.ARTIFACT: frozenset({"drawing", "hands", "props", "action"}),
}


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Someone(_Strict):
    name: str
    kind: Literal["character", "creature"] = "character"
    look: str = ""
    image: str | None = None  # the official one


class Place(_Strict):
    name: str
    look: str = ""  # where its furniture is
    image: str | None = None


class Dress(_Strict):
    who: str
    clothes: str
    shoes: str = ""
    hair: str = ""
    jewellery: str = ""


class Said(_Strict):
    who: str
    text: str


class Plan(_Strict):
    """A shot."""

    says: str
    shows: list[str]
    framing: Framing = Framing.MWS
    scene: int = 1
    hour: Literal["dawn", "day", "dusk", "night"] = "day"
    seconds: float = 3
    images: list[str] = []  # the drawings, from its first instant to its last
    lines: list[Said] = []
    wears: list[str] = []
    change: Change = "none"
    why: str = ""


class Label(_Strict):
    """A mistake that is there, or something that only looks like one."""

    topics: list[ContinuityTopic] = Field(min_length=1)
    shots: list[int] = Field(min_length=1)
    what: str
    test: str = ""  # of the audit it comes from


class Film(_Strict):
    name: str
    story: str
    place: str
    shots: list[Plan] = Field(min_length=2)
    looks: dict[str, Dress] = {}  # with them the film has a continuity sheet
    video: str | None = None  # a real film: next to its description
    cuts: list[float] = []  # when each of its shots starts, then when the last one ends
    sound: list[str] = []  # what was measured of it
    wrong: list[Label] = []
    fine: list[Label] = []

    @model_validator(mode="after")
    def _whole(self) -> Film:
        count = len(self.shots)
        if self.video is None and any(not p.images for p in self.shots):
            raise ValueError(f"{self.name}: every shot needs its images")
        if self.video is not None and (
            len(self.cuts) != count + 1 or sorted(self.cuts) != self.cuts
        ):
            raise ValueError(f"{self.name}: {count + 1} cuts, in order")
        for label in [*self.wrong, *self.fine]:
            if not set(label.shots) <= set(range(1, count + 1)):
                raise ValueError(f"{self.name}: no such shot in « {label.what} »")
        if self.looks and any(set(p.wears) - set(self.looks) for p in self.shots):
            raise ValueError(f"{self.name}: a look that is not described")
        return self


class ContinuitySet(_Strict):
    version: int = Field(ge=1)
    series: str
    style: str
    image_dir: str = "."  # of the drawings, next to the file
    people: dict[str, Someone]
    places: dict[str, Place]
    films: list[Film]

    @model_validator(mode="after")
    def _only_known(self) -> ContinuitySet:
        for film in self.films:
            named = {who for p in film.shots for who in p.shows}
            named |= {line.who for p in film.shots for line in p.lines}
            named |= {look.who for look in film.looks.values()}
            if missing := (named - set(self.people)) | ({film.place} - set(self.places)):
                raise ValueError(f"{film.name}: unknown {', '.join(sorted(missing))}")
        return self


def load_continuity_set(path: Path) -> ContinuitySet:
    with path.open(encoding="utf-8") as f:
        return ContinuitySet.model_validate(yaml.safe_load(f))


# ---------------------------------------------------------------- a film as production sees it
def entity_id(slug: str) -> UUID:
    return uuid5(NAMESPACE_URL, f"continuity-set/{slug}")


def _ref(slug: str) -> EntityRef:
    return EntityRef(entity_id=entity_id(slug), slug=slug)


def _shot_id(number: int) -> str:
    return f"ep1.sh{number:02d}"


def _seconds(film: Film) -> list[float]:
    if film.video is None:
        return [p.seconds for p in film.shots]
    return [round(b - a, 3) for a, b in zip(film.cuts, film.cuts[1:], strict=False)]


def _lines(number: int, plan: Plan) -> list[DialogueLine]:
    return [
        DialogueLine(line_id=f"{_shot_id(number)}.l{k}", speaker=_ref(line.who), text=line.text)
        for k, line in enumerate(plan.lines, start=1)
    ]


def shots_of(film: Film) -> list[ShotIR]:
    shots = []
    beats: Counter[int] = Counter()  # of each scene
    for n, (plan, seconds) in enumerate(zip(film.shots, _seconds(film), strict=True), start=1):
        shot_id = _shot_id(n)
        beats[plan.scene] += 1
        shots.append(
            ShotIR(
                shot_id=shot_id,
                time=StoryTime(episode=1, scene=plan.scene, beat=beats[plan.scene]),
                duration_s=seconds,
                camera=CameraSpec(framing=plan.framing),
                location=_ref(film.place),
                placements=[Placement(entity=_ref(who)) for who in plan.shows],
                description=plan.says,
                dialogue=_lines(n, plan),
                contract=ShotContract(
                    invariants=[
                        Predicate(
                            predicate_id=f"{shot_id}.p{k}",
                            subject=_ref(who),
                            kind="present",
                            value="",
                        )
                        for k, who in enumerate(plan.shows, start=1)
                    ]
                ),
            )
        )
    return shots


def story_of(film: Film) -> StoryIR:
    """The script of a film: a beat per shot, numbered like it."""
    scenes = []
    for number, plans in groupby(enumerate(film.shots, start=1), key=lambda p: p[1].scene):
        beats = [
            BeatIR(
                beat_id=f"ep1.b{n}",
                purpose="other",
                summary=plan.says,
                location=_ref(film.place),
                cast=[_ref(who) for who in plan.shows],
                dialogue=_lines(n, plan),
            )
            for n, plan in plans
        ]
        first = next(p for p in film.shots if p.scene == number)
        scenes.append(
            SceneIR(
                scene_id=f"ep1.s{number}",
                location=_ref(film.place),
                time_of_day=first.hour,
                beats=beats,
            )
        )
    return StoryIR(
        episode_number=1,
        title=film.name,
        logline=film.story,
        target_seconds=min(90, max(15, round(sum(_seconds(film))))),
        scenes=scenes,
    )


def sheet_of(of: ContinuitySet, film: Film) -> ContinuitySheet | None:
    """The sheet written by hand; None: the film has none."""
    if not film.looks:
        return None
    return ContinuitySheet(
        looks=[
            Look(
                look_id=look_id,
                entity=_ref(k.who),
                name=look_id,
                clothes=k.clothes,
                shoes=k.shoes,
                hair=k.hair,
                jewellery=k.jewellery,
            )
            for look_id, k in film.looks.items()
        ],
        rooms=[RoomPlan(place=_ref(film.place), layout=of.places[film.place].look)],
        shots=[
            ShotSheet(
                shot_id=_shot_id(n),
                looks=p.wears,
                action=p.says,
                light=p.hour,
                change=p.change,
                why=p.why,
            )
            for n, p in enumerate(film.shots, start=1)
        ],
    )


def people_of(film: Film) -> dict[str, list[str]]:
    return {_shot_id(n): list(p.shows) for n, p in enumerate(film.shots, start=1)}


def known_of(of: ContinuitySet, film: Film) -> dict[str, Known]:
    """Everybody and the place, as the judge of a clip knows them."""
    place = of.places[film.place]
    shown = {who for p in film.shots for who in p.shows}
    known = {
        slug: Known(entity_id(slug), slug, who.name, who.kind, who.look)
        for slug, who in of.people.items()
        if slug in shown
    }
    known[film.place] = Known(entity_id(film.place), film.place, place.name, "location", place.look)
    return known


@dataclass(frozen=True)
class Instant:
    """An image of a film: the drawing it is, or its second in the video."""

    moment: Moment
    image: str | None = None


def instants_of(
    film: Film, per_s: float, at_most: int, *, only: str | None = None
) -> list[Instant]:
    """What there is to look at. A drawn film shows all its drawings, spread over their shot."""
    windows, at = [], film.cuts[0] if film.video else 0.0
    for n, seconds in enumerate(_seconds(film), start=1):
        windows.append(ShotWindow(_shot_id(n), at, at + seconds, True))
        at += seconds
    if only is not None:
        windows = [w for w in windows if w.shot_id == only]
    if film.video is not None:
        return [Instant(Moment(s, t)) for s, t in sample_times(windows, per_s, at_most)]
    drawn = {_shot_id(n): p.images for n, p in enumerate(film.shots, start=1)}
    return [
        Instant(Moment(w.shot_id, w.start_s + w.seconds * k / len(drawn[w.shot_id])), image)
        for w in windows
        for k, image in enumerate(drawn[w.shot_id])
    ]


# ---------------------------------------------------------------- the marks
@dataclass(frozen=True)
class Remark:
    """What one of the eyes said, whichever it is."""

    eye: Eye
    topics: frozenset[ContinuityTopic]
    shots: frozenset[int]
    said: str
    stops: bool  # it holds the episode until a person answers
    doubt: bool = False
    at_s: float | None = None


def remark(eye: Eye, note: ContinuityNote) -> Remark:
    return Remark(
        eye=eye,
        topics=frozenset({note.topic}),
        shots=frozenset(int(s.rsplit("sh", 1)[1]) for s in note.shots),
        said=note.said,
        stops=note.verdict == "contradiction" and note.severity in ("high", "blocker"),
        doubt=note.verdict == "uncertain",
        at_s=note.at_s,
    )


def remark_of_clip(shot: int, code: DefectCode, said: str, *, stops: bool) -> Remark:
    return Remark("clips", OF_CODE.get(code, frozenset()), frozenset({shot}), said, stops)


@dataclass(frozen=True)
class Found:
    """A mistake that is there, and who saw it."""

    label: Label
    by: list[Remark]

    @property
    def eyes(self) -> list[Eye]:
        """Those that saw it, the first of the episode first."""
        return [eye for eye in EYES if any(r.eye == eye and not r.doubt for r in self.by)]

    @property
    def stopped(self) -> Eye | None:
        """Where the episode would have stopped because of it."""
        return next((e for e in EYES if any(r.eye == e and r.stops for r in self.by)), None)


@dataclass(frozen=True)
class Marks:
    film: str
    found: list[Found]  # one per mistake that is there, seen or not
    invented: list[tuple[Remark, str]]  # and what it really is, when that is known
    viewer: str = ""
    usd: dict[Eye, float] = field(default_factory=dict)

    @property
    def missed(self) -> list[Label]:
        return [f.label for f in self.found if not f.eyes]

    def seen_by(self, eye: Eye) -> int:
        return sum(eye in f.eyes for f in self.found)


def mark(
    film: Film,
    remarks: Iterable[Remark],
    *,
    viewer: str = "",
    usd: Mapping[Eye, float] | None = None,
) -> Marks:
    """A remark answers to a mistake when it is about the same thing in one of its shots. A doubt
    finds nothing, and accuses nobody."""
    said = list(remarks)
    found = [Found(label, [r for r in said if _about(r, label)]) for label in film.wrong]
    invented = []
    for r in said:
        if r.doubt or not r.topics or any(_about(r, label) for label in film.wrong):
            continue
        fine = next((label.what for label in film.fine if _about(r, label)), "")
        invented.append((r, fine))
    return Marks(film.name, found, invented, viewer, dict(usd or {}))


def _about(r: Remark, label: Label) -> bool:
    return bool(r.topics & set(label.topics)) and bool(r.shots & set(label.shots))


def metrics(marks: Sequence[Marks], eye: Eye) -> dict[str, float]:
    """The share of the mistakes one eye saw, and of what it says that is true."""
    there = sum(len(m.found) for m in marks)
    seen = sum(m.seen_by(eye) for m in marks)
    wrong = sum(r.eye == eye for m in marks for r, _ in m.invented)
    return {
        "recall": seen / there if there else 1.0,
        "precision": seen / (seen + wrong) if seen + wrong else 1.0,
    }


__all__ = [
    "EYES", "FILE", "ContinuitySet", "Dress", "Eye", "Film", "Found", "Instant", "Label", "Marks",
    "Remark", "entity_id", "instants_of", "known_of", "load_continuity_set", "mark", "metrics",
    "people_of", "remark", "remark_of_clip", "sheet_of", "shots_of", "story_of",
]  # fmt: skip
