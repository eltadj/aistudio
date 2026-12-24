"""How good the judge's eyes are, on pictures whose faults are known (docs/plan.md 15; M6-03).

`config/evals/judge.yaml` holds twenty-one drawn scenes with their labels. Each one goes through the
questions and the prompt of production; `score` compares the answers with the labels. Run by a
person (`scripts/eval_judge.py`): it is paid. Pure module.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from uuid import NAMESPACE_URL, UUID, uuid5

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from studio_core.ir.base import EntityRef, StoryTime
from studio_core.ir.qc import DefectCode
from studio_core.ir.shot import (
    CameraSpec,
    Framing,
    Placement,
    Predicate,
    PredicateKind,
    ShotContract,
    ShotIR,
)
from studio_core.perception.judge import Answer, Known, Question, questions

FILE = Path("evals") / "judge.yaml"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Someone(_Strict):
    name: str
    kind: Literal["character", "creature", "location", "outfit", "prop"]
    look: str = ""
    image: str | None = None  # the official reference


Label = tuple[DefectCode] | tuple[DefectCode, str]


class Picture(_Strict):
    image: str
    framing: Framing
    shows: list[str]
    says: str
    asks: list[tuple[str, PredicateKind, str]] = []
    wrong: list[Label] = []  # the right answer is « no »
    either: list[Label] = []  # both answers can be defended: not counted


class JudgeSet(_Strict):
    version: int = Field(ge=1)
    style: str
    place: str
    known: dict[str, Someone]
    pictures: list[Picture]

    @model_validator(mode="after")
    def _only_known(self) -> JudgeSet:
        for p in self.pictures:
            named = {*p.shows, *(who for who, _, _ in p.asks)}
            named |= {label[1] for label in [*p.wrong, *p.either] if len(label) == 2}
            if missing := named - set(self.known):
                raise ValueError(f"{p.image}: unknown {', '.join(sorted(missing))}")
        return self


def load_judge_set(config_dir: Path) -> JudgeSet:
    with (config_dir / FILE).open(encoding="utf-8") as f:
        return JudgeSet.model_validate(yaml.safe_load(f))


def entity_id(slug: str) -> UUID:
    return uuid5(NAMESPACE_URL, f"judge-set/{slug}")


@dataclass(frozen=True)
class Case:
    """A picture as the judge gets it, with the numbers of the questions to answer « no »."""

    picture: Picture
    shot: ShotIR
    questions: list[Question]
    references: list[tuple[str, str]]  # the label and the file of each official reference
    shown: list[tuple[str, str]]  # the same by slug
    wrong: frozenset[int]
    either: frozenset[int]


def _ref(slug: str) -> EntityRef:
    return EntityRef(entity_id=entity_id(slug), slug=slug)


def case(of: JudgeSet, picture: Picture, *, at_most: int, seconds: float = 5) -> Case:
    shot_id = "ep1.sh01"
    promised: list[tuple[str, PredicateKind, str]] = [(who, "present", "") for who in picture.shows]
    shot = ShotIR(
        shot_id=shot_id,
        time=StoryTime(episode=1, scene=1),
        duration_s=seconds,
        camera=CameraSpec(framing=picture.framing),
        location=_ref(of.place),
        placements=[Placement(entity=_ref(who)) for who in picture.shows],
        description=picture.says,
        contract=ShotContract(
            invariants=[
                Predicate(predicate_id=f"{shot_id}.p{n}", subject=_ref(who), kind=kind, value=value)
                for n, (who, kind, value) in enumerate([*promised, *picture.asks], start=1)
            ]
        ),
    )
    known = {
        slug: Known(entity_id(slug), slug, one.name, one.kind, one.look)
        for slug, one in of.known.items()
    }
    in_it = [*picture.shows, of.place, *(value for _, _, value in picture.asks if value in known)]
    shown = [slug for slug in dict.fromkeys(in_it) if of.known[slug].image]
    asked = questions(
        [shot],
        known,
        compared={entity_id(slug) for slug in shown},
        style=of.style,
        at_most=at_most,
    )
    people = [(of.known[slug], of.known[slug].image or "") for slug in shown]
    return Case(
        picture=picture,
        shot=shot,
        questions=asked,
        references=[(f"{who.name}, {who.kind}", image) for who, image in people],
        shown=[(slug, of.known[slug].image or "") for slug in shown],
        wrong=_numbers(picture, picture.wrong, asked),
        either=_numbers(picture, picture.either, asked),
    )


def _numbers(
    picture: Picture, labels: Sequence[Label], asked: Sequence[Question]
) -> frozenset[int]:
    found = set()
    for label in labels:
        about = entity_id(label[1]) if len(label) == 2 else None
        hits = [q.number for q in asked if q.code == label[0] and q.entity_id == about]
        if len(hits) != 1:
            raise ValueError(f"{picture.image}: {len(hits)} questions for {label}")
        found.add(hits[0])
    return frozenset(found)


# ---------------------------------------------------------------- the marks
@dataclass(frozen=True)
class Mistake:
    image: str
    code: DefectCode
    kind: Literal["missed", "invented", "unsure"]
    question: str
    said: str
    confidence: float


@dataclass(frozen=True)
class Marks:
    pictures: int
    asked: int
    faults: int  # labelled
    found: int
    invented: int  # « no » where the picture is right
    unsure: int  # « cannot_tell »
    mistakes: list[Mistake]

    @property
    def recall(self) -> float:
        """The share of the real faults it saw."""
        return self.found / self.faults if self.faults else 1.0

    @property
    def precision(self) -> float:
        """The share of what it called wrong that is wrong."""
        said = self.found + self.invented
        return self.found / said if said else 1.0

    @property
    def accuracy(self) -> float:
        """The share of the questions answered rightly; « cannot tell » is not."""
        return 1 - len(self.mistakes) / self.asked if self.asked else 1.0

    def metrics(self) -> Mapping[str, float]:
        return {"recall": self.recall, "precision": self.precision, "accuracy": self.accuracy}


def score(
    judged: Sequence[tuple[Case, Sequence[Answer]]],
    *,
    sure: Callable[[DefectCode, float], bool] = lambda code, confidence: True,
) -> Marks:
    """`sure`: whether a « no » this sure counts, as in production (`verdict.is_sure`)."""
    asked = faults = found = invented = unsure = 0
    mistakes: list[Mistake] = []
    for one, answers in judged:
        by_number = {a.question: a for a in answers}
        for q in one.questions:
            if q.number in one.either:
                continue
            answer = by_number[q.number]
            asked += 1
            says_no = answer.verdict == "no" and sure(q.code, answer.confidence)
            is_wrong = q.number in one.wrong
            faults += is_wrong
            found += is_wrong and says_no
            invented += says_no and not is_wrong
            unsure += answer.verdict == "cannot_tell"
            cannot = answer.verdict == "cannot_tell"
            if is_wrong != says_no or cannot:
                mistakes.append(
                    Mistake(
                        one.picture.image,
                        q.code,
                        "unsure" if cannot else "missed" if is_wrong else "invented",
                        q.text,
                        answer.seen or answer.verdict,
                        answer.confidence,
                    )
                )
    return Marks(len(judged), asked, faults, found, invented, unsure, mistakes)


__all__ = [
    "Case", "JudgeSet", "Marks", "Mistake", "Picture", "case", "entity_id", "load_judge_set",
    "score",
]  # fmt: skip
