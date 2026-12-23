"""An episode made by FFmpeg, from its timeline (docs/plan.md 18, ADR 0015; tickets M8-02 and
M8-04).

    pieces    each stretch of a clip, cut to the image, and its sound to the sample
    film      the pieces one after the other: images, and a sound at the level asked for
    render    a file of a profile: its size, its subtitles, one of its openings

The images of the film are encoded once per profile. An opening changes only what comes before
the body, so each file is the opening, then the same body, joined without encoding again.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from studio_core.errors import MediaError
from studio_core.media import MediaTools
from studio_core.post.captions import Caption, ass
from studio_core.post.timeline import Timeline

if TYPE_CHECKING:
    from studio_core.config import PostConfig, ProfileConfig

SAMPLE_RATE = 48_000
FONTS = Path(__file__).parent / "fonts"
_BT709 = ("-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709")


def even(value: float) -> int:
    return round(value / 2) * 2


def frame_of(aspect: str, short_side: int) -> tuple[int, int]:
    """The even width and height of this shape."""
    w, h = (int(n) for n in aspect.split(":"))
    long_side = even(short_side * max(w, h) / min(w, h))
    return (long_side, short_side) if w > h else (short_side, long_side)


@dataclass(frozen=True)
class Loudness:
    """What the first pass of `loudnorm` measures."""

    integrated: float
    peak: float
    spread: float
    threshold: float
    offset: float


@dataclass(frozen=True)
class Film:
    """The images and the sound of an episode, before any file is made of them."""

    images: Path
    sound: Path
    frames: int
    fps: int
    aspect: str

    @property
    def seconds(self) -> float:
        return self.frames / self.fps


@dataclass(frozen=True)
class Opening:
    """How a file starts. `teaser`: images of the film shown before it. `zoom`: its first
    `frames` images seen closer."""

    frames: int = 0
    zoom: float = 1.0
    teaser: int | None = None  # the first image of the moment shown before the film


class Renderer:
    def __init__(self, media: MediaTools, config: PostConfig) -> None:
        self.media = media
        self.config = config

    async def _ffmpeg(self, *args: str) -> bytes:
        return await self.media.ffmpeg(*args)

    # ------------------------------------------------------------------ pieces
    async def film(self, timeline: Timeline, clips: dict[str, Path], work: Path) -> Film:
        """The film of the timeline. `clips`: their files, by sha256."""
        fps = timeline.fps
        width, height = frame_of(timeline.aspect, self.config.working.short_side_px)
        images, sounds = [], []
        for n, run in enumerate(timeline.runs()):
            source = clips[run.sha256]
            # Asked for a little early: the image that starts there is the first one kept.
            at = [] if run.start == 0 else ["-ss", f"{run.start / fps - 0.25 / fps:.6f}"]
            piece = work / f"piece-{n:03d}.mp4"
            await self._ffmpeg(
                *at,
                *("-i", str(source), "-an", "-vf"),
                f"scale={width}:{height}:force_original_aspect_ratio=decrease:flags=lanczos,"
                f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps},"
                "tpad=stop=-1:stop_mode=clone,format=yuv420p",
                *("-frames:v", str(run.frames), "-c:v", "libx264"),
                *("-preset", self.config.working.preset, "-crf", str(self.config.working.crf)),
                *(*_BT709, "-video_track_timescale", str(fps * 512), str(piece)),
            )
            images.append(piece)
            sounds.append(await self._sound(source, run.start / fps, run.frames, fps, work, n))
        film = work / "film.mp4"
        await self._join(images, film)
        sound = work / "sound.wav"
        await self._join(sounds, sound)
        return Film(film, sound, timeline.frames, fps, timeline.aspect)

    async def _sound(
        self, source: Path, start_s: float, frames: int, fps: int, work: Path, n: int
    ) -> Path:
        """The sound of a piece, exactly as long as its images; silence when it has none. It
        comes in and goes out in a few milliseconds, so that a cut never clicks."""
        samples = frames * SAMPLE_RATE // fps
        fade = min(self.config.fade_ms / 1000, frames / fps / 4)
        out = work / f"piece-{n:03d}.wav"
        info = await self.media.probe(source)
        if not info.has_audio:
            await self._ffmpeg(
                *("-f", "lavfi", "-i", f"anullsrc=r={SAMPLE_RATE}:cl=stereo"),
                *("-af", f"atrim=end_sample={samples}", "-c:a", "pcm_s16le", str(out)),
            )
            return out
        await self._ffmpeg(
            *("-ss", f"{start_s:.6f}", "-i", str(source), "-vn", "-af"),
            f"aresample={SAMPLE_RATE}:async=1:first_pts=0,"
            f"aformat=sample_fmts=s16:channel_layouts=stereo,apad,atrim=end_sample={samples},"
            f"afade=t=in:d={fade:.4f},afade=t=out:st={frames / fps - fade:.4f}:d={fade:.4f}",
            *("-c:a", "pcm_s16le", str(out)),
        )
        return out

    async def _join(self, parts: Sequence[Path], dst: Path) -> Path:
        """Files of the same format one after the other, as they are."""
        listing = dst.with_suffix(".txt")
        text = "".join(f"file '{p.name}'\n" for p in parts)
        await asyncio.to_thread(listing.write_text, text, "utf-8")
        await self._ffmpeg(
            *("-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(dst))
        )
        return dst

    # ------------------------------------------------------------------ the sound
    async def measure(self, sound: Path) -> Loudness | None:
        """How loud it is; None when there is nothing to hear."""
        c = self.config.loudness
        said = await self.media.ffmpeg_says(
            *("-i", str(sound), "-af"),
            f"loudnorm=I={c.target_lufs}:TP={c.peak_dbtp}:LRA={c.range_lu}:print_format=json",
            *("-f", "null", "-"),
        )
        start = said.rfind("{")
        try:
            found = json.loads(said[start : said.rfind("}") + 1])
            values = [
                float(found[k])
                for k in ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset")
            ]
        except (ValueError, KeyError) as exc:
            raise MediaError("ffmpeg did not say how loud the sound is") from exc
        if values[0] < -69 or values[1] == float("-inf"):  # the gate of the measure: silence
            return None
        return Loudness(*values)

    async def level(self, sound: Path, dst: Path, samples: int) -> Path:
        """The sound at the level of the platforms, measured first, then corrected."""
        c = self.config.loudness
        found = await self.measure(sound)
        keep = f"aresample={SAMPLE_RATE},apad,atrim=end_sample={samples}"
        if found is not None:
            keep = (
                f"loudnorm=I={c.target_lufs}:TP={c.peak_dbtp}:LRA={c.range_lu}"
                f":measured_I={found.integrated}:measured_TP={found.peak}"
                f":measured_LRA={found.spread}:measured_thresh={found.threshold}"
                f":offset={found.offset}:linear=true,{keep}"
            )
        await self._ffmpeg(
            *("-i", str(sound), "-af", keep, "-ar", str(SAMPLE_RATE)),
            *("-c:a", "pcm_s16le", str(dst)),
        )
        return dst

    async def dub(self, clip: Path, lines: Sequence[tuple[Path, float, float]], dst: Path) -> Path:
        """A clip whose words are said again: each sound (its file, from, to, in seconds)
        replaces what was heard then, with short fades. The images are not touched."""
        fade = self.config.fade_ms / 1000
        inputs: list[str] = ["-i", str(clip)]
        for path, _, _ in lines:
            inputs += ["-i", str(path)]
        info = await self.media.probe(clip)
        seconds = (info.duration_ms or 0) / 1000
        quiet = "*".join(
            # 1 outside the stretch, 0 inside, and a slope of `fade` on each side of it
            f"min(1,max(0,max(({a:.3f}-t)/{fade},(t-{b:.3f})/{fade})))"
            for _, a, b in lines
        )
        bed = "[0:a]" if info.has_audio else f"anullsrc=r={SAMPLE_RATE}:cl=stereo,"
        graph = [
            f"{bed}aresample={SAMPLE_RATE},aformat=channel_layouts=stereo,"
            f"atrim=duration={seconds:.3f},volume='{quiet or 1}':eval=frame[bed]"
        ]
        for n, (_, start, end) in enumerate(lines, start=1):
            length = max(end - start, 2 * fade)
            graph.append(
                f"[{n}:a]aresample={SAMPLE_RATE},aformat=channel_layouts=stereo,"
                f"atrim=duration={length:.3f},afade=t=in:d={fade},"
                f"afade=t=out:st={length - fade:.4f}:d={fade},"
                f"adelay={round(start * 1000)}:all=1[l{n}]"
            )
        voices = "".join(f"[l{n}]" for n in range(1, len(lines) + 1))
        graph.append(f"[bed]{voices}amix=inputs={len(lines) + 1}:duration=first:normalize=0[out]")
        await self._ffmpeg(
            *(*inputs, "-filter_complex", ";".join(graph), "-map", "0:v", "-map", "[out]"),
            *("-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(dst)),
        )
        return dst

    async def assemble(
        self, parts: Sequence[tuple[Path, float, float]], dst: Path, *, like: int = 0
    ) -> Path:
        """Stretches of clips (file, from, to, in seconds) as one clip of the size and the pace
        of one of them, `like`: a shot put back in its clip, an end made again, a beginning kept
        (M6)."""
        first = await self.media.probe(parts[like][0])
        fps, width, height = first.fps or self.config.fps, first.width, first.height
        fade = self.config.fade_ms / 1000
        inputs: list[str] = []
        graph: list[str] = []
        for n, (path, start, end) in enumerate(parts):
            inputs += ["-i", str(path)]
            length = max(round((end - start) * float(fps)), 1) / float(fps)
            keep = f"duration={length:.6f}"
            graph.append(
                f"[{n}:v]trim=start={start:.6f}:end={end:.6f},setpts=PTS-STARTPTS,"
                f"scale={width}:{height}:force_original_aspect_ratio=decrease:flags=lanczos,"
                f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps},"
                f"tpad=stop=-1:stop_mode=clone,trim={keep},setpts=PTS-STARTPTS,"
                f"format=yuv420p[v{n}]"
            )
            info = await self.media.probe(path)
            heard = (
                f"[{n}:a]atrim=start={start:.6f}:end={end:.6f},asetpts=PTS-STARTPTS,"
                if info.has_audio
                else f"anullsrc=r={SAMPLE_RATE}:cl=stereo,"
            )
            graph.append(
                f"{heard}aresample={SAMPLE_RATE},aformat=channel_layouts=stereo,apad,"
                f"atrim={keep},asetpts=PTS-STARTPTS,afade=t=in:d={fade},"
                f"afade=t=out:st={max(length - fade, 0):.4f}:d={fade}[a{n}]"
            )
        chain = "".join(f"[v{n}][a{n}]" for n in range(len(parts)))
        graph.append(f"{chain}concat=n={len(parts)}:v=1:a=1[v][a]")
        await self._ffmpeg(
            *(*inputs, "-filter_complex", ";".join(graph), "-map", "[v]", "-map", "[a]"),
            *("-c:v", "libx264", "-preset", self.config.working.preset),
            *("-crf", str(self.config.working.crf), *_BT709, "-r", str(fps)),
            *("-c:a", "aac", "-b:a", "192k", "-map_metadata", str(like), "-movflags", "+faststart"),
            str(dst),
        )
        return dst

    # ------------------------------------------------------------------ the files
    async def render(
        self,
        film: Film,
        profile: ProfileConfig,
        openings: dict[str, Opening],
        captions: Sequence[Caption],
        work: Path,
        *,
        head: Opening | None = None,
    ) -> dict[str, Path]:
        """One file per opening, in this profile. `head`: the longest opening to come, so that
        files asked for one by one share the same body."""
        width, height = frame_of(film.aspect, profile.short_side_px)
        drawn = None
        if profile.captions and captions:
            drawn = work / f"{profile.short_side_px}.ass"
            text = ass(captions, self.config.captions, width=width, height=height)
            await asyncio.to_thread(drawn.write_text, text, "utf-8")
        name = f"{profile.short_side_px}-{'sub' if drawn else 'clean'}"
        frames_apart = [o.frames for o in [*openings.values(), *([head] if head else [])]]
        apart = min(max(frames_apart, default=0), film.frames)

        async def part(label: str, start: int, frames: int, zoom: float = 1.0) -> Path:
            """`frames` images of the film from `start`, encoded for this profile."""
            dst = work / f"{name}-{label}.mp4"
            if dst.exists():
                return dst
            at = [] if start == 0 else ["-ss", f"{(start - 0.25) / film.fps:.6f}"]
            looks = []
            if zoom > 1:  # closer, a little above the middle: that is where faces are
                looks.append(f"crop=iw/{zoom}:ih/{zoom}:(iw-ow)/2:(ih-oh)*0.35")
            looks += [f"scale={width}:{height}:flags=lanczos", "setsar=1"]
            if drawn is not None:
                looks += [
                    f"setpts=PTS-STARTPTS+{start / film.fps:.6f}/TB",
                    f"ass=filename='{drawn}':fontsdir='{FONTS}'",
                ]
            looks += ["setpts=PTS-STARTPTS", "format=yuv420p"]
            await self._ffmpeg(
                *(*at, "-i", str(film.images), "-an", "-vf", ",".join(looks)),
                *("-frames:v", str(frames), "-c:v", "libx264", "-profile:v", "high"),
                *("-preset", profile.preset, "-crf", str(profile.crf), "-r", str(film.fps)),
                *(*_BT709, "-video_track_timescale", str(film.fps * 512), str(dst)),
            )
            return dst

        body = [await part("body", apart, film.frames - apart)] if apart < film.frames else []
        found = {}
        for label, opening in openings.items():
            parts, frames, sound = [], film.frames, film.sound
            if opening.teaser is not None:
                parts.append(await part("teaser", opening.teaser, opening.frames))
                frames += opening.frames
                sound = await self._tease(film, opening, work)
            if apart:
                closer = opening.zoom > 1
                parts.append(
                    await part(f"open-{'close' if closer else 'plain'}", 0, apart, opening.zoom)
                )
            silent = work / f"{name}-{label}-images.mp4"
            await self._join([*parts, *body], silent)
            heard = work / f"level-{sound.stem}.wav"
            if not heard.exists():
                await self.level(sound, heard, frames * SAMPLE_RATE // film.fps)
            found[label] = await self._mux(silent, heard, profile, work / f"{name}-{label}.mp4")
        return found

    async def _tease(self, film: Film, opening: Opening, work: Path) -> Path:
        """The sound of the moment, then that of the film."""
        assert opening.teaser is not None
        dst = work / f"tease-{opening.teaser}.wav"
        if not dst.exists():
            taken = await self._sound(
                film.sound, opening.teaser / film.fps, opening.frames, film.fps, work, 999
            )
            await self._join([taken, film.sound], dst)
        return dst

    async def _mux(self, images: Path, sound: Path, profile: ProfileConfig, dst: Path) -> Path:
        await self._ffmpeg(
            *("-i", str(images), "-i", str(sound), "-map", "0:v", "-map", "1:a"),
            *("-c:v", "copy", "-c:a", "aac", "-b:a", f"{profile.audio_kbps}k"),
            *("-ar", str(SAMPLE_RATE), "-movflags", "+faststart", str(dst)),
        )
        return dst


__all__ = ["FONTS", "SAMPLE_RATE", "Film", "Loudness", "Opening", "Renderer", "frame_of"]
