"""Media probe (ffprobe) and thumbnails (ffmpeg), run as subprocesses (docs/plan.md, §4).

`parse_probe` is pure and unit-tested on ffprobe JSON; `MediaTools` runs the binaries with
the timeouts of `config/assets.yaml`.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
from collections.abc import Sequence
from contextlib import suppress
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from weakref import WeakKeyDictionary

from studio_core.config import MediaConfig
from studio_core.errors import MediaError
from studio_core.media.framing import framed

_FPS_QUANTUM = Decimal("0.001")
_MAX_FPS = Decimal("999.999")  # numeric(6,3)
# Encoding leaves the processor to the server first: on a small machine it would else be late
# to answer a person, or to tell Temporal that it is alive.
NICENESS = 10


@dataclass(frozen=True, slots=True)
class MediaInfo:
    """What the `assets` row records. Dimensions are as displayed (rotation applied)."""

    format_name: str
    width: int | None = None
    height: int | None = None
    duration_ms: int | None = None
    fps: Decimal | None = None
    video_codec: str | None = None
    audio_codec: str | None = None
    audio_sample_rate: int | None = None
    audio_channels: int | None = None
    rotation: int = 0

    @property
    def has_video(self) -> bool:
        return self.video_codec is not None

    @property
    def has_audio(self) -> bool:
        return self.audio_codec is not None

    @property
    def is_still(self) -> bool:
        """A single picture: a video stream and no duration."""
        return self.has_video and self.duration_ms is None

    def to_meta(self) -> dict[str, Any]:
        meta: dict[str, Any] = {"format": self.format_name}
        if self.video_codec:
            meta["video_codec"] = self.video_codec
        if self.rotation:
            meta["rotation"] = self.rotation
        if self.audio_codec:
            meta["audio"] = {
                "codec": self.audio_codec,
                "sample_rate": self.audio_sample_rate,
                "channels": self.audio_channels,
            }
        return meta


def _float(value: object) -> float | None:
    try:
        number = float(str(value))
    except (TypeError, ValueError):
        return None
    return number if number >= 0 else None


def _rate(value: object) -> Decimal | None:
    """`24000/1001` → 23.976; `0/0`, missing or absurd → None."""
    if not isinstance(value, str) or "/" not in value:
        return None
    num, _, den = value.partition("/")
    try:
        rate = Decimal(num) / Decimal(den)
    except (InvalidOperation, ZeroDivisionError):
        return None
    if rate <= 0 or rate > _MAX_FPS:
        return None
    return rate.quantize(_FPS_QUANTUM, rounding=ROUND_HALF_UP)


def _rotation(stream: dict[str, Any]) -> int:
    for side in stream.get("side_data_list") or []:
        if "rotation" in side:
            return int(float(side["rotation"])) % 360
    rotate = (stream.get("tags") or {}).get("rotate")
    return int(float(rotate)) % 360 if rotate is not None else 0


def parse_probe(data: dict[str, Any]) -> MediaInfo:
    """`ffprobe -print_format json -show_format -show_streams` output → `MediaInfo`."""
    streams: list[dict[str, Any]] = data.get("streams") or []
    fmt: dict[str, Any] = data.get("format") or {}
    video = next(
        (
            s
            for s in streams
            if s.get("codec_type") == "video"
            and not (s.get("disposition") or {}).get("attached_pic")
        ),
        None,
    )
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if video is None and audio is None:
        raise MediaError("no audio or video stream")

    seconds = _float(fmt.get("duration"))
    if seconds is None:
        durations = [d for s in streams if (d := _float(s.get("duration"))) is not None]
        seconds = max(durations) if durations else None
    if fmt.get("format_name") == "image2":  # FFmpeg reads a JPEG as one image of a film at 25/s
        seconds = None
    duration_ms = round(seconds * 1000) if seconds is not None else None

    width = height = None
    fps = None
    rotation = 0
    if video is not None:
        width, height = video.get("width"), video.get("height")
        rotation = _rotation(video)
        if rotation in (90, 270) and width and height:
            width, height = height, width
        if duration_ms is not None:  # still pictures report a meaningless 25/1
            fps = _rate(video.get("avg_frame_rate")) or _rate(video.get("r_frame_rate"))

    sample_rate = audio.get("sample_rate") if audio else None
    return MediaInfo(
        format_name=str(fmt.get("format_name") or "unknown"),
        width=int(width) if width else None,
        height=int(height) if height else None,
        duration_ms=duration_ms,
        fps=fps,
        video_codec=video.get("codec_name") if video else None,
        audio_codec=audio.get("codec_name") if audio else None,
        audio_sample_rate=int(sample_rate) if sample_rate else None,
        audio_channels=audio.get("channels") if audio else None,
        rotation=rotation,
    )


def _nonempty_file(path: Path) -> bool:
    return path.is_file() and path.stat().st_size > 0


_places: WeakKeyDictionary[asyncio.AbstractEventLoop, dict[tuple[str, int], asyncio.Semaphore]]
_places = WeakKeyDictionary()


def _place(kind: str, at_once: int) -> asyncio.Semaphore:
    """Shared by everything the process runs, whatever `MediaTools` asks."""
    of_loop = _places.setdefault(asyncio.get_running_loop(), {})
    return of_loop.setdefault((kind, at_once), asyncio.Semaphore(at_once))


async def _run_both(argv: list[str], timeout_s: float) -> tuple[bytes, bytes]:
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
    except FileNotFoundError as exc:
        raise MediaError(f"{argv[0]} is not installed", binary=argv[0]) from exc
    with suppress(ProcessLookupError, PermissionError):  # it may be done already
        os.setpriority(os.PRIO_PROCESS, proc.pid, NICENESS)
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout=timeout_s)
    except TimeoutError:
        proc.kill()
        await proc.wait()
        raise MediaError(f"{Path(argv[0]).name} timed out after {timeout_s:.0f}s") from None
    except asyncio.CancelledError:
        # A caller's own deadline: never leave the process running.
        proc.kill()
        await proc.wait()
        raise
    if proc.returncode != 0:
        message = err.decode("utf-8", "replace").strip().splitlines()
        raise MediaError(
            f"{Path(argv[0]).name} failed: {message[-1] if message else proc.returncode}"
        )
    return out, err


class MediaTools:
    def __init__(self, config: MediaConfig) -> None:
        self.config = config

    async def _quick(self, argv: list[str], timeout_s: float) -> bytes:
        """What the program wrote on its output."""
        async with _place("quick", self.config.quick_at_once):
            return (await _run_both(argv, timeout_s))[0]

    async def _film(self, *args: str) -> tuple[bytes, bytes]:
        """FFmpeg on whole films: the longest time it may take (`render_timeout_s`)."""
        async with _place("films", self.config.films_at_once):
            return await _run_both([self.config.ffmpeg, *args], self.config.render_timeout_s)

    async def probe(self, path: Path) -> MediaInfo:
        out = await self._quick(
            [
                self.config.ffprobe,
                "-v",
                "error",
                "-print_format",
                "json",
                "-show_format",
                "-show_streams",
                str(path),
            ],
            self.config.probe_timeout_s,
        )
        try:
            data = json.loads(out)
        except json.JSONDecodeError as exc:
            raise MediaError("ffprobe returned invalid JSON") from exc
        return parse_probe(data)

    async def comment(self, path: Path | str) -> str | None:
        """What a file says of itself, in its metadata."""
        out = await self._quick(
            [
                self.config.ffprobe,
                *("-v", "error", "-show_entries", "format_tags=comment", "-of", "json", str(path)),
            ],
            self.config.probe_timeout_s,
        )
        tags = json.loads(out).get("format", {}).get("tags", {})
        return next((str(v) for k, v in tags.items() if k.lower() == "comment"), None)

    async def silences(
        self, src: Path, *, under_db: float, at_least_s: float
    ) -> list[tuple[float, float]]:
        """When there is nothing to hear."""
        said = await self.ffmpeg_says(
            *("-i", str(src), "-vn"),
            *("-af", f"silencedetect=noise={under_db}dB:d={at_least_s}", "-f", "null", "-"),
        )
        starts = [max(float(v), 0.0) for v in re.findall(r"silence_start: (-?[\d.]+)", said)]
        ends = [float(v) for v in re.findall(r"silence_end: (-?[\d.]+)", said)]
        # A silence that lasts to the end of the file has no end in some versions of FFmpeg.
        return [(a, ends[n] if n < len(ends) else float("inf")) for n, a in enumerate(starts)]

    async def ffmpeg(self, *args: str) -> bytes:
        return (await self._film("-v", "error", "-nostdin", "-y", *args))[0]

    async def ffmpeg_says(self, *args: str) -> str:
        """What a measuring filter writes in FFmpeg's log."""
        _, err = await self._film("-hide_banner", "-nostats", "-nostdin", "-y", *args)
        return err.decode("utf-8", "replace")

    async def thumbnail(self, src: Path, dst: Path, info: MediaInfo) -> None:
        """JPEG of the middle frame (the picture itself for a still), fitted in a square of
        `thumbnail_max_px` without enlarging. The frame goes through RGB, read with the colour
        matrix the source is tagged with, so the JPEG keeps its colours."""
        if not info.has_video:
            raise MediaError("no picture to make a thumbnail from")
        side = self.config.thumbnail_max_px
        seek = []
        if info.duration_ms:
            seek = ["-ss", f"{info.duration_ms / 2000:.3f}"]
        await self._quick(
            [
                self.config.ffmpeg,
                "-v",
                "error",
                "-nostdin",
                "-y",
                *seek,
                "-i",
                str(src),
                "-frames:v",
                "1",
                "-vf",
                f"scale='min(iw,{side})':'min(ih,{side})':force_original_aspect_ratio=decrease,"
                "format=rgb24",
                "-q:v",
                str(self.config.thumbnail_jpeg_q),
                "-f",
                "image2",
                "-c:v",
                "mjpeg",
                str(dst),
            ],
            self.config.thumbnail_timeout_s,
        )
        if not await asyncio.to_thread(_nonempty_file, dst):
            raise MediaError("ffmpeg produced no thumbnail")

    async def frame(self, src: Path, dst: Path, *, at_s: float) -> Path:
        """The image of a video at this time, whole, as a PNG; its last one when the time is
        past the end."""
        base = [self.config.ffmpeg, "-v", "error", "-nostdin", "-y"]
        one = ["-frames:v", "1", "-update", "1", str(dst)]
        seek = [*base, "-ss", f"{max(at_s, 0):.3f}", "-i", str(src), *one]
        await self._quick(seek, self.config.thumbnail_timeout_s)
        if not await asyncio.to_thread(_nonempty_file, dst):
            # Nothing left at that time: the last images, each one overwriting the one before.
            last = [*base, "-sseof", "-1", "-i", str(src), "-update", "1", str(dst)]
            await self._quick(last, self.config.thumbnail_timeout_s)
        if not await asyncio.to_thread(_nonempty_file, dst):
            raise MediaError("ffmpeg produced no image of the video")
        return dst

    async def still(self, src: Path, dst: Path, *, at_s: float, side_px: int) -> Path:
        """The image of a video at this time, as a JPEG that fits in a square of `side_px`."""
        whole = await self.frame(src, dst.with_suffix(".png"), at_s=at_s)
        await self._quick(
            [
                self.config.ffmpeg,
                *("-v", "error", "-nostdin", "-y", "-i", str(whole), "-frames:v", "1", "-vf"),
                f"scale='min(iw,{side_px})':'min(ih,{side_px})':"
                "force_original_aspect_ratio=decrease,format=rgb24",
                *("-q:v", str(self.config.thumbnail_jpeg_q), "-f", "image2", "-c:v", "mjpeg"),
                str(dst),
            ],
            self.config.thumbnail_timeout_s,
        )
        return dst

    async def raster(self, src: Path, width: int, height: int) -> bytes:
        """The first frame scaled to exactly width x height, as raw RGB bytes (3 a pixel)."""
        out = await self._quick(
            [
                self.config.ffmpeg,
                "-v",
                "error",
                "-nostdin",
                "-i",
                str(src),
                "-frames:v",
                "1",
                "-vf",
                f"scale={width}:{height}:flags=area,format=rgb24",
                "-f",
                "rawvideo",
                "pipe:1",
            ],
            self.config.thumbnail_timeout_s,
        )
        if len(out) != width * height * 3:
            raise MediaError(f"ffmpeg returned {len(out)} bytes for a {width}x{height} copy")
        return out

    async def pcm(self, src: Path, *, sample_rate: int) -> bytes:
        """The sound of `src` (any container FFmpeg reads) as raw mono 16-bit samples."""
        return await self._quick(
            [
                self.config.ffmpeg,
                *("-v", "error", "-nostdin", "-i", str(src), "-vn", "-ac", "1"),
                *("-ar", str(sample_rate), "-f", "s16le", "-"),
            ],
            self.config.audio_timeout_s,
        )

    async def sound(
        self,
        src: Path,
        *,
        start_s: float,
        seconds: float | None,
        speed: float = 1,
        sample_rate: int,
    ) -> bytes:
        """A stretch of a sound as raw stereo 16-bit samples, `seconds` long once it is played at
        `speed` (its pitch stays the same). None: to its end. Nothing when the file has none."""
        if not (await self.probe(src)).has_audio:
            return b""
        tempo, left = [], speed
        while left < 0.5:  # the filter goes no slower than half
            tempo.append("atempo=0.5")
            left *= 2
        if left != 1:
            tempo.append(f"atempo={left:g}")
        length = [] if seconds is None else ["-t", f"{seconds * speed:.6f}"]
        looks = [f"aresample={sample_rate}:async=1:first_pts=0", *tempo]
        return await self._quick(
            [
                self.config.ffmpeg,
                *("-v", "error", "-nostdin", "-ss", f"{start_s:.6f}", *length, "-i", str(src)),
                *("-vn", "-af", ",".join(looks), "-ac", "2", "-ar", str(sample_rate)),
                *("-f", "s16le", "-"),
            ],
            self.config.audio_timeout_s,
        )

    async def transcode_audio(self, src: Path, dest: Path) -> None:
        """`src` in the format `dest`'s name asks (`.mp3`, `.m4a`, `.wav`)."""
        await self._quick(
            [
                self.config.ffmpeg,
                *("-v", "error", "-nostdin", "-y", "-i", str(src), "-vn", str(dest)),
            ],
            self.config.audio_timeout_s,
        )

    async def color_clip(
        self,
        dst: Path,
        *,
        width: int,
        height: int,
        duration_s: float,
        fps: int = 24,
        rgb: tuple[int, int, int] = (128, 128, 128),
        tone_hz: float | None = 440.0,
        boxes: Sequence[tuple[int, int, int, int, tuple[int, int, int]]] = (),
        comment: str | None = None,
    ) -> Path:
        """An H.264/AAC MP4 of one colour (and a sine tone): stand-in output for fakes.
        `boxes` are filled rectangles (x, y, w, h, rgb) drawn on every frame (the fake
        fingerprint band); `comment` goes into the container's metadata. Painted in RGB, then
        converted and tagged BT.709 limited range, so a browser decodes the colours that were
        asked for (an untagged clip is read as BT.709 there but encoded as BT.601 by ffmpeg)."""
        colour = "0x{:02x}{:02x}{:02x}".format(*rgb)
        filters = ",".join(
            [
                "format=rgb24",
                *(
                    "drawbox=x={}:y={}:w={}:h={}:color=0x{:02x}{:02x}{:02x}:t=fill".format(
                        x, y, w, h, *c
                    )
                    for x, y, w, h, c in boxes
                ),
                "scale=out_color_matrix=bt709:out_range=tv",
                "format=yuv420p",
            ]
        )
        video_filter = ["-vf", filters]
        colour_tags = ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"]
        metadata = ["-metadata", f"comment={comment}"] if comment else []
        inputs = [
            "-f",
            "lavfi",
            "-i",
            f"color=c={colour}:s={width}x{height}:r={fps}:d={duration_s}",
        ]
        audio: list[str] = ["-an"]
        if tone_hz is not None:
            inputs += [
                "-f",
                "lavfi",
                "-i",
                f"sine=frequency={tone_hz}:sample_rate=48000:duration={duration_s}",
            ]
            audio = ["-c:a", "aac", "-b:a", "64k", "-shortest"]
        await self._quick(
            [
                self.config.ffmpeg,
                "-v",
                "error",
                "-nostdin",
                "-y",
                *inputs,
                *video_filter,
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-pix_fmt",
                "yuv420p",
                *colour_tags,
                *audio,
                *metadata,
                "-movflags",
                "+faststart",
                str(dst),
            ],
            self.config.thumbnail_timeout_s,
        )
        if not await asyncio.to_thread(_nonempty_file, dst):
            raise MediaError("ffmpeg produced no clip")
        return dst

    async def normalize_video(
        self, src: Path, dst: Path, *, width: int, height: int, fps: int = 24
    ) -> Path:
        """Fit `src` into an exact `width`x`height` frame (cut to it or padded, `framed`), at
        `fps`, without a rotation flag; H.264 + AAC (docs/plan.md, section 10)."""
        await self._quick(
            [
                self.config.ffmpeg,
                "-v",
                "error",
                "-nostdin",
                "-y",
                "-i",
                str(src),
                "-vf",
                f"{framed(width, height, self.config.frame_gap)},fps={fps}",
                "-metadata:s:v",
                "rotate=0",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "16",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-movflags",
                "+faststart",
                str(dst),
            ],
            self.config.thumbnail_timeout_s,
        )
        if not await asyncio.to_thread(_nonempty_file, dst):
            raise MediaError("ffmpeg produced no normalised video")
        return dst

    async def slideshow(
        self,
        images: Sequence[tuple[Path, float]],
        sounds: Sequence[tuple[Path, float]],
        dst: Path,
        *,
        width: int,
        height: int,
        fps: int = 24,
    ) -> Path:
        """Images one after the other, each for its time in seconds, with sounds laid at theirs:
        an animatic. The images are fitted in the frame without being cut."""
        if not images:
            raise MediaError("nothing to show")
        total = sum(seconds for _, seconds in images)
        inputs: list[str] = []
        fit = (
            f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1"
        )
        # Each image is read once, alone, then kept on screen: read again for every frame of the
        # film, fourteen large ones take two minutes and more memory than the worker has (ST-30).
        for n, (path, _) in enumerate(images):
            small = dst.with_name(f"{dst.stem}-{n:03d}.png")
            await self._quick(
                [
                    self.config.ffmpeg,
                    *("-v", "error", "-nostdin", "-y", "-i", str(path)),
                    *("-vf", fit, "-frames:v", "1", "-update", "1", str(small)),
                ],
                self.config.thumbnail_timeout_s,
            )
            inputs += ["-i", str(small)]
        for path, _ in sounds:
            inputs += ["-i", str(path)]
        graph = [
            f"[{n}:v]format=yuv420p,loop=loop=-1:size=1,setpts=N/{fps}/TB,"
            f"trim=duration={seconds:.3f},fps={fps}[v{n}]"
            for n, (_, seconds) in enumerate(images)
        ]
        joined = "".join(f"[v{n}]" for n in range(len(images)))
        graph.append(f"{joined}concat=n={len(images)}:v=1:a=0[video]")
        graph.append(f"anullsrc=r=48000:cl=stereo,atrim=duration={total:.3f}[bed]")
        for n, (_, at_s) in enumerate(sounds):
            graph.append(
                f"[{len(images) + n}:a]aresample=48000,aformat=channel_layouts=stereo,"
                f"adelay={round(at_s * 1000)}:all=1[a{n}]"
            )
        voices = "".join(f"[a{n}]" for n in range(len(sounds)))
        graph.append(
            f"[bed]{voices}amix=inputs={len(sounds) + 1}:duration=first:normalize=0[audio]"
        )
        await self.ffmpeg(
            *inputs,
            *("-filter_complex", ";".join(graph), "-map", "[video]", "-map", "[audio]"),
            *("-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-pix_fmt", "yuv420p"),
            *("-c:a", "aac", "-b:a", "128k", "-t", f"{total:.3f}"),
            *("-movflags", "+faststart", str(dst)),
        )
        if not await asyncio.to_thread(_nonempty_file, dst):
            raise MediaError("ffmpeg produced no animatic")
        return dst
