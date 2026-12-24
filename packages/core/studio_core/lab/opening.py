"""What a new video of the Lab starts from (ST-37, ADR 0022).

An image placed for a video is its first image, and it goes alone: whoever is mentioned is drawn
there already, in their set and their light. Sent beside it, their sheets on a plain background
would have the model put them together again, and they would look pasted on. The person sees it
and may decide otherwise: take the image as an inspiration, or send the references as well.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from studio_core.ir.generation import RefRole
from studio_core.ir.lab import SpecReference

# The image a person says the video starts from, « none » of them, or nothing said.
FirstFrame = UUID | Literal["none"] | None


@dataclass(frozen=True, slots=True)
class Opening:
    """The image a video starts from, the one it ends on, and what does not go because of it."""

    first: UUID
    last: UUID | None = None
    alone: bool = True  # no other reference goes
    left_out: tuple[str, ...] = ()  # the names of those whose references stay behind


def frames_of(
    chosen: FirstFrame,
    *,
    marked: Sequence[UUID] = (),
    dropped: Sequence[UUID] = (),
    added: Sequence[UUID] = (),
    brought: Sequence[UUID] = (),
    mentions: bool = False,
    ends: bool = False,
) -> tuple[UUID, ...]:
    """The images a video starts from and ends on (for a model that `ends` on one); empty when
    it starts from none.

    What the person says wins. Else the one image they placed: `marked` as a start, `dropped` in
    the prompt, `added` beside it, in that order. Two of them are the start and the end for a
    model that can; more only inspire it. What the exploration had `brought` before starts the
    video when it is the only image and nobody is mentioned."""
    if chosen == "none":
        return ()
    if chosen is not None and chosen in {*marked, *dropped, *added, *brought}:
        return (chosen,)
    for placed in (marked, dropped, added):
        found = tuple(dict.fromkeys(placed))
        if found:
            return found if len(found) == 1 or (len(found) == 2 and ends) else ()
    return tuple(brought) if len(brought) == 1 and not mentions else ()


def with_frames(references: Sequence[SpecReference], frames: Sequence[UUID]) -> list[SpecReference]:
    """The references of a video, its frames first and the only ones said to be `keyframe`: any
    other image somebody placed is an inspiration."""
    order = {asset_id: n for n, asset_id in enumerate(frames)}

    def told(ref: SpecReference) -> SpecReference:
        role = RefRole.KEYFRAME if ref.item.asset_id in order else ref.item.role
        if role is RefRole.KEYFRAME and ref.item.asset_id not in order:
            role = RefRole.STYLE
        if role is ref.item.role:
            return ref
        return ref.model_copy(update={"item": ref.item.model_copy(update={"role": role})})

    return sorted(
        (told(r) for r in references), key=lambda r: order.get(r.item.asset_id, len(order))
    )


__all__ = ["FirstFrame", "Opening", "frames_of", "with_frames"]
