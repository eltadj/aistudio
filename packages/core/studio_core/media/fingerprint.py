"""Visual fingerprint of fake media (docs/plan.md, section 19, revision 2).

Fake back ends paint what they were asked for into their outputs, so a test can prove that
the right picture reached the right place, with the right references, without paying:

- background colour = `color_from(sha256(sha256(text) XOR sha256(first reference) || index))`,
  where `text` is the spec prompt (plus "\\n" + instruction for an edit) and the first
  reference is the first item of the spec (all zeros when there is none);
- a band of 8 grey cells along the bottom: output index, the first 4 hex characters of the
  spec hash, a parity cell (XOR of the five) and two calibration cells (0 and 15);
- PNG outputs also carry a `studio:fake` text chunk with the spec hash, the index and the
  sha256 of every reference the fake received;
- audio outputs are sine tones whose frequency derives from the same text and the index
  (300 to 2100 Hz), with the same JSON in the WAV comment.

Everything here is pure; the browser tests mirror the image part in `apps/web/e2e/media.ts`.
"""

from __future__ import annotations

import hashlib
import io
import itertools
import json
import re
import struct
import wave
import zlib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from studio_core.media.synth import PNG_SIGNATURE, color_from, png_chunk

RGB = tuple[int, int, int]
BAND_CELLS = 8
TEXT_KEY = "studio:fake"
_HEX64 = re.compile(r"^[0-9a-f]{64}$")


# ---------------------------------------------------------------- what to paint
def fingerprint_text(prompt: str, instruction: str = "") -> str:
    return f"{prompt}\n{instruction}" if instruction else prompt


def _digest(value: str | None) -> bytes:
    if value is None:
        return bytes(32)
    if _HEX64.match(value):
        return bytes.fromhex(value)
    return hashlib.sha256(value.encode("utf-8")).digest()


def fingerprint_colour(text: str, first_ref_sha256: str | None, index: int) -> RGB:
    mixed = bytes(
        a ^ b
        for a, b in zip(
            hashlib.sha256(text.encode("utf-8")).digest(), _digest(first_ref_sha256), strict=True
        )
    )
    return color_from(hashlib.sha256(mixed + index.to_bytes(4, "big")).hexdigest())


def fingerprint_frequency(text: str, index: int) -> int:
    """Dominant frequency (Hz) of fake audio output `index`: 300 to 2100 Hz, 50 Hz steps."""
    digest = hashlib.sha256(text.encode("utf-8") + index.to_bytes(4, "big")).digest()
    return 300 + int.from_bytes(digest[:4], "big") % 37 * 50


def tone_frequency(wav: bytes) -> float:
    """Frequency of a mono 16-bit sine WAV, from its zero crossings (fake audio check)."""
    with wave.open(io.BytesIO(wav), "rb") as file:
        if file.getnchannels() != 1 or file.getsampwidth() != 2:
            raise ValueError("expected a mono 16-bit WAV")
        rate, frames = file.getframerate(), file.readframes(file.getnframes())
    samples = struct.unpack(f"<{len(frames) // 2}h", frames)
    crossings = sum(1 for a, b in itertools.pairwise(samples) if (a < 0) != (b < 0))
    return crossings * rate / (2 * len(samples)) if samples else 0.0


def band_values(index: int, spec_hash: str) -> list[int]:
    if not 0 <= index <= 15:
        raise ValueError("the band encodes output indexes 0 to 15")
    nibbles = [int(c, 16) for c in spec_hash[:4]]
    if len(nibbles) != 4:
        raise ValueError("spec_hash needs at least 4 hex characters")
    parity = index
    for n in nibbles:
        parity ^= n
    return [index, *nibbles, parity, 0, 15]


def grey(value: int) -> RGB:
    level = 8 + 16 * value
    return (level, level, level)


