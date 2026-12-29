"""The timeline, the subtitles and the files of an episode (M8-01 to M8-04), on real FFmpeg."""

from __future__ import annotations

import itertools
import json
import subprocess
import uuid
from pathlib import Path

import pytest

from studio_core.config import MediaConfig, load_production_config
from studio_core.ir.base import EntityRef
from studio_core.ir.story import DialogueLine
from studio_core.media import MediaTools
from studio_core.media.synth import tone_pcm, wav_bytes
from studio_core.post.captions import Caption, Word, ass, captions, place, shifted, srt, wrap
from studio_core.post.render import Opening, Renderer, frame_of
from studio_core.post.timeline import (
    Source,
    SourceShot,
    Timeline,
    edit,
    read_otio,
    to_otio,
    write_otio,
)

ROOT = Path(__file__).resolve().parents[2]
POST = load_production_config(ROOT / "config").post
MEDIA = MediaTools(MediaConfig())
MIRA = EntityRef(entity_id=uuid.uuid4(), slug="mira")


def said(n: int, text: str) -> DialogueLine:
    return DialogueLine(line_id=f"ep1.s1.l{n}", speaker=MIRA, text=text)


def source(name: str, seconds: float, *lengths: float, **more: object) -> Source:
    shots = tuple(
        SourceShot(uuid.uuid4(), f"ep1.{name}{n}", length) for n, length in enumerate(lengths, 1)
    )
    return Source(
        unit_key=f"ep1.{name}",
        take_id=uuid.uuid4(),
        asset_id=uuid.uuid4(),
        sha256=name * 8,
        seconds=seconds,
        shots=shots,
        **more,  # type: ignore[arg-type]
    )


def film(*sources: Source) -> Timeline:
    return edit(sources, fps=24, aspect="9:16", tail_s=0.3)


# ---------------------------------------------------------------- the timeline (M8-01)
def test_the_film_lasts_the_sum_of_its_shots() -> None:
    made = film(source("uA", 6, 2.5, 3), source("uB", 4, 2))
    assert [(c.start, c.frames) for c in made.cuts] == [(0, 60), (60, 72), (0, 48)]
    assert made.seconds == 7.5
    assert made.starts() == [0, 60, 132]
    # The two shots of the first clip follow each other in it: one piece.
    assert [(r.cut.start, r.frames) for r in made.runs()] == [(0, 132), (0, 48)]


def test_a_clip_is_not_cut_while_somebody_speaks() -> None:
    made = film(source("uA", 6, 2, 2, speech_end_s=4.6))
    assert made.seconds == pytest.approx(4.9, abs=1 / 24)
    # Never past the end of the clip.
    assert film(source("uA", 6, 2, 2, speech_end_s=5.95)).seconds == 6


def test_a_clip_is_not_cut_in_the_middle_of_a_gesture() -> None:
    """TM-05: a shot of two seconds in a clip of four, whose gesture is over at 2.9 s."""
    made = edit(
        [source("uA", 4, 2, action_end_s=2.9)], fps=24, aspect="9:16", tail_s=0.3, hold_s=0.2
    )
    assert made.seconds == pytest.approx(3.1, abs=1 / 24)
    assert film(source("uA", 4, 2, action_end_s=1.2)).seconds == 2  # never shorter than asked
    assert film(source("uA", 4, 2, action_end_s=4)).seconds == 4  # nor past the end of the clip
    both = film(source("uA", 4, 2, action_end_s=2.5, speech_end_s=3.2))
    assert both.seconds == pytest.approx(3.5, abs=1 / 24)


def test_a_clip_shorter_than_asked_keeps_its_rhythm() -> None:
    made = film(source("uA", 3, 2, 4))
    assert [c.frames for c in made.cuts] == [24, 48]


def test_measured_cuts_win_over_the_plan() -> None:
    made = film(source("uA", 6, 2, 2, cuts=(0.0, 2.5)))
    assert [(c.start, c.frames) for c in made.cuts] == [(0, 60), (60, 48)]


def test_an_instant_of_a_clip_in_the_film() -> None:
    a, b = source("uA", 6, 2.5, 3), source("uB", 4, 2)
    made = film(a, b)
    assert made.film_time(b.asset_id, 1.0) == 6.5
    assert made.film_time(b.asset_id, 3.0) is None  # cut off


