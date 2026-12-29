"""The timeline of an episode (docs/plan.md 18; ticket M8-01): for each shot, which part of
which clip, to the image.

Everything is counted in images of the film, so that nothing drifts from one cut to the next:
the film lasts exactly the sum of its shots. A clip is longer than its shots (a model gives
whole seconds): its end is cut off, unless somebody is still speaking.

`edit` is the montage the studio makes by itself; `post/cutting.py` makes the same `Timeline` of
what a person did on the editing table (ADR 0026): each cut then says how it is to be shown and
heard (`piece`), and sounds and titles lie on the film.

`to_otio` writes it as an OpenTimelineIO file, which an editing program opens; `read_otio`
reads it back.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import opentimelineio as otio

from studio_core.errors import InvalidInput
from studio_core.ir.edit import Join, Piece, Sound, Title
from studio_core.ir.story import DialogueLine

SCHEMA = "studio"  # the key of our metadata in the file


@dataclass(frozen=True)
class SourceShot:
    """A shot, as its clip was asked for."""

    shot_id: UUID
    key: str
    seconds: float
    lines: tuple[DialogueLine, ...] = ()


@dataclass(frozen=True)
class Source:
    """The clip a person kept for a unit, with the shots it holds."""

    unit_key: str
    take_id: UUID
    asset_id: UUID
    sha256: str
    seconds: float  # how long the clip really is
    shots: tuple[SourceShot, ...]
    # Where each shot starts in the clip, when it was measured; none: as asked.
    cuts: tuple[float, ...] = ()
    speech_end_s: float | None = None  # the end of the last word said in it
    action_end_s: float | None = None  # when the gesture of its last shot is over (TM-05)


@dataclass(frozen=True)
class Cut:
    """What the film shows for `frames` images: a shot, most often, from `start` in its clip."""

    shot_id: UUID | None  # none: no shot of the episode
    key: str
    unit_key: str
    take_id: UUID | None
    asset_id: UUID | None  # none: a plain colour
    sha256: str
    start: int
    frames: int
    lines: tuple[DialogueLine, ...] = ()
    seconds: float = 0  # how long its clip is; 0: not known
    piece: Piece | None = None  # what a person wants of it; none: as it was filmed

    @property
    def speed(self) -> float:
        return self.piece.speed if self.piece else 1.0

    @property
    def join(self) -> Join:
        return self.piece.join if self.piece else Join()

    @property
    def moves(self) -> bool:
        """It is a clip, neither a still image nor a colour."""
        return self.piece is None or self.piece.kind == "clip"

    @property
    def end(self) -> float:
        """Where it stops in its clip."""
        return self.start + self.frames * self.speed

    def goes_on(self, after: Cut) -> bool:
        """`after` is the rest of the same clip, shown and heard the same way: a clip split in
        two and not changed since."""
        if not (self.moves and after.moves) or self.asset_id != after.asset_id:
            return False
        if abs(self.end - after.start) > 1e-6 or after.join.kind != "cut":
            return False
        a, b = self.piece, after.piece
        if a is None or b is None:
            return a is b
        same = (a.speed, a.volume, a.view, a.grade) == (b.speed, b.volume, b.view, b.grade)
        return same and a.tail == 0 and b.lead == 0


@dataclass(frozen=True)
class Run:
    """Cuts that follow each other in the same clip: one piece of it."""

    first: int  # which cut it starts with
    cut: Cut
    frames: int
    last: int


@dataclass(frozen=True)
class Laid:
    """A sound on the film, with its file."""

    sound: Sound
    sha256: str
    seconds: float


@dataclass(frozen=True)
class Timeline:
    fps: int
    aspect: str
    cuts: tuple[Cut, ...]
    sounds: tuple[Laid, ...] = ()
    titles: tuple[Title, ...] = ()
    ending: int = 0  # images of the fade to black at the end

    @property
    def frames(self) -> int:
        return sum(c.frames for c in self.cuts)

    @property
    def seconds(self) -> float:
        return self.frames / self.fps

    def starts(self) -> list[int]:
        """The image of the film each shot starts on."""
        at, found = 0, []
        for cut in self.cuts:
            found.append(at)
            at += cut.frames
        return found

    def runs(self) -> list[Run]:
        found: list[Run] = []
        for n, cut in enumerate(self.cuts):
            if found and self.cuts[n - 1].goes_on(cut):
                before = found[-1]
                found[-1] = Run(before.first, before.cut, before.frames + cut.frames, n)
            else:
                found.append(Run(n, cut, cut.frames, n))
        return found

    def film_time(self, asset_id: UUID, seconds: float) -> float | None:
        """When an instant of a clip is shown in the film; none: it is cut off."""
        at = 0
        for cut in self.cuts:
            inside = cut.start / self.fps <= seconds <= cut.end / self.fps
            if cut.asset_id == asset_id and inside:
                return at / self.fps + seconds - cut.start / self.fps
            at += cut.frames
        return None


def _bounds(source: Source, tail_s: float, hold_s: float) -> list[float]:
    """Where its shots start in the clip, then where the last one ends, in seconds: never before
    the length it was asked for, nor while somebody speaks, nor in the middle of a gesture."""
    lengths = [s.seconds for s in source.shots]
    planned = sum(lengths)
    if source.cuts and len(source.cuts) == len(lengths):
        starts = [0.0, *source.cuts[1:]]
        # The last shot keeps the length it was asked for.
        end = starts[-1] + lengths[-1]
    else:
        # A clip shorter than asked keeps the rhythm of its shots.
        shrunk = min(1.0, source.seconds / planned) if planned else 1.0
        starts, at = [], 0.0
        for length in lengths:
            starts.append(at)
            at += length * shrunk
        end = at
    if source.speech_end_s is not None:
        end = max(end, source.speech_end_s + tail_s)
    if source.action_end_s is not None:
        end = max(end, source.action_end_s + hold_s)
    return [*starts, min(end, source.seconds)]


def edit(
    sources: Sequence[Source], *, fps: int, aspect: str, tail_s: float, hold_s: float = 0.0
) -> Timeline:
    """The film: the shots of each clip, in order, each at least one image long."""
    cuts: list[Cut] = []
    for source in sources:
        most = int(source.seconds * fps + 1e-6)
        if most < len(source.shots):
            raise InvalidInput(f"le clip {source.unit_key} est trop court pour ses plans")
        marks = [min(round(b * fps), most) for b in _bounds(source, tail_s, hold_s)]
        for n in range(1, len(marks)):  # a clip cut early still shows each of its shots
            marks[n] = max(marks[n], marks[n - 1] + 1)
        for shot, start, end in zip(source.shots, marks, marks[1:], strict=False):
            cuts.append(
                Cut(
                    shot_id=shot.shot_id,
                    key=shot.key,
                    unit_key=source.unit_key,
                    take_id=source.take_id,
                    asset_id=source.asset_id,
                    sha256=source.sha256,
                    start=start,
                    frames=end - start,
                    lines=shot.lines,
                    seconds=source.seconds,
                )
            )
    if not cuts:
        raise InvalidInput("il n’y a rien à monter")
    return Timeline(fps=fps, aspect=aspect, cuts=tuple(cuts))


# ---------------------------------------------------------------- OpenTimelineIO
def media_name(unit_key: str) -> str:
    """The file of a clip, beside the timeline."""
    return f"medias/{unit_key}.mp4"


def to_otio(
    timeline: Timeline, *, title: str, names: Mapping[str, str] | None = None
) -> otio.schema.Timeline:
    """Its images on a video track, their sound on a dialogue track, then a track for each kind
    of sound laid on it. `names`: the file of each media beside it, by sha256; a clip has that of
    its unit otherwise. The titles are markers: an editing program writes its own."""
    film = otio.schema.Timeline(name=title)
    film.metadata[SCHEMA] = {"aspect": timeline.aspect, "ending": timeline.ending}
    fps, named = timeline.fps, names or {}

    def reference(cut: Cut) -> otio.core.MediaReference:
        if cut.asset_id is None:
            assert cut.piece is not None
            return otio.schema.GeneratorReference(
                generator_kind="SolidColor", parameters={"color": cut.piece.colour}
            )
        whole = int(cut.seconds * fps + 1e-6) or cut.frames  # a still image lasts what it lasts
        return otio.schema.ExternalReference(
            target_url=named.get(cut.sha256) or media_name(cut.unit_key),
            available_range=_range(0, whole, fps),
        )

    def clip(cut: Cut) -> otio.schema.Clip:
        made = otio.schema.Clip(
            name=cut.key,
            media_reference=reference(cut),
            source_range=_range(cut.start, cut.frames, fps),
        )
        if cut.speed != 1:
            made.effects.append(otio.schema.LinearTimeWarp(time_scalar=cut.speed))
        made.metadata[SCHEMA] = {
            "shot_id": str(cut.shot_id) if cut.shot_id else None,
            "unit": cut.unit_key,
            "take_id": str(cut.take_id) if cut.take_id else None,
            "asset_id": str(cut.asset_id) if cut.asset_id else None,
            "sha256": cut.sha256,
            "seconds": cut.seconds,
            "lines": [line.model_dump(mode="json") for line in cut.lines],
            "piece": cut.piece.model_dump(mode="json") if cut.piece else None,
        }
        return made

    images = otio.schema.Track(name="Image", kind=otio.schema.TrackKind.Video)
    for n, cut in enumerate(timeline.cuts):
        if n and cut.join.kind == "dissolve" and cut.join.frames:
            images.append(
                otio.schema.Transition(
                    transition_type=otio.schema.TransitionTypes.SMPTE_Dissolve,
                    in_offset=otio.opentime.RationalTime(0, fps),
                    out_offset=otio.opentime.RationalTime(cut.join.frames, fps),
                )
            )
        images.append(clip(cut))
    for title_ in timeline.titles:
        marker = otio.schema.Marker(
            name=title_.text, marked_range=_range(title_.at, title_.frames, fps)
        )
        marker.metadata[SCHEMA] = title_.model_dump(mode="json")
        images.markers.append(marker)
    film.tracks.append(images)
    lines = otio.schema.Track(name="Dialogues", kind=otio.schema.TrackKind.Audio)
    for cut in timeline.cuts:
        silent = not cut.moves or (cut.piece is not None and cut.piece.volume <= 0)
        lines.append(
            otio.schema.Gap(source_range=_range(0, cut.frames, fps)) if silent else clip(cut)
        )
    film.tracks.append(lines)
    for name, kinds in _TRACKS.items():
        for track in _laid(name, [x for x in timeline.sounds if x.sound.kind in kinds], fps, named):
            film.tracks.append(track)
    return film


_TRACKS: dict[str, tuple[str, ...]] = {
    "Ambiance": ("ambience",),
    "Musique": ("music",),
    "Bruitages et voix": ("effect", "voice"),
}


def _laid(
    name: str, sounds: Sequence[Laid], fps: int, names: Mapping[str, str]
) -> list[otio.schema.Track]:
    """As many tracks as needed for no sound to hide another; one at least."""
    tracks = [otio.schema.Track(name=name, kind=otio.schema.TrackKind.Audio)]
    ends = [0]
    for laid in sorted(sounds, key=lambda x: x.sound.at):
        s = laid.sound
        n = next((i for i, end in enumerate(ends) if end <= s.at), None)
        if n is None:
            n = len(tracks)
            tracks.append(
                otio.schema.Track(name=f"{name} {n + 1}", kind=otio.schema.TrackKind.Audio)
            )
            ends.append(0)
        if s.at > ends[n]:
            tracks[n].append(otio.schema.Gap(source_range=_range(0, s.at - ends[n], fps)))
        made = otio.schema.Clip(
            name=s.label or name,
            media_reference=otio.schema.ExternalReference(
                target_url=names.get(laid.sha256, ""),
                available_range=_range(0, int(laid.seconds * fps + 1e-6), fps),
            ),
            source_range=_range(s.start, s.frames, fps),
        )
        made.metadata[SCHEMA] = {
            "sound": s.model_dump(mode="json"),
            "sha256": laid.sha256,
            "seconds": laid.seconds,
        }
        tracks[n].append(made)
        ends[n] = s.at + s.frames
    return tracks


def _range(start: int, frames: int, fps: int) -> otio.opentime.TimeRange:
    return otio.opentime.TimeRange(
        otio.opentime.RationalTime(start, fps), otio.opentime.RationalTime(frames, fps)
    )


def write_otio(film: otio.schema.Timeline) -> str:
    text: str = otio.adapters.write_to_string(film, "otio_json")
    return text


def read_otio(text: str) -> Timeline:
    """The timeline a file holds, as `to_otio` wrote it."""
    film = otio.adapters.read_from_string(text, "otio_json")
    video = next(t for t in film.tracks if t.kind == otio.schema.TrackKind.Video)
    cuts = []
    fps = 24
    for clip in video.find_clips():
        about = _plain(clip.metadata[SCHEMA])
        fps = round(clip.source_range.start_time.rate)
        cuts.append(
            Cut(
                shot_id=_uuid(about["shot_id"]),
                key=clip.name,
                unit_key=about["unit"],
                take_id=_uuid(about["take_id"]),
                asset_id=_uuid(about["asset_id"]),
                sha256=about["sha256"],
                start=round(clip.source_range.start_time.value),
                frames=round(clip.source_range.duration.value),
                lines=tuple(DialogueLine.model_validate(line) for line in about.get("lines", [])),
                seconds=about.get("seconds", 0),
                piece=Piece.model_validate(about["piece"]) if about.get("piece") else None,
            )
        )
    laid = [
        Laid(Sound.model_validate(about["sound"]), about["sha256"], about["seconds"])
        for track in film.tracks
        if track.kind == otio.schema.TrackKind.Audio
        for clip in track.find_clips()
        if "sound" in (about := _plain(clip.metadata[SCHEMA]))
    ]
    return Timeline(
        fps=fps,
        aspect=str(film.metadata[SCHEMA]["aspect"]),
        cuts=tuple(cuts),
        sounds=tuple(laid),
        titles=tuple(Title.model_validate(_plain(m.metadata[SCHEMA])) for m in video.markers),
        ending=int(film.metadata[SCHEMA].get("ending", 0)),
    )


def _uuid(value: str | None) -> UUID | None:
    return UUID(value) if value else None


def _plain(value: Any) -> Any:
    """OTIO hands back its own dictionaries and vectors."""
    if hasattr(value, "items"):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, str) or not hasattr(value, "__iter__"):
        return value
    return [_plain(v) for v in value]


__all__ = [
    "Cut",
    "Laid",
    "Run",
    "Source",
    "SourceShot",
    "Timeline",
    "edit",
    "media_name",
    "read_otio",
    "to_otio",
    "write_otio",
]
