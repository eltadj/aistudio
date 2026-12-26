"""The script supervisor (docs/plan.md 14; ADR 0023): Claude reading an episode as a whole.

sheet   the script, the shots and the official images -> what stays the same from one shot to
        the next, before anything is drawn (ST-44)
board   the images of the whole storyboard, together -> what does not follow (ST-46)
film    a few images of every shot of the finished film, and its sound measured -> the same (ST-48)
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from studio_core.agents.production import PreparedCall, ProductionAgents
from studio_core.agents.structured import CheckFailed
from studio_core.compiler.comparing import (
    BoardDraft,
    FilmDraft,
    Moment,
    Reading,
    lower_board,
    lower_film,
)
from studio_core.compiler.continuity import (
    SheetDraft,
    SheetInvalid,
    Wardrobe,
    Written,
    lower_sheet,
)
from studio_core.compiler.dialects import camera_words
from studio_core.compiler.lowering import CastEntry
from studio_core.config import ProductionAction
from studio_core.ir.continuity import ContinuityNote, ContinuitySheet
from studio_core.ir.shot import ShotIR
from studio_core.ir.story import StoryIR
from studio_core.providers.llm import LLMCall, LLMImage, LLMUsage, cost_of


@dataclass(frozen=True)
class SheetBrief:
    """What the script supervisor works from."""

    series: str
    story: StoryIR
    shots: Sequence[ShotIR]
    people: Mapping[str, Wardrobe]  # by slug: who is on screen, and their approved outfits
    things: Sequence[CastEntry]
    places: Mapping[str, CastEntry]
    canon: Mapping[tuple[str, str], str]  # what somebody wears then, by shot and slug
    changes: Mapping[str, Sequence[str]] = field(default_factory=dict)  # by beat, in words
    plans: Mapping[str, str] = field(default_factory=dict)  # by place: its stage in words
    style: Mapping[str, Any] = field(default_factory=dict)
    pictures: Sequence[LLMImage] = ()  # their label says who or what
    current: ContinuitySheet | None = None  # what the creator read
    note: str = ""  # and what they ask


@dataclass(frozen=True)
class BoardBrief:
    """The storyboard as somebody who checks it sees it."""

    series: str
    story: StoryIR
    shots: Sequence[ShotIR]
    sheet: ContinuitySheet
    people: Mapping[str, Sequence[str]]  # by shot: the slugs of who is on screen
    style: Mapping[str, Any] = field(default_factory=dict)
    pictures: Sequence[LLMImage] = ()  # official ones; their label says who or what
    frames: Sequence[LLMImage] = ()  # one per shot, in the same order
    fresh: Sequence[str] = ()  # the shots nobody has compared yet
    known: Sequence[str] = ()  # what was said and still holds
    meant: Sequence[str] = ()  # what the creator says is meant to be so


@dataclass(frozen=True)
class FilmBrief:
    """The finished film as somebody who checks it sees it."""

    series: str
    story: StoryIR
    shots: Sequence[ShotIR]
    people: Mapping[str, Sequence[str]]
    moments: Sequence[Moment]  # the images shown, in the order of the film
    sheet: ContinuitySheet | None = None  # none: an episode made before there was one
    sound: Sequence[str] = ()  # what was measured of it, in words
    style: Mapping[str, Any] = field(default_factory=dict)
    pictures: Sequence[LLMImage] = ()
    frames: Sequence[LLMImage] = ()  # one per moment
    fresh: Sequence[str] = ()
    known: Sequence[str] = ()
    meant: Sequence[str] = ()


class ContinuityAgent:
    def __init__(self, agents: ProductionAgents) -> None:
        self.agents = agents

    def _system(self, series: str, style: Mapping[str, Any]) -> str:
        return self.agents.prompts.render(
            "continuity.md",
            series=series,
            style=dict(style),
            language=self.agents.config.assist.creator_language,
        )

    def price(self, action: ProductionAction, images: int, *, words: int) -> Decimal:
        """What one answer costs at most, before there is anything to read. `words`: the input
        tokens of its text."""
        config = self.agents.config
        settings = config.production.actions[action]
        usage = LLMUsage(
            input_tokens=images * config.estimate.tokens_per_image + words,
            output_tokens=settings.max_tokens,
        )
        return cost_of(config.price(self.agents.models.for_agent(settings.agent)), usage)

    # -------------------------------------------------------------- the sheet
    def sheet(self, brief: SheetBrief) -> PreparedCall[SheetDraft, Written]:
        beats = {
            (s, b): (scene, beat)
            for s, scene in enumerate(brief.story.scenes, start=1)
            for b, beat in enumerate(scene.beats, start=1)
        }
        told: set[tuple[int, int]] = set()
        shots = []
        for shot in brief.shots:
            at = (shot.time.scene, shot.time.beat)
            scene, beat = beats[at]
            first = at not in told
            told.add(at)
            shots.append(
                {
                    "id": shot.shot_id,
                    "scene": shot.time.scene,
                    "place": shot.location.slug,
                    "time_of_day": scene.time_of_day,
                    "weather": scene.weather,
                    "seconds": f"{shot.duration_s:g}",
                    "goes_on": shot.continuous_with_previous,
                    "beat": beat.summary if first else "",
                    "changes": list(brief.changes.get(beat.beat_id, ())) if first else [],
                    "camera": camera_words(shot),
                    "description": shot.description,
                    "people": [
                        {
                            "slug": p.entity.slug,
                            "mark": p.mark,
                            "action": p.action,
                            "wears": brief.canon.get((shot.shot_id, p.entity.slug), ""),
                        }
                        for p in shot.placements
                    ],
                    "lines": [
                        {"speaker": line.speaker.slug, "text": line.text} for line in shot.dialogue
                    ],
                }
            )
        prompt = self.agents.prompts.render(
            "production/continuity.md",
            story=brief.story,
            pictures=[p.label for p in brief.pictures],
            people=[
                {
                    "slug": slug,
                    "name": w.entry.name,
                    "look": w.entry.description,
                    "outfits": [{"slug": o, "name": name} for o, name in w.outfits.items()],
                }
                for slug, w in brief.people.items()
            ],
            things=[
                {"slug": t.ref.slug, "name": t.name, "look": t.description} for t in brief.things
            ],
            places=[
                {
                    "slug": slug,
                    "name": p.name,
                    "look": p.description,
                    "plan": brief.plans.get(slug, ""),
                }
                for slug, p in brief.places.items()
            ],
            shots=shots,
            current="" if brief.current is None else _as_words(brief.current),
            note=" ".join(brief.note.split()),
            language=self.agents.config.assist.creator_language,
        )

        def check(answer: SheetDraft) -> Written:
            try:
                return lower_sheet(answer, brief.shots, brief.people, brief.places, brief.canon)
            except SheetInvalid as exc:
                raise CheckFailed(exc.errors) from exc

        return PreparedCall(
            call=self.agents._call(
                "write_continuity",
                system=self._system(brief.series, brief.style),
                prompt=prompt,
                images=tuple(brief.pictures),
            ),
            schema=SheetDraft,
            check=check,
            what="a continuity sheet of the shots",
        )

    # -------------------------------------------------------------- the storyboard
    def board(self, brief: BoardBrief) -> PreparedCall[BoardDraft, list[ContinuityNote]]:
        order = [s.shot_id for s in brief.shots]
        fresh = [s for s in order if s in brief.fresh]
        prompt = self.agents.prompts.render(
            "production/board_check.md",
            story=brief.story,
            pictures=[p.label for p in brief.pictures],
            sheet=_as_words(brief.sheet),
            shots=[
                {
                    "id": s.shot_id,
                    "scene": s.time.scene,
                    "place": s.location.slug,
                    "camera": camera_words(s),
                    "description": s.description,
                    "people": list(brief.people.get(s.shot_id, ())),
                }
                for s in brief.shots
            ],
            fresh=fresh if len(fresh) < len(order) else [],
            known=list(brief.known),
            meant=list(brief.meant),
            language=self.agents.config.assist.creator_language,
        )

        def check(answer: BoardDraft) -> list[ContinuityNote]:
            try:
                return lower_board(answer, order, brief.people, fresh)
            except SheetInvalid as exc:
                raise CheckFailed(exc.errors) from exc

        call = self.agents._call(
            "check_board",
            system=self._system(brief.series, brief.style),
            prompt=prompt,
            images=(*brief.pictures, *brief.frames),
        )
        return PreparedCall(
            call=self._with_room(call, len(fresh)),
            schema=BoardDraft,
            check=check,
            what="what the images of the storyboard show, and what does not follow",
        )

    def _with_room(self, call: LLMCall, shots: int) -> LLMCall:
        """What an answer may write, and cost, follows the number of shots to describe."""
        room = self.agents.production.continuity.answer
        most = min(call.max_tokens, room.tokens + room.per_shot * shots)
        return call.model_copy(update={"max_tokens": most})

    # -------------------------------------------------------------- the film
    def film(self, brief: FilmBrief) -> PreparedCall[FilmDraft, Reading]:
        order = [s.shot_id for s in brief.shots]
        fresh = [s for s in order if s in brief.fresh]
        images: dict[str, list[str]] = {}
        for n, m in enumerate(brief.moments, start=1):
            images.setdefault(m.shot, []).append(f"{n} at {m.at_s:.1f} s")
        prompt = self.agents.prompts.render(
            "production/film_check.md",
            story=brief.story,
            pictures=[p.label for p in brief.pictures],
            count=len(brief.moments),
            sheet="" if brief.sheet is None else _as_words(brief.sheet),
            sound=list(brief.sound),
            shots=[
                {
                    "id": s.shot_id,
                    "scene": s.time.scene,
                    "place": s.location.slug,
                    "camera": camera_words(s),
                    "images": ", ".join(images.get(s.shot_id, ())),
                    "description": s.description,
                    "people": list(brief.people.get(s.shot_id, ())),
                    "lines": [
                        {"speaker": line.speaker.slug, "text": line.text} for line in s.dialogue
                    ],
                }
                for s in brief.shots
            ],
            fresh=fresh if len(fresh) < len(order) else [],
            known=list(brief.known),
            meant=list(brief.meant),
            language=self.agents.config.assist.creator_language,
        )

        def check(answer: FilmDraft) -> Reading:
            try:
                return lower_film(answer, order, brief.people, fresh, brief.moments)
            except SheetInvalid as exc:
                raise CheckFailed(exc.errors) from exc

        call = self.agents._call(
            "check_film",
            system=self._system(brief.series, brief.style),
            prompt=prompt,
            images=(*brief.pictures, *brief.frames),
        )
        return PreparedCall(
            call=self._with_room(call, len(fresh)),
            schema=FilmDraft,
            check=check,
            what="what the film shows, and what does not follow",
        )


def _as_words(sheet: ContinuitySheet) -> str:
    """A sheet as Claude wrote it, to be changed in one place."""
    lines = [
        f"look {k.look_id} ({k.entity.slug}, {k.name}, outfit "
        f"{k.outfit or ('usual' if k.pictured else 'missing')}): "
        + "; ".join(f"{topic}: {words}" for topic, words in k.details.items())
        for k in sheet.looks
    ]
    lines += [f"room {r.place.slug}: {r.layout}" for r in sheet.rooms]
    for s in sheet.shots:
        said = {
            "looks": ", ".join(s.looks),
            "hands": " / ".join(f"{h.entity.slug}: {h.opens} -> {h.ends}" for h in s.hands),
            "things": s.things,
            "light": s.light,
            "behind": s.behind,
            "action": s.action,
            "change": s.change,
            "why": s.why,
        }
        lines.append(f"[{s.shot_id}] " + "; ".join(f"{k}: {v}" for k, v in said.items() if v))
    return "\n".join(lines)


__all__ = ["BoardBrief", "ContinuityAgent", "FilmBrief", "SheetBrief"]
