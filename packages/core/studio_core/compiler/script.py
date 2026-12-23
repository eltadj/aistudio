"""`lower_script`: what a writer hands in becomes a StoryIR (docs/plan.md 9 and 14; M5-04).

The showrunner names people, places and things by their slug and says what each beat changes
in the canon; a person edits the same script in the console. This pass, pure and deterministic,
binds the names to the canon, numbers scenes, beats and lines (an id once given stays with its
beat or its line: it is their lineage key) and turns the changes into the events of the ledger
at the time of their beat. Everything wrong is said at once, in sentences the writer can act on.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping, Sequence
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, ValidationError

from studio_core.compiler.lowering import CastEntry, beats_of, check_length
from studio_core.config import ShotsConfig
from studio_core.errors import InvalidInput
from studio_core.ir.base import StoryTime
from studio_core.ir.story import BeatIR, DialogueLine, SceneIR, StoryIR
from studio_core.ledger.events import (
    AnomalyRecorded,
    AnyEvent,
    ConditionChanged,
    EventOp,
    FactDeclared,
    KnowledgeGained,
    Moved,
    OutfitChanged,
    PropTransferred,
    PropTransformed,
    RelationshipChanged,
    Side,
    ThreadOpened,
    ThreadPaidOff,
)

TimeOfDay = Literal["dawn", "day", "dusk", "night"]
Purpose = Literal["hook", "setup", "turn", "payoff", "cliffhanger", "other"]
PERSONS = ("character", "creature")


# ------------------------------------------------------------------ what the writer answers
class _Answer(BaseModel):
    """Closed objects without bounds, as structured outputs take them: this pass checks."""

    model_config = ConfigDict(extra="forbid")


class OutfitChange(_Answer):
    type: Literal["outfit"]
    who: str
    outfit: str


class ConditionChange(_Answer):
    type: Literal["condition"]
    who: str
    condition: str
    body_part: str
    side: Side
    active: bool


class Move(_Answer):
    type: Literal["move"]
    who: str
    place: str


class PropChange(_Answer):
    """A prop changes hands or place; `becomes` when it turns into something else."""

    type: Literal["prop"]
    prop: str
    to: str | None
    becomes: str | None
    description: str


class Fact(_Answer):
    type: Literal["fact"]
    fact_id: str
    statement: str


class Learns(_Answer):
    type: Literal["learns"]
    who: str
    fact_id: str


class Relationship(_Answer):
    type: Literal["relationship"]
    who: str
    towards: str
    kind: str
    value: float


class ThreadOpens(_Answer):
    type: Literal["thread_opens"]
    thread_id: str
    setup: str


class ThreadPays(_Answer):
    type: Literal["thread_pays_off"]
    thread_id: str
    payoff: str


class RuleException(_Answer):
    """An exception to a rule the creator asked for."""

    type: Literal["rule_exception"]
    rule_id: str
    description: str


Change = (
    OutfitChange
    | ConditionChange
    | Move
    | PropChange
    | Fact
    | Learns
    | Relationship
    | ThreadOpens
    | ThreadPays
    | RuleException
)


class LineDraft(_Answer):
    id: str | None  # the line of the current script it is, None for a new one
    speaker: str
    delivery: str
    text: str


class BeatDraft(_Answer):
    id: str | None
    purpose: Purpose
    summary: str
    cast: list[str]
    dialogue: list[LineDraft]
    changes: list[Change]


class SceneDraft(_Answer):
    location: str
    time_of_day: TimeOfDay
    weather: str
    beats: list[BeatDraft]


class ScriptDraft(_Answer):
    title: str
    logline: str
    scenes: list[SceneDraft]


class ScriptInvalid(ValueError):
    def __init__(self, errors: Sequence[str]) -> None:
        super().__init__("; ".join(errors))
        self.errors = list(errors)


# ------------------------------------------------------------------ the pass
class _Ids:
    """Ids of beats and lines: the one it had when it is known and free, else the next one."""

    def __init__(self, known: Iterable[str]) -> None:
        self.known = set(known)
        self.used: set[str] = set()

    def give(self, wanted: str | None, prefix: str) -> str:
        if wanted in self.known and wanted not in self.used:
            self.used.add(wanted)
            return wanted
        n = 1
        while (made := f"{prefix}{n}") in self.known or made in self.used:
            n += 1
        self.used.add(made)
        return made


def lower_script(
    draft: ScriptDraft,
    *,
    number: int,
    target_seconds: int,
    aspect: Literal["9:16", "16:9", "1:1"],
    known: Mapping[str, CastEntry],
    config: ShotsConfig,
    outfits: Mapping[str, Sequence[str]] | None = None,
    facts: Iterable[str] = (),
    threads: Iterable[str] = (),
    current: StoryIR | None = None,
) -> StoryIR:
    """The StoryIR of a draft. `known` holds the canon by slug; `facts` and `threads` (open)
    what a change may refer to besides what the script itself declares before it."""
    errors: list[str] = []
    before = [] if current is None else list(beats_of(current))
    beat_ids = _Ids(p.beat.beat_id for p in before)
    line_ids = _Ids(line.line_id for p in before for line in p.beat.dialogue)
    said_facts, open_threads = set(facts), set(threads)
    opened: list[str] = []
    paid: list[str] = []
    if not draft.title.strip():
        errors.append("title: give the episode a title")
    if not draft.scenes:
        errors.append("scenes: the script has none")
    scenes: list[SceneIR] = []
    for s, scene in enumerate(draft.scenes, start=1):
        where = f"scene {s}"
        place = _find(scene.location, ("location",), known, f"{where}.location", errors)
        if not scene.beats:
            errors.append(f"{where}: it has no beat")
        beats: list[BeatIR] = []
        for b, beat in enumerate(scene.beats, start=1):
            at = f"{where}, beat {b}"
            if not beat.summary.strip():
                errors.append(f"{at}: say what happens")
            cast = [_find(slug, PERSONS, known, f"{at}.cast", errors) for slug in beat.cast]
            lines: list[DialogueLine] = []
            for n, line in enumerate(beat.dialogue, start=1):
                speaker = _find(line.speaker, PERSONS, known, f"{at}, line {n}", errors)
                if not line.text.strip():
                    errors.append(f"{at}, line {n}: it says nothing")
                if speaker is None:
                    continue
                cast.append(speaker)  # whoever speaks is there
                lines.append(
                    DialogueLine(
                        line_id=line_ids.give(line.id, f"ep{number}.s{s}.l"),
                        speaker=speaker.ref,
                        text=line.text.strip(),
                        delivery=line.delivery.strip(),
                    )
                )
            events: list[dict[str, Any]] = []
            for n, change in enumerate(beat.changes, start=1):
                made = _event(
                    change,
                    known,
                    outfits or {},
                    said_facts,
                    open_threads,
                    f"{at}, change {n}",
                    errors,
                )
                if made is None:
                    continue
                subject, event = made
                if isinstance(event, ThreadOpened):
                    opened.append(event.thread_id)
                elif isinstance(event, ThreadPaidOff):
                    paid.append(event.thread_id)
                events.append(stored_event(subject, event))
            if place is not None:
                beats.append(
                    BeatIR(
                        beat_id=beat_ids.give(beat.id, f"ep{number}.s{s}.b"),
                        purpose=beat.purpose,
                        summary=beat.summary.strip(),
                        location=place.ref,
                        cast=list(dict.fromkeys(c.ref for c in cast if c is not None)),
                        dialogue=lines,
                        proposed_events=events,
                    )
                )
        if place is not None:
            scenes.append(
                SceneIR(
                    scene_id=f"ep{number}.s{s}",
                    location=place.ref,
                    time_of_day=scene.time_of_day,
                    weather=scene.weather.strip(),
                    beats=beats,
                )
            )
    count = sum(len(s.beats) for s in draft.scenes)
    if count * config.min_s > target_seconds + config.tolerance_s:
        errors.append(
            f"{count} beats of at least {config.min_s:g} s do not fit in {target_seconds} s: "
            "use fewer beats"
        )
    if errors:
        raise ScriptInvalid(errors)
    story = StoryIR(
        episode_number=number,
        title=draft.title.strip(),
        logline=draft.logline.strip(),
        target_seconds=target_seconds,
        aspect=aspect,
        scenes=scenes,
        threads_opened=opened,
        threads_paid_off=paid,
    )
    try:
        check_length(story, config)
    except InvalidInput as exc:
        raise ScriptInvalid([exc.detail]) from exc
    return story


def _find(
    slug: str,
    kinds: Sequence[str],
    known: Mapping[str, CastEntry],
    where: str,
    errors: list[str],
) -> CastEntry | None:
    entry = known.get(slug.strip())
    if entry is not None and entry.kind in kinds:
        return entry
    choices = ", ".join(s for s, e in known.items() if e.kind in kinds) or "none"
    what = " or ".join(kinds)
    errors.append(f"{where}: {slug!r} is not a {what} of the canon (known: {choices})")
    return None


def _event(
    change: Change,
    known: Mapping[str, CastEntry],
    outfits: Mapping[str, Sequence[str]],
    facts: set[str],
    threads: set[str],
    where: str,
    errors: list[str],
) -> tuple[UUID | None, AnyEvent] | None:
    """The event of the ledger a change is, with its subject."""

    def someone(slug: str) -> UUID | None:
        found = _find(slug, PERSONS, known, where, errors)
        return None if found is None else found.ref.entity_id

    try:
        match change:
            case OutfitChange():
                who = someone(change.who)
                owned = outfits.get(change.who, ())
                if who is not None and change.outfit not in owned:
                    errors.append(
                        f"{where}: {change.who} has no images in {change.outfit!r} "
                        f"(known outfits: {', '.join(owned) or 'none'})"
                    )
                    return None
                return None if who is None else (who, OutfitChanged(outfit_slug=change.outfit))
            case ConditionChange():
                who = someone(change.who)
                if who is None:
                    return None
                return who, ConditionChanged(
                    condition=change.condition.strip(),
                    body_part=change.body_part.strip(),
                    side=change.side,
                    active=change.active,
                )
            case Move():
                who = someone(change.who)
                place = _find(change.place, ("location",), known, where, errors)
                if who is None or place is None:
                    return None
                return who, Moved(location_id=place.ref.entity_id)
            case PropChange():
                prop = _find(change.prop, ("prop",), known, where, errors)
                holder = (
                    None
                    if change.to is None
                    else _find(change.to, (*PERSONS, "location"), known, where, errors)
                )
                if prop is None or (change.to is not None and holder is None):
                    return None
                prop_id = prop.ref.entity_id
                if change.becomes:
                    return prop_id, PropTransformed(
                        prop_id=prop_id,
                        into_slug=change.becomes,
                        description=change.description.strip(),
                    )
                return prop_id, PropTransferred(
                    prop_id=prop_id, to_ref=None if holder is None else holder.ref.entity_id
                )
            case Fact():
                fact = FactDeclared(fact_id=change.fact_id, statement=change.statement.strip())
                facts.add(fact.fact_id)
                return None, fact
            case Learns():
                who = someone(change.who)
                if change.fact_id not in facts:
                    errors.append(
                        f"{where}: no fact {change.fact_id!r}: declare it with a fact change first"
                    )
                    return None
                if who is None:
                    return None
                return who, KnowledgeGained(character_id=who, fact_id=change.fact_id)
            case Relationship():
                a, b = someone(change.who), someone(change.towards)
                if a is None or b is None:
                    return None
                return a, RelationshipChanged(
                    a=a, b=b, kind=change.kind.strip(), value=max(-1.0, min(1.0, change.value))
                )
            case ThreadOpens():
                if change.thread_id in threads:
                    errors.append(f"{where}: the thread {change.thread_id!r} is open already")
                    return None
                thread = ThreadOpened(thread_id=change.thread_id, setup=change.setup.strip())
                threads.add(thread.thread_id)
                return None, thread
            case ThreadPays():
                if change.thread_id not in threads:
                    errors.append(
                        f"{where}: no open thread {change.thread_id!r} "
                        f"(open: {', '.join(sorted(threads)) or 'none'})"
                    )
                    return None
                threads.discard(change.thread_id)
                return None, ThreadPaidOff(thread_id=change.thread_id, payoff=change.payoff.strip())
            case RuleException():
                return None, AnomalyRecorded(
                    rule_id=change.rule_id, description=change.description.strip()
                )
    except ValidationError as exc:
        for error in exc.errors(include_url=False):
            field = ".".join(str(p) for p in error["loc"])
            errors.append(f"{where}.{field}: {error['msg']}")
        return None


# ------------------------------------------------------------------ the events of a script
def stored_event(subject: UUID | None, event: AnyEvent) -> dict[str, Any]:
    """An event as `BeatIR.proposed_events` keeps it."""
    data = event.model_dump(mode="json")
    return data if subject is None else {**data, "subject_id": str(subject)}


def story_ops(story: StoryIR) -> Iterator[EventOp]:
    """What a script changes in the canon, each at the time of its beat."""
    for placed in beats_of(story):
        for raw in placed.beat.proposed_events:
            data = dict(raw)
            subject = data.pop("subject_id", None)
            yield EventOp.model_validate(
                {
                    "subject_id": subject,
                    "at": StoryTime(
                        episode=story.episode_number,
                        scene=placed.scene_number,
                        beat=placed.beat_number,
                    ).model_dump(),
                    "event": data,
                    "source_ref": f"script:beat {placed.beat.beat_id}",
                }
            )


__all__ = [
    "BeatDraft",
    "Change",
    "LineDraft",
    "SceneDraft",
    "ScriptDraft",
    "ScriptInvalid",
    "lower_script",
    "stored_event",
    "story_ops",
]
