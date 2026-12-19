"""Synthetic media for fakes and tests: solid-colour PNG and a sine-tone WAV, standard
library only (the matching MP4 comes from `MediaTools.color_clip`)."""

from __future__ import annotations

import io
import math
import struct
import wave
import zlib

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


def tone_wav(duration_s: float, *, frequency: float = 440.0, sample_rate: int = 48000) -> bytes:
    """A mono 16-bit sine tone."""
    frames = int(duration_s * sample_rate)
    samples = (
        int(12000 * math.sin(2 * math.pi * frequency * i / sample_rate)) for i in range(frames)
    )
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(sample_rate)
        out.writeframes(b"".join(struct.pack("<h", s) for s in samples))
    return buffer.getvalue()


def color_from(seed: str) -> tuple[int, int, int]:
    """A stable, not-too-dark colour derived from a hex digest (or any string)."""
    digest = (
        seed
        if len(seed) >= 6 and all(c in "0123456789abcdef" for c in seed[:6])
        else (format(zlib.crc32(seed.encode()), "08x"))
    )
    r, g, b = (int(digest[i : i + 2], 16) for i in (0, 2, 4))
    return (64 + r // 2, 64 + g // 2, 64 + b // 2)