def test_the_timeline_is_written_and_read_back() -> None:
    a = source("uA", 6, 2.5, 3)
    a = Source(
        **{**a.__dict__, "shots": (SourceShot(uuid.uuid4(), "ep1.sh01", 2.5, (said(1, "Oh."),)),)}
    )
    b = source("uB", 4, 2)
    made = film(a, b)
    text = write_otio(to_otio(made, title="Épisode 1"))
    assert read_otio(text) == made
    data = json.loads(text)
    assert data["OTIO_SCHEMA"].startswith("Timeline")
    clip = data["tracks"]["children"][0]["children"][0]
    reference = clip["media_references"][clip["active_media_reference_key"]]
    assert reference["target_url"] == "medias/ep1.uA.mp4"
    assert reference["available_range"]["duration"]["value"] == 144


# ---------------------------------------------------------------- subtitles (M8-03)
def test_a_line_is_shown_while_it_is_said() -> None:
    lines = [("l1", "Bonjour à tous !"), ("l2", "La chaussette rouge a disparu.")]
    heard = [
        Word("bonjour", 0.5, 0.9),
        Word("à", 0.9, 1.0),
        Word("tous", 1.0, 1.4),
        Word("la", 2.0, 2.1),
        Word("chaussete", 2.1, 2.6),  # heard a little differently
        Word("rouge", 2.6, 2.9),
        Word("a", 2.9, 3.0),
        Word("disparu", 3.0, 3.5),
    ]
    found = place(lines, heard, [(0, 2), (2, 4)])
    assert [(s.start_s, s.end_s, s.heard) for s in found] == [(0.5, 1.4, True), (2.0, 3.5, True)]
    shown = captions(found, POST.captions)
    assert [c.text for c in shown] == ["Bonjour à tous !", "La chaussette rouge a disparu."]
    for c, (start, end) in zip(shown, [(0.5, 1.4), (2.0, 3.5)], strict=True):
        assert abs(c.start_s - start) <= 0.15 and abs(c.end_s - end) <= 0.15


def test_a_word_nobody_heard_takes_its_place_between_the_others() -> None:
    found = place(
        [("l1", "Où est ma chaussette ?")],
        [Word("où", 1, 1.2), Word("est", 1.2, 1.4), Word("chaussette", 2, 2.6)],
        [(0, 4)],
    )
    assert [(w.text, w.start_s, w.end_s) for w in found[0].words] == [
        ("Où", 1, 1.2),
        ("est", 1.2, 1.4),
        ("ma", 1.4, 2),
        ("chaussette ?", 2, 2.6),
    ]


def test_without_words_a_line_follows_the_speech_heard() -> None:
    lines = [("l1", "Un deux trois."), ("l2", "Quatre.")]
    window = (3.0, 7.0)
    each = place(lines, [], [window, window], speaking=[(3.4, 4.6), (5.0, 5.5)])
    assert [(s.start_s, s.end_s, s.heard) for s in each] == [(3.4, 4.6, False), (5.0, 5.5, False)]
    # One stretch for both: each its part of it, in proportion to its words.
    one = place(lines, [], [window, window], speaking=[(3.4, 5.4)])
    assert one[0].start_s == 3.4 and one[1].end_s == 5.4
    assert one[0].end_s == one[1].start_s
    assert one[0].end_s - one[0].start_s > one[1].end_s - one[1].start_s
    # Nothing at all: the time of the shot.
    alone = place(lines[:1], [], [window])
    assert (alone[0].start_s, alone[0].end_s) == window


def test_a_long_line_is_cut_where_it_breathes() -> None:
    text = (
        "Je te l’avais dit, cette machine avale les chaussettes. "
        "Personne ne me croit jamais, et pourtant elle a encore frappé cette nuit."
    )
    words = text.split()
    heard = [Word(w, n * 0.3, n * 0.3 + 0.28) for n, w in enumerate(words)]
    shown = captions(place([("l1", text)], heard, [(0, 12)]), POST.captions)
    assert " ".join(c.text for c in shown) == text  # the words of the script, all of them
    assert shown[0].lines == ("Je te l’avais dit,",)
    for c in shown:
        assert len(c.lines) <= 2 and all(len(row) <= 32 for row in c.lines)
    assert all(a.end_s <= b.start_s for a, b in itertools.pairwise(shown))


def test_marks_of_delivery_are_not_shown() -> None:
    found = place([("l1", "[whispers] Chut… — il dort.")], [], [(0, 2)])
    assert [w.text for w in found[0].words] == ["Chut… —", "il", "dort."]


def test_wrap_balances_two_lines() -> None:
    assert wrap("Bonjour", 28, 2) == ("Bonjour",)
    assert wrap("La chaussette rouge a encore disparu", 28, 2) == (
        "La chaussette rouge",
        "a encore disparu",
    )
    assert wrap("mot " * 30, 28, 2) is None


