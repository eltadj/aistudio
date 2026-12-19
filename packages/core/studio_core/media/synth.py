"""Synthetic media for fakes and tests: solid-colour PNG and a sine-tone WAV, standard
library only (the matching MP4 comes from `MediaTools.color_clip`). WAV files can carry a
comment (RIFF LIST/INFO `ICMT`, read by ffprobe as the `comment` tag): provider adapters and
fakes write what they know about a voice there."""

from __future__ import annotations

import io
import json
import math
import struct
import wave
import zlib
from collections.abc import Iterator
from typing import Any

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def png_chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def solid_png(width: int, height: int, rgb: tuple[int, int, int]) -> bytes:
    """An 8-bit RGB PNG filled with one colour."""
    if width <= 0 or height <= 0:
        raise ValueError("a PNG needs a positive size")
    row = b"\x00" + bytes(rgb) * width  # filter byte 0, then the pixels
    pixels = zlib.compress(row * height, 9)
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        PNG_SIGNATURE
        + png_chunk(b"IHDR", header)
        + png_chunk(b"IDAT", pixels)
        + png_chunk(b"IEND", b"")
    )


def png_size(data: bytes) -> tuple[int, int] | None:
    """(width, height) from a PNG header, or None if `data` is not a PNG."""
    if len(data) < 24 or not data.startswith(PNG_SIGNATURE) or data[12:16] != b"IHDR":
        return None
    width, height = struct.unpack(">II", data[16:24])
    return int(width), int(height)


def wav_bytes(
    pcm: bytes,
    *,
    sample_rate: int,
    channels: int = 1,
    sample_width: int = 2,
    comment: str | None = None,
) -> bytes:
    """A WAV file around raw little-endian PCM, with an optional INFO comment."""
    if not pcm:
        raise ValueError("a WAV needs samples")
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(channels)
        out.setsampwidth(sample_width)
        out.setframerate(sample_rate)
        out.writeframes(pcm)
    data = buffer.getvalue()
    if comment is None:
        return data
    text = comment.encode("utf-8") + b"\x00"
    if len(text) % 2:
        text += b"\x00"
    info = b"INFO" + b"ICMT" + struct.pack("<I", len(text)) + text
    data += b"LIST" + struct.pack("<I", len(info)) + info
    return data[:4] + struct.pack("<I", len(data) - 8) + data[8:]


def _riff_chunks(data: bytes, offset: int) -> Iterator[tuple[bytes, bytes]]:
    """(kind, body) of each RIFF chunk from `offset` (bodies are padded to an even size)."""
    while offset + 8 <= len(data):
        kind = data[offset : offset + 4]
        (size,) = struct.unpack("<I", data[offset + 4 : offset + 8])
        yield kind, data[offset + 8 : offset + 8 + size]
        offset += 8 + size + (size % 2)


def wav_comment(data: bytes) -> str | None:
    """The INFO comment of a WAV file, or None."""
    if len(data) < 12 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        return None
    for kind, body in _riff_chunks(data, 12):
        if kind == b"LIST" and body[:4] == b"INFO":
            for sub, text in _riff_chunks(body, 4):
                if sub == b"ICMT":
                    return text.rstrip(b"\x00").decode("utf-8")
    return None


def voice_comment(provider: str, **fields: Any) -> str:
    """The WAV comment of a voice output: JSON with the provider and the voice ids
    (`voice_id` for speech, `generated_voice_id` for a designed preview)."""
    return json.dumps({"provider": provider, **fields}, separators=(",", ":"), sort_keys=True)


def voice_of(data: bytes) -> dict[str, Any] | None:
    """The JSON comment of a voice WAV (see `voice_comment`), or None."""
    comment = wav_comment(data)
    if comment is None:
        return None
    try:
        value = json.loads(comment)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def tone_pcm(duration_s: float, *, frequency: float = 440.0, sample_rate: int = 48000) -> bytes:
    """Mono 16-bit samples of a sine tone."""
    frames = int(duration_s * sample_rate)
    return b"".join(
        struct.pack("<h", int(12000 * math.sin(2 * math.pi * frequency * i / sample_rate)))
        for i in range(frames)
    )


def tone_wav(
    duration_s: float,
    *,
    frequency: float = 440.0,
    sample_rate: int = 48000,
    comment: str | None = None,
) -> bytes:
    """A mono 16-bit sine tone."""
    pcm = tone_pcm(duration_s, frequency=frequency, sample_rate=sample_rate)
    return wav_bytes(pcm, sample_rate=sample_rate, comment=comment)


def color_from(seed: str) -> tuple[int, int, int]:
    """A stable, not-too-dark colour derived from a hex digest (or any string)."""
    digest = (
        seed
        if len(seed) >= 6 and all(c in "0123456789abcdef" for c in seed[:6])
        else (format(zlib.crc32(seed.encode()), "08x"))
    )
    r, g, b = (int(digest[i : i + 2], 16) for i in (0, 2, 4))
    return (64 + r // 2, 64 + g // 2, 64 + b // 2)
