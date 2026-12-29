"""The film as a person puts it together (ADR 0026, TM-01).

    Piece     what is seen, one after the other without a hole: a stretch of a clip, a still image
              or a plain colour, with its own sound, frame, colours and speed
    Sound     a music, an ambience, a noise or a voice laid on the film
    Title     words written over the images
    FilmEdit  all of it

Every position and every length is a number of images of the film (`fps`), so nothing drifts. A
piece longer than what is left of its clip holds its last image.
"""

from __future__ import annotations

from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import Field, model_validator

from studio_core.ir.base import IRModel

PieceKind = Literal["clip", "image", "colour"]
SoundKind = Literal["music", "ambience", "effect", "voice"]
# How a piece begins: at once, mixed with the one before, or out of black or white.
JoinKind = Literal["cut", "dissolve", "black", "white"]
ItemId = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,40}$")]
Colour = Annotated[str, Field(pattern=r"^#[0-9a-f]{6}$")]
Tone = Annotated[float, Field(ge=-1, le=1)]  # 0: as it was filmed
MAX_FRAMES = 60 * 60 * 24  # no film of the studio is an hour long


class Join(IRModel):
    kind: JoinKind = "cut"
    frames: int = Field(default=0, ge=0, le=120)


class View(IRModel):
    """The part of the image that is shown. `x`, `y`: which side a closer view leans to."""

    zoom: float = Field(default=1, ge=1, le=4)
    x: Tone = 0
    y: Tone = 0
    # An image of another shape fills the frame, its edges cut, or is shown whole, with bars.
    fit: Literal["fill", "whole"] = "whole"


class Grade(IRModel):
    exposure: Tone = 0
    contrast: Tone = 0
    saturation: Tone = 0
    warmth: Tone = 0
    tint: Tone = 0  # from green to magenta


class Piece(IRModel):
    id: ItemId
    kind: PieceKind = "clip"
    asset_id: UUID | None = None  # none: a plain colour
    label: str = Field(default="", max_length=200)  # what a file somebody added is called
    colour: Colour = "#000000"
    shot_id: UUID | None = None  # the shot of the episode it shows
    take_id: UUID | None = None
    # It shows the take a person keeps for its shot: another one kept takes its place.
    follow: bool = False
    start: int = Field(default=0, ge=0, le=MAX_FRAMES)  # in the clip, at the pace of the film
    frames: int = Field(ge=1, le=MAX_FRAMES)  # how long it is seen
    speed: float = Field(default=1, ge=0.25, le=4)
    volume: float = Field(default=1, ge=0, le=2)
    # Its sound starts before its image, and goes on after it; less than 0: later, earlier.
    lead: int = Field(default=0, ge=-MAX_FRAMES, le=MAX_FRAMES)
    tail: int = Field(default=0, ge=-MAX_FRAMES, le=MAX_FRAMES)
    view: View = View()
    grade: Grade = Grade()
    join: Join = Join()

    @model_validator(mode="after")
    def _has_an_image(self) -> Self:
        if (self.asset_id is None) != (self.kind == "colour"):
            raise ValueError("a clip or an image has its file, a plain colour has none")
        return self


class Sound(IRModel):
    id: ItemId
    kind: SoundKind = "music"
    asset_id: UUID
    label: str = Field(default="", max_length=200)
    at: int = Field(ge=0, le=MAX_FRAMES)  # in the film
    start: int = Field(default=0, ge=0, le=MAX_FRAMES)  # in its file
    frames: int = Field(ge=1, le=MAX_FRAMES)
    volume: float = Field(default=1, ge=0, le=2)
    fade_in: int = Field(default=0, ge=0, le=MAX_FRAMES)
    fade_out: int = Field(default=0, ge=0, le=MAX_FRAMES)
    loop: bool = False
    duck: bool = False  # quieter while somebody speaks


class Title(IRModel):
    id: ItemId
    text: str = Field(min_length=1, max_length=300)
    at: int = Field(ge=0, le=MAX_FRAMES)
    frames: int = Field(ge=1, le=MAX_FRAMES)
    x: float = Field(default=0.5, ge=0, le=1)  # the middle of the text, in the frame
    y: float = Field(default=0.5, ge=0, le=1)
    size: float = Field(default=0.09, ge=0.02, le=0.3)  # of the short side of the frame
    colour: Colour = "#ffffff"
    look: Literal["plain", "band"] = "plain"  # band: on a dark strip
    fade: int = Field(default=6, ge=0, le=120)


class FilmEdit(IRModel):
    fps: int = Field(ge=12, le=60)
    pieces: list[Piece] = Field(min_length=1, max_length=300)
    sounds: list[Sound] = Field(default_factory=list, max_length=100)
    titles: list[Title] = Field(default_factory=list, max_length=100)
    ending: int = Field(default=0, ge=0, le=240)  # images of the fade to black at the end
    # The shots of the episode it was made with: a newer one takes its place, one a person took
    # away stays away.
    shots: list[UUID] = Field(default_factory=list)

    @model_validator(mode="after")
    def _one_name_each(self) -> Self:
        names = self.names()
        if len(names) != len(set(names)):
            raise ValueError("two parts of the film have the same id")
        return self

    def names(self) -> list[str]:
        return [
            *(p.id for p in self.pieces),
            *(s.id for s in self.sounds),
            *(t.id for t in self.titles),
        ]

    @property
    def frames(self) -> int:
        return sum(p.frames for p in self.pieces)

    def starts(self) -> list[int]:
        """The image of the film each piece starts on."""
        at, found = 0, []
        for piece in self.pieces:
            found.append(at)
            at += piece.frames
        return found


__all__ = [
    "FilmEdit",
    "Grade",
    "Join",
    "JoinKind",
    "Piece",
    "PieceKind",
    "Sound",
    "SoundKind",
    "Title",
    "View",
]