def test_subtitle_files() -> None:
    items = [Caption(0.5, 1.4, ("Bonjour",)), Caption(61.25, 62, ("Deux", "{lignes}"))]
    assert srt(items) == (
        "1\n00:00:00,500 --> 00:00:01,400\nBonjour\n\n"
        "2\n00:01:01,250 --> 00:01:02,000\nDeux\n{lignes}\n"
    )
    text = ass(items, POST.captions, width=1080, height=1920)
    assert "PlayResY: 1920" in text
    assert "Dialogue: 0,0:01:01.25,0:01:02.00,Default,,0,0,0,,Deux\\N(lignes)" in text
    assert srt(shifted(items, 2)).splitlines()[1].startswith("00:00:02,500")


# ---------------------------------------------------------------- the files (M8-02, M8-04)
async def clip(
    path: Path, rgb: tuple[int, int, int], seconds: float, *, hz: float | None = 300
) -> Path:
    return await MEDIA.color_clip(
        path, width=720, height=1280, duration_s=seconds, rgb=rgb, tone_hz=hz
    )


async def colour(path: Path, at_s: float, tmp: Path) -> tuple[int, int, int]:
    image = await MEDIA.frame(path, tmp / f"at-{path.stem}-{at_s}.png", at_s=at_s)
    raw = await MEDIA.raster(image, 8, 14)
    return raw[0], raw[1], raw[2]


def frames_of(path: Path) -> int:
    out = subprocess.run(
        [
            *("ffprobe", "-v", "error", "-select_streams", "v", "-count_frames"),
            *("-show_entries", "stream=nb_read_frames", "-of", "csv=p=0", str(path)),
        ],
        capture_output=True,
        check=True,
        text=True,
    )
    return int(out.stdout.strip().strip(","))


def near(found: tuple[int, int, int], wanted: tuple[int, int, int]) -> bool:
    return all(abs(a - b) <= 12 for a, b in zip(found, wanted, strict=True))


RED, GREEN, BLUE = (200, 40, 40), (40, 160, 60), (40, 60, 200)


async def test_the_film_and_its_files(tmp_path: Path) -> None:
    """Two clips, a third without sound: the length to the image, the level of the sound, the
    three openings and the proxy at their size."""
    a, b, c = source("uA", 4, 1.5, 1.5), source("uB", 4, 2), source("uC", 4, 1.5)
    clips = {
        a.sha256: await clip(tmp_path / "a.mp4", RED, 4),
        b.sha256: await clip(tmp_path / "b.mp4", GREEN, 4, hz=500),
        c.sha256: await clip(tmp_path / "c.mp4", BLUE, 4, hz=None),
    }
    timeline = film(a, b, c)
    assert timeline.frames == 156
    renderer = Renderer(MEDIA, POST)
    work = tmp_path / "work"
    work.mkdir()
    made = await renderer.film(timeline, clips, work)
    assert frames_of(made.images) == 156
    for at, wanted in ((0.5, RED), (2.9, RED), (3.1, GREEN), (4.9, GREEN), (5.1, BLUE)):
        assert near(await colour(made.images, at, tmp_path), wanted), at
    info = await MEDIA.probe(made.sound)
    assert info.duration_ms == 6500

    head = 48
    openings = {
        "direct": Opening(head),
        "close": Opening(head, zoom=1.25),
        "moment": Opening(head, teaser=78),
    }
    lines = [Caption(0.2, 2.4, ("Bonjour à tous",))]
    masters = await renderer.render(made, POST.profiles.vertical_master, openings, lines, work)
    assert list(masters) == ["direct", "close", "moment"]
    for name, path in masters.items():
        info = await MEDIA.probe(path)
        assert (info.width, info.height, info.fps) == (1080, 1920, 24)
        assert info.video_codec == "h264" and info.audio_sample_rate == 48000
        wanted = 156 + (head if name == "moment" else 0)
        assert abs(frames_of(path) - wanted) <= 1
        assert info.duration_ms is not None
        assert abs(info.duration_ms - wanted / 24 * 1000) <= 1000 / 24 + 25
        level = await renderer.measure(path)
        assert level is not None and abs(level.integrated + 14) <= 1
        assert level.peak <= -0.5
    # The moment is shown first, then the film from its start.
    assert near(await colour(masters["moment"], 0.5, tmp_path), GREEN)
    assert near(await colour(masters["moment"], 2.5, tmp_path), RED)

    # The subtitle is drawn at the bottom of the frame, on the masters only.
    bare = await renderer.render(
        made, POST.profiles.vertical_clean, {"direct": Opening(head)}, lines, work
    )

    async def white(path: Path, at_s: float) -> int:
        image = await MEDIA.frame(path, tmp_path / "white.png", at_s=at_s)
        raw = await MEDIA.raster(image, 270, 480)
        rows = [
            y for y in range(480) for x in range(270) if min(raw[(y * 270 + x) * 3 :][:3]) > 200
        ]
        assert all(300 < y < 390 for y in rows)
        return len(rows)

    assert await white(masters["direct"], 1.0) > 100
    assert await white(masters["direct"], 2.2) > 100  # past the opening, in the body
    assert await white(masters["direct"], 2.6) == 0
    assert await white(bare["direct"], 1.0) == 0

    proxy = await renderer.render(
        made, POST.profiles.review_proxy, {"direct": Opening(head)}, lines, work
    )
    info = await MEDIA.probe(proxy["direct"])
    assert (info.width, info.height) == (540, 960)


