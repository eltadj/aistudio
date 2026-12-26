"""What the continuity sheet says of a shot, in the words of a prompt (ADR 0023; ST-45). Pure."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID

from studio_core.ir.base import EntityRef
from studio_core.ir.continuity import ContinuitySheet, Look
from studio_core.ir.shot import ShotIR


@dataclass(frozen=True)
class SheetWords:
    worn: tuple[str, ...] = ()  # "Elise wears a white blouse; shoes: black heels"
    by_words: tuple[str, ...] = ()  # whose images show other clothes
    opens: tuple[str, ...] = ()  # what hands hold when the shot opens
    ends: tuple[str, ...] = ()  # and when it ends
    held_by: frozenset[UUID] = frozenset()  # whose hands it speaks of
    becomes: tuple[str, ...] = ()  # who is dressed otherwise when it ends: we see them change
    things: str = ""
    light: str = ""
    room: str = ""  # where the furniture stands, for good
    behind: str = ""  # what this camera sees of it
    action: str = ""  # step by step


def sheet_words(
    sheet: ContinuitySheet, shot: ShotIR, name: Callable[[EntityRef], str]
) -> SheetWords | None:
    """None: the sheet does not know this shot."""
    line = sheet.shot(shot.shot_id)
    if line is None:
        return None
    worn = sheet.worn(shot.shot_id)
    room = sheet.room(shot.location)
    return SheetWords(
        worn=tuple(f"{name(k.entity)} wears {_dressed(k)}" for k in worn),
        by_words=tuple(name(k.entity) for k in worn if not k.pictured),
        opens=tuple(f"{name(h.entity)}'s hands: {_plain(h.opens)}" for h in line.hands if h.opens),
        ends=tuple(f"{name(h.entity)}'s hands: {_plain(h.ends)}" for h in line.hands if h.ends),
        held_by=frozenset(h.entity.entity_id for h in line.hands if h.opens),
        becomes=tuple(f"{name(k.entity)} wears {_dressed(k)}" for k in _after(sheet, shot.shot_id)),
        things=_plain(line.things),
        light=_plain(line.light),
        room=_plain(room.layout) if room else "",
        behind=_plain(line.behind),
        action=_plain(line.action),
    )


def _after(sheet: ContinuitySheet, shot_id: str) -> list[Look]:
    """The new looks of the people of this shot, when the next one says we saw them change."""
    order = [s.shot_id for s in sheet.shots]
    here = order.index(shot_id)
    if here + 1 == len(order) or sheet.shots[here + 1].change != "shown":
        return []
    now = {k.entity.entity_id: k.look_id for k in sheet.worn(shot_id)}
    return [
        k
        for k in sheet.worn(order[here + 1])
        if now.get(k.entity.entity_id, k.look_id) != k.look_id
    ]


def _dressed(look: Look) -> str:
    said = {topic: _plain(words) for topic, words in look.details.items()}
    clothes = said.pop("clothes")
    return "; ".join([clothes, *(f"{topic}: {words}" for topic, words in said.items())])


def _plain(words: str) -> str:
    return " ".join(words.split()).rstrip(" .;")


__all__ = ["SheetWords", "sheet_words"]
