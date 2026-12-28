"""What a person does on the editing table, made into a film (ADR 0026, TM-01). Pure.

    document      the montage the studio makes by itself, as something a person can change
    refreshed     a montage made earlier, with the takes kept since and the shots added since
    timeline_of   the film of a montage: what the renderer reads
    told          its subtitles: each word at the time its sound is heard

The browser plays the same montage before anything is made (`apps/web/lib/film.ts`): what is
worked out here is worked out there too, and both read `tests/fixtures/film-edit.json`.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Literal
from uuid import UUID

from studio_core.errors import InvalidInput
from studio_core.ir.edit import FilmEdit, Piece, View
from studio_core.ir.story import DialogueLine
from studio_core.perception.speech import Word
from studio_core.post.captions import Caption, Chunk, settle
from studio_core.post.mix import Strip, strips
from studio_core.post.timeline import Cut, Laid, Timeline

if TYPE_CHECKING:
    from studio_core.config import PostConfig


@dataclass(frozen=True)
class Stock:
    """A file the film uses."""

    asset_id: UUID
    sha256: str
    kind: Literal["video", "image", "audio"]
    seconds: float = 0  # 0: a still image


@dataclass(frozen=True)
class FilmedShot:
    """A shot of the episode, for the pieces that show it."""

    key: str
    unit_key: str
    lines: tuple[DialogueLine, ...] = ()


def document(timeline: Timeline) -> FilmEdit:
    """One piece a cut. They follow the take that is kept for their shot."""
    return FilmEdit(
        fps=timeline.fps,
        pieces=[
            Piece(
                id=f"p{n}",
                asset_id=cut.asset_id,
                shot_id=cut.shot_id,
                take_id=cut.take_id,
                follow=True,
                start=cut.start,
                frames=cut.frames,
                view=View(fit="whole"),
            )
            for n, cut in enumerate(timeline.cuts, start=1)
        ],
        shots=[cut.shot_id for cut in timeline.cuts if cut.shot_id is not None],
    )


def refreshed(edit: FilmEdit, now: FilmEdit, seconds: Mapping[UUID, float]) -> FilmEdit:
    """`edit` in an episode whose own montage is `now`: a piece that follows its shot shows the
    take kept today, and a shot it never knew comes after the one before it. A shot a person took
    away stays away. `seconds`: how long each clip is."""
    kept = {p.shot_id: p for p in reversed(now.pieces) if p.shot_id is not None}
    pieces = []
    for piece in edit.pieces:
        today = kept.get(piece.shot_id) if piece.follow and piece.shot_id else None
        if today is None or today.take_id == piece.take_id:
            pieces.append(piece)
            continue
        length = int(seconds.get(today.asset_id, 0) * edit.fps) if today.asset_id else 0
        used = round(piece.frames * piece.speed)
        start = min(piece.start, max(length - used, 0))
        pieces.append(
            piece.model_copy(
                update={"take_id": today.take_id, "asset_id": today.asset_id, "start": start}
            )
        )
    order = [p.shot_id for p in now.pieces if p.shot_id is not None]
    known = set(edit.shots)
    names = set(edit.names())
    for n, shot_id in enumerate(order):
        if shot_id in known:
            continue
        known.add(shot_id)
        place = _after(pieces, order[:n])
        name = next(f"n{i}" for i in range(1, 10_000) if f"n{i}" not in names)
        names.add(name)
        pieces.insert(place, kept[shot_id].model_copy(update={"id": name}))
    return edit.model_copy(update={"pieces": pieces, "shots": list(dict.fromkeys(order))})


def _after(pieces: Sequence[Piece], before: Sequence[UUID]) -> int:
    """Where a shot goes: after the last of those before it that is in the film, the first time
    it is seen there."""
    shown = [p.shot_id for p in pieces]
    for shot_id in reversed(before):
        if shot_id in shown:
            place = shown.index(shot_id)
            while place < len(shown) and shown[place] == shot_id:
                place += 1
            return place
    return 0


def timeline_of(
    edit: FilmEdit,
    *,
    aspect: str,
    stock: Mapping[UUID, Stock],
    shots: Mapping[UUID, FilmedShot],
) -> Timeline:
    cuts = []
    for n, piece in enumerate(edit.pieces, start=1):
        file = _file(stock, piece.asset_id, "video" if piece.kind == "clip" else "image")
        shot = shots.get(piece.shot_id) if piece.shot_id else None
        most = int(file.seconds * edit.fps + 1e-6) if file else 0
        start = min(piece.start, max(most - 1, 0)) if piece.kind == "clip" else 0
        cuts.append(
            Cut(
                shot_id=piece.shot_id if shot else None,
                key=shot.key if shot else f"{piece.kind}-{n}",
                unit_key=shot.unit_key if shot else "",
                take_id=piece.take_id,
                asset_id=piece.asset_id,
                sha256=file.sha256 if file else "",
                start=start,
                frames=piece.frames,
                lines=shot.lines if shot and piece.kind == "clip" else (),
                seconds=file.seconds if file else 0,
                piece=piece,
            )
        )
    laid = []
    for sound in edit.sounds:
        file = _file(stock, sound.asset_id, "audio", "video")
        assert file is not None
        laid.append(Laid(sound, file.sha256, file.seconds))
    return Timeline(
        fps=edit.fps,
        aspect=aspect,
        cuts=tuple(cuts),
        sounds=tuple(laid),
        titles=tuple(edit.titles),
        ending=min(edit.ending, edit.pieces[-1].frames),
    )


def _file(stock: Mapping[UUID, Stock], asset_id: UUID | None, *kinds: str) -> Stock | None:
    if asset_id is None:
        return None
    found = stock.get(asset_id)
    if found is None:
        raise InvalidInput("Un fichier de ce montage n’existe plus", asset_id=str(asset_id))
    if found.kind not in kinds:
        raise InvalidInput("Ce fichier ne peut pas servir à cet endroit", asset_id=str(asset_id))
    return found


# ---------------------------------------------------------------- the subtitles
def told(
    timeline: Timeline,
    said: Mapping[str, Sequence[Chunk]],
    config: PostConfig,
) -> list[Caption]:
    """`said`: by clip (its sha256), what is said in it and when. A word cut off is not written; a
    clip nobody hears says nothing."""
    found = []
    for strip in strips(timeline, config):
        if strip.voice:
            for chunk in said.get(strip.source, ()):
                if (caption := _heard(chunk, strip)) is not None:
                    found.append(caption)
    last = round(timeline.seconds, 3)
    return [
        replace(c, end_s=min(c.end_s, last))
        for c in settle(found, config.captions)
        if c.start_s < last
    ]


def _heard(chunk: Chunk, strip: Strip) -> Caption | None:
    last = strip.start + strip.seconds * strip.speed

    def when(seconds: float) -> float:
        inside = min(max(seconds, strip.start), last)
        return strip.at + (inside - strip.start) / strip.speed

    def kept(word: Word) -> bool:
        return strip.start <= (word.start_s + word.end_s) / 2 <= last

    rows = [row for row in (tuple(w for w in row if kept(w)) for row in chunk.rows) if row]
    if not rows:
        return None
    return Caption(
        when(rows[0][0].start_s),
        when(rows[-1][-1].end_s),
        tuple(" ".join(w.text for w in row) for row in rows),
        chunk.line_id,
    )


def without_ids(edit: FilmEdit) -> dict[str, object]:
    """What makes the film: the names of its parts do not."""
    body = edit.model_dump(mode="json", exclude={"ir_version", "shots"})
    for part in ("pieces", "sounds", "titles"):
        for item in body[part]:
            item.pop("id")
            for name in ("ir_version", "follow", "label"):
                item.pop(name, None)
    return body


__all__ = [
    "FilmedShot",
    "Stock",
    "document",
    "refreshed",
    "timeline_of",
    "told",
    "without_ids",
]
