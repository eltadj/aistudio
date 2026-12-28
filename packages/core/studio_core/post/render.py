"""An episode made by FFmpeg, from its timeline (docs/plan.md 18, ADR 0015; tickets M8-02 and
M8-04).

    pieces    each stretch of a clip, cut to the image, with the frame, the colours, the speed
              and the fades a person asked for (ADR 0026)
    film      the pieces one after the other, and everything that is heard, mixed to the sample
    render    a file of a profile: its size, its subtitles, one of its openings

The images of the film are encoded once per profile. An opening changes only what comes before
the body, so each file is the opening, then the same body, joined without encoding again.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from studio_core.errors import MediaError
from studio_core.ir.edit import Title
from studio_core.media import MediaTools
from studio_core.media.framing import framed
from studio_core.media.synth import wav_bytes
from studio_core.post import grade
from studio_core.post.captions import Caption, ass
from studio_core.post.mix import SAMPLE_RATE, Mixer, strips
from studio_core.post.timeline import Cut, Run, Timeline

if TYPE_CHECKING:
    from studio_core.config import PostConfig, ProfileConfig

FONTS = Path(__file__).parent / "fonts"
# Colours made in red, green and blue, written as those of a film.
_FILM_COLOURS = ("scale=out_color_matrix=bt709:out_range=tv",)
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
    titles: tuple[Title, ...] = ()  # written by a person: on every file, subtitles or not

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
    async def film(
        self,
        timeline: Timeline,
        files: Mapping[str, Path],
        work: Path,
        captions: Sequence[Caption] = (),
    ) -> Film:
        """The film of the timeline. `files`: its clips, images and sounds, by sha256.
        `captions`: when somebody speaks, for the music that gives way."""
        images = [await self._piece(timeline, run, files, work) for run in timeline.runs()]
        film = work / "film.mp4"
        await self._join(images, film)
        mixer = Mixer(timeline, captions, self.config.table)
        for strip in strips(timeline, self.config):
            heard = await self.media.sound(
                files[strip.source],
                start_s=strip.start,
                # A loop needs the whole of its file, to start it again.
                seconds=None if strip.loop else strip.seconds,
                speed=strip.speed,
                sample_rate=SAMPLE_RATE,
            )
            await asyncio.to_thread(mixer.add, strip, heard)
        mixed = await asyncio.to_thread(mixer.pcm)
        sound = work / "sound.wav"
        await asyncio.to_thread(
            sound.write_bytes, wav_bytes(mixed, sample_rate=SAMPLE_RATE, channels=2)
        )
        return Film(film, sound, timeline.frames, timeline.fps, timeline.aspect, timeline.titles)

    async def _piece(
        self, timeline: Timeline, run: Run, files: Mapping[str, Path], work: Path
    ) -> Path:
        """The images of a piece, and how it takes the place of the one before."""
        fps, cuts = timeline.fps, timeline.cuts
        first, last = run.first == 0, run.last == len(cuts) - 1
        source, looks = self._seen(run.cut, run.cut.start, timeline, files)
        inputs, graph = source, [f"[0:v]{','.join(looks)}[a]"]
        name, join = "a", run.cut.join
        mixed = min(join.frames, run.frames)
        if join.kind == "dissolve" and mixed and not first:
            before = cuts[run.first - 1]
            # The one before goes on under this one: what is left of it, else its last image.
            source, looks = self._seen(before, before.end, timeline, files)
            inputs = [*inputs, *source]
            graph += [
                f"[1:v]{','.join(looks)},trim=end_frame={mixed + 1},setpts=PTS-STARTPTS[b]",
                f"[b][a]xfade=transition=fade:duration={mixed / fps:.6f}:offset=0[x]",
            ]
            name = "x"
        ends = []
        if join.kind in ("black", "white") and mixed:
            rise = mixed if first else (mixed + 1) // 2
            ends.append(f"fade=t=in:s=0:n={rise}:color={join.kind}")
        after = None if last else cuts[run.last + 1].join
        if after is not None and after.kind in ("black", "white") and after.frames:
            fall = min(after.frames // 2, run.frames)
            ends.append(f"fade=t=out:s={run.frames - fall}:n={max(fall, 1)}:color={after.kind}")
        if last and timeline.ending:
            dark = min(timeline.ending, run.frames)
            ends.append(f"fade=t=out:s={run.frames - dark}:n={dark}:color=black")
        ends += ["format=yuv420p", "setsar=1"]
        graph.append(f"[{name}]{','.join(ends)}[out]")
        dst = work / f"piece-{run.first:03d}.mp4"
        await self._ffmpeg(
            *(*inputs, "-an", "-filter_complex", ";".join(graph), "-map", "[out]"),
            *("-frames:v", str(run.frames), "-c:v", "libx264"),
            *("-preset", self.config.working.preset, "-crf", str(self.config.working.crf)),
            *(*_BT709, "-video_track_timescale", str(fps * 512), str(dst)),
        )
        return dst

    def _seen(
        self, cut: Cut, start: float, timeline: Timeline, files: Mapping[str, Path]
    ) -> tuple[list[str], list[str]]:
        """What FFmpeg reads for a cut, from this image of its clip, then how it is shown."""
        fps, piece = timeline.fps, cut.piece
        width, height = frame_of(timeline.aspect, self.config.working.short_side_px)
        kind = piece.kind if piece else "clip"
        endless = "tpad=stop=-1:stop_mode=clone"
        if kind == "colour":
            assert piece is not None
            plain = f"color=c=0x{piece.colour[1:]}:s={width}x{height}:r={fps},format=rgb24"
            return ["-f", "lavfi", "-i", plain], [*_FILM_COLOURS, "format=yuv420p"]
        # A gap of any size fills the frame.
        gap = self.media.config.frame_gap if piece is None or piece.view.fit == "whole" else 1e9
        looks = []
        if kind == "image":
            source = ["-i", str(files[cut.sha256])]
            looks += ["format=rgb24", framed(width, height, gap), *_FILM_COLOURS, "format=yuv420p"]
        else:
            last = max(int(cut.seconds * fps + 1e-6) - 1, 0) if cut.seconds else start
            at = min(start, last)
            # Asked for a little early: the image that starts there is the first one kept.
            early = [] if at <= 0 else ["-ss", f"{(at - 0.25) / fps:.6f}"]
            source = [*early, "-i", str(files[cut.sha256])]
            looks.append(framed(width, height, gap))
            if cut.speed != 1:
                looks.append(f"setpts=(PTS-STARTPTS)/{cut.speed:g}")
            looks += [f"fps={fps}", "format=yuv420p"]
        if piece is not None and piece.view.zoom > 1:
            v = piece.view
            looks.append(
                f"crop=iw/{v.zoom:g}:ih/{v.zoom:g}:(iw-ow)*{(1 + v.x) / 2:.6f}"
                f":(ih-oh)*{(1 + v.y) / 2:.6f}"
            )
            looks.append(f"scale={width}:{height}:flags=lanczos")
        if piece is not None:
            looks += grade.filters(piece.grade)
        if kind == "image":  # read and framed once, then shown again and again
            looks += ["loop=loop=-1:size=1:start=0", f"setpts=N/({fps}*TB)", f"fps={fps}"]
        return source, [*looks, endless, "setsar=1"]

    async def _sound(
        self, source: Path, start_s: float, frames: int, fps: int, work: Path, n: int
    ) -> Path:
        """A stretch of the sound of the film, to the sample. It comes in and goes out in a few
        milliseconds, so that it never clicks."""
        samples = frames * SAMPLE_RATE // fps
        fade = min(self.config.fade_ms / 1000, frames / fps / 4)
        out = work / f"piece-{n:03d}.wav"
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
                f"{framed(int(width or 0), int(height or 0), self.media.config.frame_gap)},"
                f"fps={fps},tpad=stop=-1:stop_mode=clone,trim={keep},setpts=PTS-STARTPTS,"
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
        name = f"{profile.short_side_px}-{'sub' if profile.captions else 'clean'}"
        said = captions if profile.captions else ()
        if said or film.titles:
            drawn = work / f"{name}.ass"
            text = ass(
                said,
                self.config.captions,
                width=width,
                height=height,
                titles=film.titles,
                fps=film.fps,
            )
            await asyncio.to_thread(drawn.write_text, text, "utf-8")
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
