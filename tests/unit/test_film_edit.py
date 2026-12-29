"""TM-01 and TM-02: a montage made by a person (ADR 0026). The first part is what the browser
works out too, on the cases of tests/fixtures/film-edit.json (`apps/web/lib/film.test.ts`); the
second decodes the films FFmpeg makes of it."""

from __future__ import annotations

import array
import itertools
import json
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from studio_core.errors import InvalidInput
from studio_core.ir.edit import FilmEdit, Grade, Piece
from studio_core.media.synth import tone_pcm, wav_bytes
from studio_core.perception.speech import Word
from studio_core.post import grade
from studio_core.post.captions import Caption, Chunk
from studio_core.post.cutting import (
    Stock,
    document,
    refreshed,
    timeline_of,
    told,
    without_ids,
)
from studio_core.post.mix import ducking, strips
from studio_core.post.render import Opening, Renderer
from studio_core.post.timeline import Timeline, read_otio, to_otio, write_otio
from tests.unit.test_post import (
    BLUE,
    GREEN,
    MEDIA,
    POST,
    RED,
    clip,
    colour,
    film,
    frames_of,
    near,
    source,
)

SHARED = json.loads(
    (Path(__file__).resolve().parents[1] / "fixtures" / "film-edit.json").read_text("utf-8")
)


# ---------------------------------------------------------------- what the browser does too
def test_the_browser_was_given_the_settings_in_force() -> None:
    table = POST.table
    assert SHARED["settings"] == {
        "fade_s": POST.fade_ms / 1000,
        "overlap_s": table.overlap_s,
        "duck_db": table.duck_db,
        "duck_ramp_s": table.duck_ramp_s,
        "duck_gap_s": table.duck_gap_s,
        "min_s": POST.captions.min_s,
    }


@pytest.mark.parametrize("case", SHARED["cases"], ids=lambda c: c["name"])
def test_what_is_heard_and_read(case: dict[str, Any]) -> None:
    stock = {
        UUID(i): Stock(UUID(i), i, x["kind"], x["seconds"]) for i, x in SHARED["stock"].items()
    }
    timeline = timeline_of(
        FilmEdit.model_validate(case["edit"]), aspect="9:16", stock=stock, shots={}
    )
    assert timeline.seconds == pytest.approx(case["seconds"], abs=1e-3)
    found = strips(timeline, POST)
    assert len(found) == len(case["strips"])
    for strip, wanted in zip(found, case["strips"], strict=True):
        for name, value in wanted.items():
            have = getattr(strip, name)
            assert have == (pytest.approx(value, abs=1e-3) if type(value) is float else value), name
    said = {
        i: [
            Chunk(c["line_id"], tuple(tuple(Word(*w) for w in row) for row in c["rows"]))
            for c in chunks
        ]
        for i, chunks in SHARED["said"].items()
    }
    shown = told(timeline, said, POST)
    assert [[c.start_s, c.end_s, list(c.lines), c.line_id] for c in shown] == [
        [pytest.approx(a, abs=2e-3), pytest.approx(b, abs=2e-3), rows, line]
        for a, b, rows, line in case["captions"]
    ]
    quiet = ducking(shown, POST.table)
    assert quiet == [
        (pytest.approx(a, abs=2e-3), pytest.approx(b, abs=2e-3)) for a, b in case["quiet"]
    ]


@pytest.mark.parametrize("case", SHARED["grades"], ids=lambda c: json.dumps(c["grade"]))
def test_colours(case: dict[str, Any]) -> None:
    rows = grade.matrix(Grade.model_validate(case["grade"]))
    for row, wanted in zip(rows, case["matrix"], strict=True):
        assert row == pytest.approx(wanted, abs=1e-4)


def test_a_grey_stays_a_grey_and_the_middle_stays_in_the_middle() -> None:
    def seen(g: Grade, rgb: tuple[float, float, float]) -> list[float]:
        return [
            sum(w * v for w, v in zip(row, (*rgb, 1.0), strict=True)) for row in grade.matrix(g)
        ]

    for g in (Grade(contrast=0.7), Grade(saturation=-0.4), Grade(contrast=-0.5, saturation=0.9)):
        assert seen(g, (0.5, 0.5, 0.5)) == pytest.approx([0.5] * 3)
        assert len({round(v, 6) for v in seen(g, (0.2, 0.2, 0.2))}) == 1
    warm = seen(Grade(warmth=1), (0.5, 0.5, 0.5))
    assert warm[0] > warm[1] > warm[2]