def band_cells(width: int, height: int) -> list[tuple[int, int, int, int]]:
    """(x, y, w, h) of the 8 cells along the bottom edge; the last absorbs the remainder."""
    band_h = max(8, height // 10)
    cell_w = width // BAND_CELLS
    if cell_w < 1 or band_h >= height:
        raise ValueError(f"{width}x{height} is too small for a fingerprint band")
    top = height - band_h
    return [
        (i * cell_w, top, cell_w if i < BAND_CELLS - 1 else width - i * cell_w, band_h)
        for i in range(BAND_CELLS)
    ]


# ---------------------------------------------------------------- PNG
def fingerprint_png(
    width: int,
    height: int,
    colour: RGB,
    band: Sequence[int],
    text: Mapping[str, str] | None = None,
) -> bytes:
    """An RGB PNG: `colour` everywhere, the band at the bottom, optional tEXt chunks."""
    cells = band_cells(width, height)
    top = cells[0][1]
    plain = b"\x00" + bytes(colour) * width
    band_row = b"\x00" + b"".join(
        bytes(grey(v)) * w for v, (_, _, w, _) in zip(band, cells, strict=True)
    )
    raw = plain * top + band_row * (height - top)
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    chunks = [png_chunk(b"IHDR", header)]
    for key, value in (text or {}).items():
        chunks.append(png_chunk(b"tEXt", key.encode("latin-1") + b"\x00" + value.encode("latin-1")))
    chunks += [png_chunk(b"IDAT", zlib.compress(raw, 9)), png_chunk(b"IEND", b"")]
    return PNG_SIGNATURE + b"".join(chunks)


def _png_chunks(data: bytes) -> list[tuple[bytes, bytes]]:
    if not data.startswith(PNG_SIGNATURE):
        raise ValueError("not a PNG")
    out, pos = [], len(PNG_SIGNATURE)
    while pos + 8 <= len(data):
        (length,) = struct.unpack(">I", data[pos : pos + 4])
        kind = data[pos + 4 : pos + 8]
        out.append((kind, data[pos + 8 : pos + 8 + length]))
        pos += 12 + length
        if kind == b"IEND":
            break
    return out


def png_text(data: bytes) -> dict[str, str]:
    """tEXt chunks of a PNG, keyword -> text."""
    found = {}
    for kind, body in _png_chunks(data):
        if kind == b"tEXt":
            key, _, value = body.partition(b"\x00")
            found[key.decode("latin-1")] = value.decode("latin-1")
    return found


def with_png_text(data: bytes, text: Mapping[str, str]) -> bytes:
    """The same PNG with these tEXt chunks, right after its header."""
    header, *rest = _png_chunks(data)
    said = [
        (b"tEXt", key.encode("latin-1") + b"\x00" + value.encode("latin-1"))
        for key, value in text.items()
    ]
    return PNG_SIGNATURE + b"".join(png_chunk(kind, body) for kind, body in [header, *said, *rest])


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    return a if pa <= pb and pa <= pc else b if pb <= pc else c


def decode_png(data: bytes) -> tuple[int, int, Callable[[int, int], RGB]]:
    """(width, height, pixel getter) of an 8-bit RGB or RGBA PNG (any row filter)."""
    chunks = _png_chunks(data)
    header = next(body for kind, body in chunks if kind == b"IHDR")
    width, height, depth, colour_type = struct.unpack(">IIBB", header[:10])
    if depth != 8 or colour_type not in (2, 6) or header[12] != 0:
        raise ValueError("only non-interlaced 8-bit RGB or RGBA PNGs are decoded")
    bpp = 3 if colour_type == 2 else 4
    raw = zlib.decompress(b"".join(body for kind, body in chunks if kind == b"IDAT"))
    stride = width * bpp
    rows: list[bytearray] = []
    previous = bytearray(stride)
    for y in range(height):
        start = y * (stride + 1)
        kind, line = raw[start], bytearray(raw[start + 1 : start + 1 + stride])
        for i in range(stride):
            left = line[i - bpp] if i >= bpp else 0
            up = previous[i]
            corner = previous[i - bpp] if i >= bpp else 0
            if kind == 1:
                line[i] = (line[i] + left) & 0xFF
            elif kind == 2:
                line[i] = (line[i] + up) & 0xFF
            elif kind == 3:
                line[i] = (line[i] + (left + up) // 2) & 0xFF
            elif kind == 4:
                line[i] = (line[i] + _paeth(left, up, corner)) & 0xFF
        rows.append(line)
        previous = line

    def pixel(x: int, y: int) -> RGB:
        row = rows[y]
        return (row[x * bpp], row[x * bpp + 1], row[x * bpp + 2])

    return width, height, pixel


# ---------------------------------------------------------------- reading back
@dataclass(frozen=True)
class Fingerprint:
    colour: RGB
    band: list[int]

    @property
    def index(self) -> int:
        return self.band[0]

    @property
    def hash_prefix(self) -> str:
        return "".join(f"{v:x}" for v in self.band[1:5])

    @property
    def valid(self) -> bool:
        parity = 0
        for v in self.band[:5]:
            parity ^= v
        return parity == self.band[5] and self.band[6:] == [0, 15]


def read_fingerprint(width: int, height: int, pixel: Callable[[int, int], RGB]) -> Fingerprint:
    """Sample the background and the band of a fake picture (or a decoded video frame)."""
    cells = band_cells(width, height)
    colour = pixel(width // 2, cells[0][1] // 2)
    band = []
    for x, y, w, h in cells:
        r, g, b = pixel(x + w // 2, y + h // 2)
        band.append(min(15, max(0, round(((r + g + b) / 3 - 8) / 16))))
    return Fingerprint(colour=colour, band=band)


def colour_close(a: RGB, b: RGB, tolerance: int = 6) -> bool:
    """Lossy video encoding moves colours a little; PNGs match exactly."""
    return all(abs(x - y) <= tolerance for x, y in zip(a, b, strict=True))


def fake_metadata(
    spec_hash: str,
    index: int,
    references: Sequence[str],
    roles: Sequence[str] | None = None,
    said: Sequence[Mapping[str, object]] = (),
) -> dict[str, str]:
    """The `studio:fake` text of a fake output; `roles` (one per reference: identity,
    keyframe, style…) when known; `said`: the lines a clip claims to hold, with their time."""
    body: dict[str, object] = {
        "spec_hash": spec_hash,
        "index": index,
        "references": list(references),
    }
    if roles is not None:
        body["roles"] = list(roles)
    if said:
        body["said"] = [dict(line) for line in said]
    return {TEXT_KEY: json.dumps(body, separators=(",", ":"))}