async def test_a_clip_almost_of_the_shape_of_the_film_has_no_bars(tmp_path: Path) -> None:
    """ST-50: 768x1344 is a hair wider than 9:16. Its edges are cut; a landscape clip is shown
    whole. A clip of the exact frame is not touched."""

    async def edges(width: int, height: int) -> list[tuple[int, int, int]]:
        name = f"{width}"
        src = await MEDIA.color_clip(
            tmp_path / f"{name}.mp4", width=width, height=height, duration_s=1, rgb=RED
        )
        dst = tmp_path / f"{name}-fit.mp4"
        await MEDIA.normalize_video(src, dst, width=720, height=1280)
        info = await MEDIA.probe(dst)
        assert (info.width, info.height, info.fps) == (720, 1280, 24)
        image = await MEDIA.frame(dst, tmp_path / f"{name}.png", at_s=0.5)
        raw = await MEDIA.raster(image, 72, 128)
        middles = [(row * 72 + 36) * 3 for row in (0, 64, 127)]
        return [(raw[at], raw[at + 1], raw[at + 2]) for at in middles]

    for size in ((768, 1344), (1080, 1890), (720, 1280)):
        assert all(near(c, RED) for c in await edges(*size)), size
    top, middle, bottom = await edges(1280, 720)
    assert near(middle, RED) and not near(top, RED) and not near(bottom, RED)


async def test_a_silent_film_stays_silent(tmp_path: Path) -> None:
    a = source("uA", 4, 4)
    clips = {a.sha256: await clip(tmp_path / "a.mp4", RED, 4, hz=None)}
    renderer = Renderer(MEDIA, POST)
    made = await renderer.film(film(a), clips, tmp_path)
    found = await renderer.render(
        made, POST.profiles.review_proxy, {"direct": Opening()}, [], tmp_path
    )
    assert frames_of(found["direct"]) == 96
    assert await renderer.measure(found["direct"]) is None


async def test_a_line_said_again_replaces_what_was_heard(tmp_path: Path) -> None:
    """A dub: silence around the line stays, the line has the new sound."""
    source_clip = await clip(tmp_path / "a.mp4", RED, 4, hz=300)
    voice = tmp_path / "voice.wav"
    voice.write_bytes(wav_bytes(tone_pcm(1.0, frequency=1200), sample_rate=48000))
    dubbed = await Renderer(MEDIA, POST).dub(source_clip, [(voice, 1.0, 2.0)], tmp_path / "d.mp4")
    info = await MEDIA.probe(dubbed)
    assert info.duration_ms is not None and abs(info.duration_ms - 4000) <= 42
    pcm = await MEDIA.pcm(dubbed, sample_rate=48000)

    def crossings(start: float, end: float) -> float:
        import array

        samples = array.array("h", pcm[int(start * 48000) * 2 : int(end * 48000) * 2])
        ups = sum(1 for x, y in itertools.pairwise(samples) if x < 0 <= y)
        return ups / (end - start)

    assert crossings(0.2, 0.9) == pytest.approx(300, abs=5)
    assert crossings(1.1, 1.9) == pytest.approx(1200, abs=10)
    assert crossings(2.1, 3.8) == pytest.approx(300, abs=5)


def test_frames() -> None:
    assert frame_of("9:16", 1080) == (1080, 1920)
    assert frame_of("16:9", 1080) == (1920, 1080)
    assert frame_of("1:1", 540) == (540, 540)
