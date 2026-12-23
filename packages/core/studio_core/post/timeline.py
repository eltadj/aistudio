"""The timeline of an episode (docs/plan.md 18; ticket M8-01): for each shot, which part of
which clip, to the image.

Everything is counted in images of the film, so that nothing drifts from one cut to the next:
the film lasts exactly the sum of its shots. A clip is longer than its shots (a model gives
whole seconds): its end is cut off, unless somebody is still speaking.

`to_otio` writes it as an OpenTimelineIO file, which an editing program opens; `read_otio`
reads it back.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import opentimelineio as otio

from studio_core.errors import InvalidInput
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


@dataclass(frozen=True)
class Cut:
    """A shot in the film: `frames` images of a clip from `start`."""

    shot_id: UUID
    key: str
    unit_key: str
    take_id: UUID
    asset_id: UUID
    sha256: str
    start: int
    frames: int
    lines: tuple[DialogueLine, ...] = ()

    @property
    def end(self) -> int:
        return self.start + self.frames


@dataclass(frozen=True)
class Run:
    """Cuts that follow each other in the same clip: one piece of it."""

    asset_id: UUID
    sha256: str
    start: int
    frames: int


@dataclass(frozen=True)
class Timeline:
    fps: int
    aspect: str
    cuts: tuple[Cut, ...]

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

    def start_of(self, shot_id: UUID) -> int | None:
        for cut, at in zip(self.cuts, self.starts(), strict=True):
            if cut.shot_id == shot_id:
                return at
        return None

    def runs(self) -> list[Run]:
        found: list[Run] = []
        for cut in self.cuts:
            last = found[-1] if found else None
            if (
                last is not None
                and last.asset_id == cut.asset_id
                and last.start + last.frames == cut.start
            ):
                found[-1] = Run(last.asset_id, last.sha256, last.start, last.frames + cut.frames)
            else:
                found.append(Run(cut.asset_id, cut.sha256, cut.start, cut.frames))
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

    def inputs(self) -> dict[str, Any]:
        """What names it: the same cuts in the same clips make the same film."""
        return {
            "fps": self.fps,
            "aspect": self.aspect,
            "cuts": [[c.sha256, c.start, c.frames] for c in self.cuts],
        }


def _bounds(source: Source, tail_s: float) -> list[float]:
    """Where its shots start in the clip, then where the last one ends, in seconds."""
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
    return [*starts, min(end, source.seconds)]


def edit(sources: Sequence[Source], *, fps: int, aspect: str, tail_s: float) -> Timeline:
    """The film: the shots of each clip, in order, each at least one image long."""
    cuts: list[Cut] = []
    for source in sources:
        most = int(source.seconds * fps + 1e-6)
        if most < len(source.shots):
            raise InvalidInput(f"le clip {source.unit_key} est trop court pour ses plans")
        marks = [min(round(b * fps), most) for b in _bounds(source, tail_s)]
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
    timeline: Timeline, *, title: str, clip_seconds: dict[UUID, float]
) -> otio.schema.Timeline:
    """Its images on a video track, its sound on a dialogue track, an empty track for ambience."""
    film = otio.schema.Timeline(name=title)
    film.metadata[SCHEMA] = {"aspect": timeline.aspect}

    def clip(cut: Cut) -> otio.schema.Clip:
        made = otio.schema.Clip(
            name=cut.key,
            media_reference=otio.schema.ExternalReference(
                target_url=media_name(cut.unit_key),
                available_range=_range(
                    0, int(clip_seconds[cut.asset_id] * timeline.fps + 1e-6), timeline.fps
                ),
            ),
            source_range=_range(cut.start, cut.frames, timeline.fps),
        )
        made.metadata[SCHEMA] = {
            "shot_id": str(cut.shot_id),
            "unit": cut.unit_key,
            "take_id": str(cut.take_id),
            "asset_id": str(cut.asset_id),
            "sha256": cut.sha256,
            "lines": [line.model_dump(mode="json") for line in cut.lines],
        }
        return made

    for name, kind in (
        ("Image", otio.schema.TrackKind.Video),
        ("Dialogues", otio.schema.TrackKind.Audio),
        ("Ambiance", otio.schema.TrackKind.Audio),
    ):
        track = otio.schema.Track(name=name, kind=kind)
        if name != "Ambiance":
            track.extend(clip(cut) for cut in timeline.cuts)
        film.tracks.append(track)
    return film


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
    for clip in video:
        about = clip.metadata[SCHEMA]
        fps = round(clip.source_range.start_time.rate)
        cuts.append(
            Cut(
                shot_id=UUID(about["shot_id"]),
                key=clip.name,
                unit_key=about["unit"],
                take_id=UUID(about["take_id"]),
                asset_id=UUID(about["asset_id"]),
                sha256=about["sha256"],
                start=round(clip.source_range.start_time.value),
                frames=round(clip.source_range.duration.value),
                lines=tuple(
                    DialogueLine.model_validate(_plain(line)) for line in about.get("lines", [])
                ),
            )
        )
    return Timeline(fps=fps, aspect=str(film.metadata[SCHEMA]["aspect"]), cuts=tuple(cuts))


def _plain(value: Any) -> Any:
    """OTIO hands back its own dictionaries and vectors."""
    if hasattr(value, "items"):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, str) or not hasattr(value, "__iter__"):
        return value
    return [_plain(v) for v in value]


__all__ = [
    "Cut",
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
