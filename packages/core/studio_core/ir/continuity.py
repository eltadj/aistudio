"""Continuity level: what must stay the same from one shot to the next (ADR 0023, ST-44).

    Look             somebody from head to toe while nothing changes them: written once, so every
                     shot they are in says the very same words
    RoomPlan         where the furniture of a place stands, for good
    ShotSheet        a shot: who has which look, what hands hold, the things, the light, the gesture
    ContinuitySheet  an episode, written before anything is drawn
    ContinuityNote   one thing that does not follow, or that nobody can tell

What is drawn or filmed is said in English, for the models; `name`, `why` and `said` are for the
creator, in their language.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from studio_core.ir.base import EntityRef, IRModel
from studio_core.ir.shot import Severity

# How a look, the room or the light may differ from the shot before.
Change = Literal["none", "shown", "ellipsis", "story"]
ContinuityTopic = Literal[
    "clothes",
    "shoes",
    "hair",
    "face",
    "jewellery",
    "hands",
    "props",
    "room",
    "light",
    "action",
    "story",
    "drawing",
    "sound",
    "rhythm",
]
# A contradiction can be pointed at. What the images do not settle is uncertain: it is said, and
# never stops anybody.
NoteVerdict = Literal["contradiction", "uncertain"]


class Look(IRModel):
    look_id: str  # "elise-nightgown"
    entity: EntityRef
    name: str  # for the creator: « Chemise de nuit, pieds nus »
    outfit: str | None = None  # the approved outfit it is; none: their usual look
    pictured: bool = True  # approved images show these clothes; else only the words do
    clothes: str
    shoes: str = ""
    hair: str = ""
    jewellery: str = ""  # with the wrist, the ear or the hand it is on

    @property
    def details(self) -> dict[str, str]:
        """What is worn, by topic, the empty ones left out."""
        worn = {
            "clothes": self.clothes,
            "shoes": self.shoes,
            "hair": self.hair,
            "jewellery": self.jewellery,
        }
        return {topic: words for topic, words in worn.items() if words}


class RoomPlan(IRModel):
    place: EntityRef
    layout: str  # the big pieces and the side each one is on, seen from one named point


class Hands(IRModel):
    entity: EntityRef
    opens: str = ""  # what each hand holds or touches on the first image
    ends: str = ""  # and on the last


class ShotSheet(IRModel):
    shot_id: str
    looks: list[str] = []  # one per person on screen
    hands: list[Hands] = []
    things: str = ""  # the objects that count, where they are and in which state
    light: str = ""  # the hour, the direction, the colour
    behind: str = ""  # what this camera sees of the room, and on which side of the picture
    action: str = ""  # the gesture step by step, with what each hand really touches
    change: Change = "none"  # since the shot before
    why: str = ""  # for the creator


class ContinuitySheet(IRModel):
    looks: list[Look]
    rooms: list[RoomPlan]
    shots: list[ShotSheet]

    def look(self, look_id: str) -> Look | None:
        return next((x for x in self.looks if x.look_id == look_id), None)

    def shot(self, shot_id: str) -> ShotSheet | None:
        return next((x for x in self.shots if x.shot_id == shot_id), None)

    def worn(self, shot_id: str) -> list[Look]:
        """The looks of the people of a shot."""
        line = self.shot(shot_id)
        return [x for i in (line.looks if line else []) if (x := self.look(i)) is not None]

    def room(self, place: EntityRef) -> RoomPlan | None:
        return next((r for r in self.rooms if r.place.entity_id == place.entity_id), None)


class ContinuityNote(IRModel):
    note_id: str
    topic: ContinuityTopic
    verdict: NoteVerdict = "contradiction"
    severity: Severity
    shots: list[str]  # the ids of the shots it is about
    redo: str | None = None  # the one to make again; none: the script or the shot list is wrong
    said: str  # for the creator
    fix: str = ""  # what to ask of whoever makes it again, in words the creator may change
    entity: EntityRef | None = None
    look_id: str | None = None  # clothes nobody has an approved image of
    at_s: float | None = Field(default=None, ge=0)  # in the film


__all__ = [
    "Change",
    "ContinuityNote",
    "ContinuitySheet",
    "ContinuityTopic",
    "Hands",
    "Look",
    "NoteVerdict",
    "RoomPlan",
    "ShotSheet",
]