# ---------------------------------------------------------------- the document
A, B, C = source("uA", 6, 2, 1.5), source("uB", 4, 2), source("uC", 5, 1.5)
AUTOMATIC = film(A, B, C)


def test_the_montage_of_the_studio_as_a_document_makes_the_same_film() -> None:
    edit = document(AUTOMATIC)
    stock = {s.asset_id: Stock(s.asset_id, s.sha256, "video", s.seconds) for s in (A, B, C)}
    made = timeline_of(edit, aspect="9:16", stock=stock, shots={})
    assert (made.frames, made.starts()) == (AUTOMATIC.frames, AUTOMATIC.starts())
    # Two shots of the same clip that nobody touched are read in one go, as they were.
    assert [(r.first, r.last, r.frames) for r in made.runs()] == [
        (r.first, r.last, r.frames) for r in AUTOMATIC.runs()
    ]
    assert strips(made, POST) == strips(AUTOMATIC, POST)


def test_a_part_that_makes_no_sense_is_refused() -> None:
    piece = {"id": "a", "asset_id": str(uuid4()), "frames": 10}
    for wrong in (
        {"frames": 0},
        {"kind": "colour"},
        {"asset_id": None},
        {"speed": 9},
        {"view": {"zoom": 0.5}},
    ):
        with pytest.raises(ValidationError):
            FilmEdit.model_validate({"fps": 24, "pieces": [piece | wrong]})
    with pytest.raises(ValidationError, match="same id"):
        FilmEdit.model_validate({"fps": 24, "pieces": [piece, piece]})
    edit = FilmEdit.model_validate({"fps": 24, "pieces": [piece]})
    with pytest.raises(InvalidInput):
        timeline_of(edit, aspect="9:16", stock={}, shots={})


def test_a_montage_follows_the_episode() -> None:
    """Another take kept, a shot added since, a shot a person had taken away."""
    edit = document(AUTOMATIC)
    a1, a2, b, c = edit.pieces
    # B was taken away; the first shot is shown twice, the second time whatever is kept.
    mine = edit.model_copy(
        update={
            "pieces": [
                a1.model_copy(update={"start": 100, "frames": 40}),
                a2,
                c,
                a1.model_copy(update={"id": "again", "follow": False}),
            ]
        }
    )
    again, new = source("uA", 4, 2, 1.5), source("uD", 4, 2)
    again = type(again)(**{**vars(again), "shots": A.shots})
    now = document(film(again, B, new, C))
    seconds = {s.asset_id: s.seconds for s in (again, B, new, C)}
    found = refreshed(mine, now, seconds)
    assert [p.id for p in found.pieces] == ["p1", "p2", "n1", "p4", "again"]
    first, second, added, last, kept = found.pieces
    assert first.asset_id == second.asset_id == again.asset_id
    assert first.start == 96 - 40  # its clip is shorter: as late as it can start
    assert added.shot_id == new.shots[0].shot_id and last.asset_id == C.asset_id
    assert kept.asset_id == A.asset_id
    assert b.shot_id not in {p.shot_id for p in found.pieces}
    # Read again, nothing moves; what a part is called does not make another film.
    assert refreshed(found, now, seconds) == found
    others = [
        p.model_copy(update={"id": f"x{n}", "label": "essai"}) for n, p in enumerate(found.pieces)
    ]
    renamed = found.model_copy(update={"pieces": others})
    assert without_ids(renamed) == without_ids(found) != without_ids(mine)


# ---------------------------------------------------------------- the film it makes (TM-02)
class Bench:
    """Files, and the film made of pieces of them."""

    def __init__(self, tmp: Path) -> None:
        self.tmp = tmp
        self.stock: dict[UUID, Stock] = {}
        self.files: dict[str, Path] = {}

    def add(self, path: Path, kind: Any, seconds: float = 0) -> UUID:
        name = uuid4()
        self.stock[name] = Stock(name, name.hex, kind, seconds)
        self.files[name.hex] = path
        return name

    def timeline(self, *pieces: dict[str, Any], **more: Any) -> Timeline:
        edit = FilmEdit(
            fps=24,
            pieces=[Piece.model_validate({"id": f"p{n}", **p}) for n, p in enumerate(pieces)],
            **more,
        )
        return timeline_of(edit, aspect="9:16", stock=self.stock, shots={})

    async def make(self, timeline: Timeline, captions: tuple[Caption, ...] = ()) -> Path:
        work = self.tmp / uuid4().hex[:8]
        work.mkdir()
        renderer = Renderer(MEDIA, POST)
        made = await renderer.film(timeline, self.files, work, captions)
        assert frames_of(made.images) == timeline.frames
        out = await renderer.render(
            made, POST.profiles.review_proxy, {"direct": Opening()}, captions, work
        )
        return out["direct"]


@pytest.fixture
def bench(tmp_path: Path) -> Bench:
    return Bench(tmp_path)


async def test_cut_held_slowed_and_seen_closer(bench: Bench, tmp_path: Path) -> None:
    """A clip red for its first second, then green, blue on its left half after two."""
    path = tmp_path / "abc.mp4"
    plain = ("0xc82828", "0x28a03c", "0x28a03c")
    await MEDIA.ffmpeg(
        *(x for c in plain for x in ("-f", "lavfi", "-i", f"color=c={c}:s=360x640:r=24:d=1")),
        "-filter_complex",
        "[2]drawbox=0:0:180:640:0x283cc8:fill[c];[0][1][c]concat=n=3,format=rgb24,"
        "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p",
        *("-c:v", "libx264", "-colorspace", "bt709", "-color_range", "tv", str(path)),
    )
    a = bench.add(path, "video", 3)
    made = await bench.make(
        bench.timeline(
            {"asset_id": a, "start": 12, "frames": 24},  # half red, half green
            {"asset_id": a, "start": 0, "frames": 96, "speed": 0.5},  # two seconds of each
            {"asset_id": a, "start": 48, "frames": 72, "view": {"zoom": 2, "x": 1}},  # and holds
            {"asset_id": a, "start": 48, "frames": 24, "view": {"zoom": 2, "x": -1}},
        )
    )
    for at, wanted in (
        *((0.2, RED), (0.8, GREEN)),
        *((1.5, RED), (2.8, RED), (3.2, GREEN), (4.8, GREEN)),
        *((5.2, GREEN), (7.8, GREEN)),  # the right half, long after the clip has ended
        (8.5, BLUE),
    ):
        assert near(await colour(made, at, tmp_path), wanted), at


async def test_one_piece_takes_the_place_of_another(bench: Bench, tmp_path: Path) -> None:
    red = bench.add(await clip(tmp_path / "r.mp4", RED, 3), "video", 3)
    green = bench.add(await clip(tmp_path / "g.mp4", GREEN, 3), "video", 3)
    image = tmp_path / "blue.png"
    await MEDIA.frame(await clip(tmp_path / "b.mp4", BLUE, 1), image, at_s=0.2)
    blue = bench.add(image, "image")
    timeline = bench.timeline(
        {"asset_id": red, "frames": 48},
        {"asset_id": green, "frames": 48, "join": {"kind": "dissolve", "frames": 24}},
        {"asset_id": blue, "kind": "image", "frames": 36, "join": {"kind": "black", "frames": 16}},
        {
            "kind": "colour",
            "colour": "#c82828",
            "frames": 24,
            "join": {"kind": "white", "frames": 8},
        },
        ending=12,
    )
    made = await bench.make(timeline)
    half = tuple((a + b) // 2 for a, b in zip(RED, GREEN, strict=True))
    for at, wanted in (
        *((1.5, RED), (2.5, half), (3.2, GREEN)),
        *((3.98, (0, 0, 0)), (4.02, (0, 0, 0)), (5.0, BLUE)),  # around the cut, at 4 s
        *((5.48, (255, 255, 255)), (5.9, RED), (6.48, (0, 0, 0))),
    ):
        found = await colour(made, at, tmp_path)
        assert all(abs(x - y) <= 26 for x, y in zip(found, wanted, strict=True)), (at, found)


async def test_the_colours_the_browser_shows(bench: Bench, tmp_path: Path) -> None:
    a = bench.add(await clip(tmp_path / "a.mp4", (120, 90, 150), 2), "video", 2)
    grades = [Grade.model_validate(x["grade"]) for x in SHARED["grades"]]
    made = await bench.make(
        bench.timeline(*({"asset_id": a, "frames": 12, "grade": g} for g in grades))
    )
    start = await colour(made, 0.25, tmp_path)
    for n, g in enumerate(grades):
        wanted = [
            min(max(sum(w * v for w, v in zip(row, (*start, 255), strict=True)), 0), 255)
            for row in grade.matrix(g)
        ]
        found = await colour(made, n * 0.5 + 0.25, tmp_path)
        assert all(abs(x - y) <= 5 for x, y in zip(found, wanted, strict=True)), (g, found, wanted)


async def test_what_is_heard(bench: Bench, tmp_path: Path) -> None:
    """A low sound goes on under the next image, a music loops under everything and gives way
    to the line, a clip made silent is silent."""
    low = bench.add(await clip(tmp_path / "l.mp4", RED, 3, hz=200), "video", 3)
    mute = bench.add(await clip(tmp_path / "m.mp4", GREEN, 3, hz=3000), "video", 3)
    high = tmp_path / "h.wav"
    high.write_bytes(wav_bytes(tone_pcm(0.5, frequency=1500), sample_rate=48000))
    music = bench.add(high, "audio", 0.5)
    line = Caption(4.0, 5.0, ("Bonjour",))
    timeline = bench.timeline(
        {"asset_id": low, "frames": 48, "tail": 24},
        {"asset_id": mute, "frames": 144, "volume": 0},
        sounds=[
            {"id": "m", "asset_id": music, "at": 72, "frames": 120, "loop": True, "duck": True}
        ],
    )
    made = await bench.make(timeline, (line,))
    pcm = array.array("h", await MEDIA.pcm(made, sample_rate=48000))

    def heard(start: float, end: float) -> tuple[float, float]:
        part = pcm[int(start * 48000) : int(end * 48000)]
        ups = sum(1 for x, y in itertools.pairwise(part) if x < 0 <= y) / (end - start)
        return ups, (sum(x * x for x in part) / len(part)) ** 0.5

    assert heard(0.2, 1.9)[0] == pytest.approx(200, abs=5)
    assert heard(2.1, 2.8)[0] == pytest.approx(200, abs=5)  # its own image is gone
    assert heard(3.2, 3.7)[0] == pytest.approx(1500, abs=20)
    loud, quiet = heard(5.5, 6.5)[1], heard(4.2, 4.9)[1]
    assert quiet / loud == pytest.approx(10 ** (POST.table.duck_db / 20), rel=0.15)
    assert heard(7.0, 7.9)[1] == pytest.approx(loud, rel=0.05)  # still there, looped


async def test_a_title_is_on_every_file(bench: Bench, tmp_path: Path) -> None:
    a = bench.add(await clip(tmp_path / "a.mp4", RED, 3), "video", 3)
    timeline = bench.timeline(
        {"asset_id": a, "frames": 72},
        titles=[{"id": "t", "text": "CHAPITRE UN\nLa cave", "at": 24, "frames": 24, "y": 0.3}],
    )
    work = tmp_path / "w"
    work.mkdir()
    renderer = Renderer(MEDIA, POST)
    made = await renderer.film(timeline, bench.files, work)
    found = await renderer.render(
        made, POST.profiles.vertical_clean, {"direct": Opening()}, (), work
    )

    async def white(at_s: float) -> list[int]:
        image = await MEDIA.frame(found["direct"], tmp_path / "w.png", at_s=at_s)
        raw = await MEDIA.raster(image, 270, 480)
        lit = [min(raw[n : n + 3]) > 200 for n in range(0, len(raw), 3)]
        return [n // 270 for n, on in enumerate(lit) if on]

    rows = await white(1.5)
    assert len(rows) > 200 and abs((min(rows) + max(rows)) / 2 - 0.3 * 480) < 12
    assert await white(0.8) == [] and await white(2.2) == []


def test_an_editing_program_reads_it_all(bench: Bench, tmp_path: Path) -> None:
    a, m = bench.add(tmp_path / "a", "video", 4), bench.add(tmp_path / "m", "audio", 9)
    timeline = bench.timeline(
        {"asset_id": a, "frames": 48, "speed": 2},
        {"kind": "colour", "colour": "#102030", "frames": 12},
        {"asset_id": a, "frames": 48, "join": {"kind": "dissolve", "frames": 6}},
        sounds=[
            {"id": "m", "asset_id": m, "at": 10, "frames": 60},
            {"id": "n", "asset_id": m, "at": 20, "frames": 60},
            {"id": "e", "asset_id": m, "kind": "effect", "at": 0, "frames": 20},
        ],
        titles=[{"id": "t", "text": "Fin", "at": 60, "frames": 24}],
        ending=12,
    )
    text = write_otio(to_otio(timeline, title="Essai", names={a.hex: "medias/a.mp4"}))
    assert read_otio(text) == timeline
    names = [t["name"] for t in json.loads(text)["tracks"]["children"]]
    assert names == ["Image", "Dialogues", "Ambiance", "Musique", "Musique 2", "Bruitages et voix"]
