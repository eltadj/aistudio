"""The checks of a clip, one module at a time (M6-01 to M6-05), without a network or a GPU."""

from __future__ import annotations

import itertools
import math
import uuid
from collections.abc import Sequence
from pathlib import Path

import pytest

from studio_core.compiler.companions import Beside
from studio_core.config import MediaConfig, load_production_config, load_qc_config
from studio_core.ir import Placement, Predicate, ShotContract, ShotIR
from studio_core.ir.continuity import ContinuitySheet, Hands, RoomPlan, ShotSheet
from studio_core.ir.continuity import Look as Worn
from studio_core.ir.qc import DefectCode
from studio_core.media import MediaTools
from studio_core.perception.cuts import Cut, ShotWindow, align, find_cuts, sample_times
from studio_core.perception.dialogue import Line, compare, wrong_voices
from studio_core.perception.identity import Look, Person, Track, assign, centroid, read_identity
from studio_core.perception.judge import (
    Answer,
    JudgeAnswer,
    Judgement,
    Known,
    Neighbour,
    ends_of_action,
    problems,
    questions,
)
from studio_core.perception.places import at_fault, read_places
from studio_core.perception.speech import Word
from studio_core.perception.verdict import Fault, audited, blocks, confidence_of
from studio_core.post.render import Renderer
from studio_core.stages.model import Placed
from tests.factories import GUS, LAUNDROMAT, MIRA, shot

ROOT = Path(__file__).resolve().parents[2]
QC = load_qc_config(ROOT / "config")
POST = load_production_config(ROOT / "config").post
MEDIA = MediaTools(MediaConfig())


# ---------------------------------------------------------------- the cuts (M6-01)
async def cut_clip(tmp: Path, *lengths: float) -> Path:
    """One colour per shot, cut without a fade."""
    colours = [(200, 60, 60), (60, 60, 200), (60, 180, 60), (220, 200, 60)]
    parts = []
    for n, length in enumerate(lengths):
        path = tmp / f"part{n}.mp4"
        await MEDIA.color_clip(path, width=320, height=576, duration_s=length, rgb=colours[n])
        parts.append((path, 0.0, length))
    return await Renderer(MEDIA, POST).assemble(parts, tmp / "clip.mp4")


async def test_a_clip_with_three_cuts_is_aligned_with_its_shots(tmp_path: Path) -> None:
    """Acceptance M6-01: the shots were asked for 2, 2, 2 and 2 s; the model cut its own way."""
    clip = await cut_clip(tmp_path, 1.5, 2.5, 1.75, 2.25)
    cuts = await find_cuts(MEDIA, clip, QC.cuts)
    assert [c.at_s for c in cuts] == pytest.approx([1.5, 4.0, 5.75], abs=1 / 24)
    asked = [(name, 2.0) for name in ("a", "b", "c", "d")]
    found = align(asked, cuts, 8.0, QC.cuts)
    assert found.unexpected == [] and all(w.cut_seen for w in found.windows)
    assert [w.shot_id for w in found.windows] == ["a", "b", "c", "d"]
    assert [w.end_s for w in found.windows] == pytest.approx([1.5, 4.0, 5.75, 8.0], abs=1 / 24)


def test_a_missing_cut_and_one_nobody_asked_for() -> None:
    asked = [("a", 3.0), ("b", 3.0), ("c", 3.0)]
    # The second shot opens where it should; the third was never cut; a flash at 4.4 s.
    found = align(asked, [Cut(3.2, 0.9), Cut(4.4, 0.4)], 9.0, QC.cuts)
    assert [(w.start_s, w.cut_seen) for w in found.windows] == [(0, True), (3.2, True), (6, False)]
    assert found.unexpected == [Cut(4.4, 0.4)]
    # A clip shorter than asked: its cuts are expected earlier.
    short = align([("a", 4.0), ("b", 4.0)], [Cut(3.0, 0.8)], 6.0, QC.cuts)
    assert [w.end_s for w in short.windows] == [3.0, 6.0]
    one = align([("a", 5.0)], [Cut(2.0, 0.9)], 5.0, QC.cuts)
    assert one.windows == [ShotWindow("a", 0.0, 5.0, True)] and len(one.unexpected) == 1


def test_the_images_looked_at_share_the_clip() -> None:
    windows = [ShotWindow("a", 0, 8, True), ShotWindow("b", 8, 10, True)]
    times = sample_times(windows, 0.5, 12)
    assert [s for s, _ in times] == ["a"] * 5 + ["b"] * 2
    assert times[0][1] == 0.08 and times[4][1] == 7.92 and times[-1][1] == 9.92
    few = sample_times(windows, 2, 6)
    assert len(few) == 6 and {s for s, _ in few} == {"a", "b"}


# ---------------------------------------------------------------- who is who (M6-02)
MIRA_FACE, GUS_FACE = [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]
MIRA_ = Person(MIRA.entity_id, "mira", "a girl", centroid([MIRA_FACE]))
GUS_ = Person(GUS.entity_id, "gus", "a cat", centroid([GUS_FACE]))
SHOT = [ShotWindow("sh1", 0.0, 6.0, True)]


def track(n: int, vectors: Sequence[Sequence[float]], x: float, who: Person | None) -> Track:
    """A figure seen twice a second, standing at `x`."""
    looks = [Look(k / 2, (x - 0.1, 0.2, 0.2, 0.6), v) for k, v in enumerate(vectors)]
    return Track(n, looks, 0.9, who.entity_id if who else None)


def read(*tracks: Track, people: Sequence[Person] = (MIRA_, GUS_)) -> list[tuple[str, object]]:
    found = read_identity(tracks, SHOT, {"sh1": people}, QC.identity)
    return [(f.code, f.entity_id) for f in found.findings]


def test_everybody_in_their_place() -> None:
    tracks = [track(1, [MIRA_FACE] * 12, 0.3, MIRA_), track(2, [GUS_FACE] * 12, 0.7, GUS_)]
    reading = read_identity(tracks, SHOT, {"sh1": [MIRA_, GUS_]}, QC.identity)
    assert reading.findings == []
    assert reading.placed["sh1", MIRA.entity_id] == pytest.approx(0.3)
    assert [round(k.mean, 2) for k in reading.likeness] == [1.0, 1.0]


def test_two_characters_with_each_others_look_are_swapped() -> None:
    """Acceptance M6-02: the girl found by her description has the face of the cat."""
    swapped = [track(1, [GUS_FACE] * 12, 0.3, MIRA_), track(2, [MIRA_FACE] * 12, 0.7, GUS_)]
    assert read(*swapped) == [("ID_SWAP", MIRA.entity_id)]


def test_faces_that_trade_places_on_the_way_are_a_swap() -> None:
    half = [MIRA_FACE] * 7 + [GUS_FACE] * 5, [GUS_FACE] * 7 + [MIRA_FACE] * 5
    codes = read(track(1, half[0], 0.3, None), track(2, half[1], 0.7, None))
    assert ("ID_SWAP", MIRA.entity_id) in codes


def test_somebody_who_stops_looking_like_themself() -> None:
    far = [math.cos(1.0), 0.0, math.sin(1.0)]  # 0.54: still them, but not quite
    tracks = [track(1, [MIRA_FACE] * 6 + [far] * 6, 0.3, MIRA_)]
    reading = read_identity(tracks, SHOT, {"sh1": [MIRA_]}, QC.identity)
    [drift] = reading.findings
    assert (drift.code, drift.start_s, drift.end_s) == ("ID_DRIFT", 3.0, 6.0)
    assert drift.confidence > QC.verdict.thresholds["ID_DRIFT"]
    # One image is a blink, not a drift.
    blink = [*[MIRA_FACE] * 6, far, *[MIRA_FACE] * 5]
    assert read(track(1, blink, 0.3, MIRA_), people=[MIRA_]) == []


def test_somebody_missing_and_somebody_extra() -> None:
    stranger = [0.0, 0.0, 1.0]
    codes = read(track(1, [MIRA_FACE] * 12, 0.3, MIRA_), track(2, [stranger] * 12, 0.7, None))
    assert codes == [("MISSING_ENTITY", GUS.entity_id), ("EXTRA_ENTITY", None)]


def test_the_assignment_is_the_cheapest_of_all() -> None:
    assert assign([[1, 2], [1, 9]]) == [1, 0]  # the greedy choice would cost 10
    assert assign([[4, 1, 3], [2, 0, 5], [3, 2, 2]]) == [1, 0, 2]
    assert assign([[5], [1], [3]]) == [None, 0, None]
    assert assign([]) == [] and assign([[], []]) == [None, None]


# ---------------------------------------------------------------- the judge (M6-03)
def known(ref: object, name: str, kind: str, look: str = "") -> Known:
    return Known(ref.entity_id, ref.slug, name, kind, look)  # type: ignore[attr-defined]


CAST = {
    "mira": known(MIRA, "Mira", "character", "red hair, freckles"),
    "gus": known(GUS, "Gus", "creature"),
    "laundromat": known(LAUNDROMAT, "La laverie", "location"),
}


def scene(n: int, *who: object) -> ShotIR:
    return shot(n).model_copy(
        update={
            "placements": [Placement(entity=e) for e in who],  # type: ignore[arg-type]
            "location": LAUNDROMAT,
            "contract": ShotContract(),
        }
    )


def test_a_question_per_thing_to_check_and_yes_is_always_right() -> None:
    shots = [scene(1, MIRA), scene(2, MIRA, GUS)]
    compared = {MIRA.entity_id, LAUNDROMAT.entity_id}
    asked = questions(shots, CAST, compared=compared, style="Flat colours", at_most=40)
    assert [q.number for q in asked] == list(range(1, len(asked) + 1))
    codes = [q.code for q in asked]
    assert codes.count(DefectCode.ID_DRIFT) == 1  # Gus has no picture to be compared with
    assert {DefectCode.ID_SWAP, DefectCode.EXTRA_ENTITY, DefectCode.ARTIFACT} <= set(codes)
    assert "Flat colours" in next(q.text for q in asked if q.code == DefectCode.STYLE_DRIFT)
    [together] = [q for q in asked if q.code == DefectCode.COMPOSITE_LOOK]  # ST-40
    assert "do Mira and Gus belong to the same picture as the set" in together.text
    assert (together.severity, together.shot_id) == ("high", None)
    alone = questions([scene(1)], CAST, compared=compared, at_most=40)
    assert DefectCode.COMPOSITE_LOOK not in {q.code for q in alone}  # a set with nobody in it
    # What is measured is not asked; too many questions leave the least serious ones out.
    fewer = questions(
        shots,
        CAST,
        compared=compared,
        measured={DefectCode.ID_DRIFT, DefectCode.ID_SWAP},
        at_most=2,
    )
    assert len(fewer) == 2 and DefectCode.ARTIFACT in {q.code for q in fewer}


# ---------------------------------------------------------------- what stays the same (ST-47)
def kept(*, change: str = "none") -> ContinuitySheet:
    """Mira goes out through the door, dressed as her sheet says and not as she usually is."""
    return ContinuitySheet(
        looks=[
            Worn(
                look_id="mira-night",
                entity=MIRA,
                name="Chemise de nuit",
                pictured=False,
                clothes="a white nightgown.",
                shoes="bare feet",
                jewellery="a watch on the left wrist",
            )
        ],
        rooms=[RoomPlan(place=LAUNDROMAT, layout="the machines on the left")],
        shots=[
            ShotSheet(
                shot_id=scene(1).shot_id,
                looks=["mira-night"],
                hands=[Hands(entity=MIRA, opens="a pink bag in the left", ends="the same bag")],
                things="the bag, closed",
                light="morning, from the window",
                behind="the door on the right",
                action="her right hand lowers the handle, then the door opens inwards",
            ),
            ShotSheet(shot_id=scene(2).shot_id, looks=["mira-night"], change=change),  # type: ignore[arg-type]
        ],
    )


def test_the_line_of_the_sheet_is_asked_piece_by_piece() -> None:
    worn = Predicate(
        predicate_id="w", subject=MIRA, kind="wears", value="raincoat", severity="high"
    )
    one = scene(1, MIRA).model_copy(update={"contract": ShotContract(invariants=[worn])})
    before = questions([one], CAST, compared={MIRA.entity_id}, at_most=40)
    asked = questions([one], CAST, compared={MIRA.entity_id}, sheet=kept(), at_most=40)
    texts = [q.text for q in asked]
    said = " ".join(texts)
    for part in (
        "clothes: a white nightgown; shoes: bare feet",
        "jewellery: a watch on the left wrist",
        "on the first image, a pink bag in the left; on the last one, the same bag",
        "the door on the right",
        "her right hand lowers the handle, then the door opens inwards? Look at the images in the",
        "morning, from the window",
        "whatever they wear: same face",
    ):
        assert part in said, part
    # The sheet dresses her: nobody asks for the raincoat of the canon any more.
    assert any("raincoat" in q.text for q in before) and "raincoat" not in said
    codes = [q.code for q in asked]
    assert codes.count(DefectCode.OUTFIT_MISMATCH) == 2
    assert codes.count(DefectCode.CONTINUITY_BREAK) == 6  # five of the sheet, and what vanishes
    assert "from its first image to its last: is everything" in said
    # Seen changing before the next shot: what she wears is only right as the shot opens.
    changing = questions([one], CAST, compared=set(), sheet=kept(change="shown"), at_most=40)
    assert any("as the shot opens: is everything" in q.text for q in changing)


def test_what_vanishes_is_asked_of_any_clip() -> None:
    asked = questions([scene(1, MIRA)], CAST, compared=set(), at_most=40)
    [exists] = [q for q in asked if q.code is DefectCode.CONTINUITY_BREAK]
    assert "goes through something solid" in exists.text and exists.severity == "high"
    assert not blocks("CONTINUITY_BREAK", "high", 0.6, QC.verdict)
    assert blocks("CONTINUITY_BREAK", "high", 0.8, QC.verdict)


def test_a_clip_is_compared_with_the_pictures_of_its_neighbours() -> None:
    before = Neighbour(Beside("before", "ep1.sh00", (MIRA,), place=True, at_once=True), 3, True)
    after = Neighbour(Beside("after", "ep1.sh03", (), place=True), 4)
    shots = [scene(1, MIRA), scene(2, MIRA)]
    asked = questions(shots, CAST, compared=set(), neighbours=[before, after], at_most=40)
    [_, first, last] = [q for q in asked if q.code is DefectCode.CONTINUITY_BREAK]
    assert first.shot_id == shots[0].shot_id and last.shot_id == shots[1].shot_id
    assert "Shot 1, on its first image, next to picture 3, which the shot before it ends on" in (
        first.text
    )
    assert "the same Mira (face, hair, clothes" in first.text and "same hands" in first.text
    assert "Shot 2, on its last image, next to picture 4, which the shot after it opens on" in (
        last.text
    )
    assert "Mira" not in last.text and "same hands" not in last.text


def test_two_images_a_second_are_looked_at() -> None:
    """A pot goes through a tray in half a second: one image every two seconds never saw it."""
    samples = QC.samples
    window = [ShotWindow("a", 0, 5, True)]
    times = [t for _, t in sample_times(window, samples.judge_per_s, samples.judge_images)]
    assert len(times) == 11
    assert max(b - a for a, b in itertools.pairwise(times)) <= 0.5


# ---------------------------------------------------------------- the places (M9-03)
def staged() -> tuple[ShotIR, dict[str, list[Placed]]]:
    """Mira on the left at the door, Gus on the right at the tub, as the shot opens."""
    view = [
        Placed(entity_id=e.entity_id, slug=e.slug, mark=mark, x=x, top=0.2, bottom=0.9)
        for e, mark, x in ((MIRA, "Porte", 0.25), (GUS, "Bac", 0.7))
    ]
    pre = [
        Predicate(predicate_id="a", subject=MIRA, kind="at_mark", value="Porte", severity="medium"),
        Predicate(predicate_id="b", subject=GUS, kind="at_mark", value="Bac", severity="medium"),
        Predicate(predicate_id="c", subject=MIRA, kind="left_of", value="gus", severity="high"),
    ]
    one = scene(1, MIRA, GUS).model_copy(update={"contract": ShotContract(pre=pre)})
    return one, {one.shot_id: view}


def seats(**x: float) -> list[tuple[str, float]]:
    """The defects of a clip where Mira and Gus are there when the shot opens."""
    one, views = staged()
    ids = {"mira": MIRA.entity_id, "gus": GUS.entity_id}
    opening = {(one.shot_id, ids[who]): at for who, at in x.items()}
    found = at_fault(read_places([one], views, opening, QC.places))
    return [(s.predicate.predicate_id, s.confidence) for s in found]


def test_everybody_stands_where_the_view_puts_them() -> None:
    limit = QC.verdict.thresholds["SPATIAL_MISMATCH"]
    assert seats(mira=0.3, gus=0.65) == []
    # The wrong way round: one defect, sure, not three.
    [(which, sure)] = seats(mira=0.75, gus=0.2)
    assert which == "c" and sure > limit
    # Hardly crossed: said, but too close to count.
    [(which, sure)] = seats(mira=0.46, gus=0.44)
    assert which == "c" and sure < limit
    # Still on their side, but far from the mark.
    [(which, sure)] = seats(mira=0.25, gus=0.98)
    assert which == "b" and 0.5 < sure < limit
    # Somebody who is not there is missing, not misplaced.
    assert seats(gus=0.7) == []


def test_the_opening_of_a_shot_is_its_first_second() -> None:
    """Mira opens on the left then crosses: where she ends is not where she opened."""
    walk = Track(
        1,
        [Look(n / 2, (0.1 + 0.05 * n, 0.2, 0.2, 0.6), MIRA_FACE) for n in range(12)],
        0.9,
        MIRA.entity_id,
    )
    reading = read_identity([walk], SHOT, {"sh1": [MIRA_]}, QC.identity, opening_s=1.0)
    where = ("sh1", MIRA.entity_id)
    assert reading.opening[where] == pytest.approx(0.225)
    assert reading.placed[where] == pytest.approx(0.475)
    late = Track(1, [k for k in walk.looks if k.at_s >= 2], 0.9, MIRA.entity_id)
    assert read_identity([late], SHOT, {"sh1": [MIRA_]}, QC.identity).opening == {}


def test_the_judge_is_asked_the_places_on_the_first_image() -> None:
    one, views = staged()
    asked = questions([one], CAST, compared=set(), seen=views, at_most=40)
    texts = [q.text for q in asked if q.code is DefectCode.SPATIAL_MISMATCH]
    assert texts == [
        "Shot 1, on its first image: does Mira stand on the left side of the picture?",
        "Shot 1, on its first image: does Gus stand on the right side of the picture?",
        "Shot 1, on its first image: is Mira to the left of Gus, as the viewer sees it?",
    ]


def test_an_answer_is_complete_or_sent_back() -> None:
    asked = questions([scene(1, MIRA)], CAST, compared=set(), at_most=40)

    def says(number: int, **more: object) -> Answer:
        base = {"verdict": "yes", "confidence": 0.9, "images": [], "seen": "", "fix": ""}
        return Answer.model_validate({"question": number, **base, **more})

    lines = ["Mira, debout."] * 4
    right = JudgeAnswer(watched=lines, answers=[says(q.number) for q in asked], action_over=[3])
    assert problems(right, asked, 4) == []
    wrong = JudgeAnswer(
        watched=lines[:3],
        answers=[says(1, verdict="no", images=[9]), says(1), says(99)],
        action_over=[1, 9],
    )
    said = " | ".join(problems(wrong, asked, 4))
    for part in (
        "no answer",
        "unknown",
        "one answer per",
        "from 1 to 4",
        "what the images",
        "4 in",
        "one number per shot, 1 in all",
        "0 when it is not over",
    ):
        assert part in said


def test_when_a_gesture_is_over() -> None:
    """TM-05: the images Claude names become times of the clip."""
    windows = [ShotWindow("sh01", 0, 2, True), ShotWindow("sh02", 2, 4, True)]
    frames = [("sh01", 0.1), ("sh01", 1.0), ("sh01", 1.9), ("sh02", 2.1), ("sh02", 3.0)]

    def ends(*over: int) -> dict[str, float]:
        return ends_of_action(Judgement([], over), windows, frames)

    assert ends(2, 5) == {"sh01": 1.0, "sh02": 3.0}
    assert ends(0, 0) == {"sh01": 2, "sh02": 4}  # still under way when the shot ends
    assert ends(1, 4) == {}  # nothing had to finish
    assert ends(5, 2) == {}  # an image of another shot says nothing
    assert ends() == {}  # judged before this was asked


# ---------------------------------------------------------------- the lines (M6-04)
def heard(text: str, voice: str = "A", start: float = 0.0) -> list[Word]:
    return [
        Word(w, start + n * 0.3, start + n * 0.3 + 0.25, voice) for n, w in enumerate(text.split())
    ]


LINES = [
    Line("l1", "sh1", "mira", "Tu as vu ma chaussette rouge ?"),
    Line("l2", "sh1", "gus", "Non, je n’ai rien vu du tout."),
]


NO = heard("Non je n'ai rien vu du tout", "B", 3)


def test_a_line_said_otherwise_is_heard() -> None:
    """Acceptance M6-04 (the sound itself is read in tests/integration/test_quality.py)."""
    good = compare(
        LINES,
        [*heard("tu as vu ma chaussette rouge"), *NO],
    )
    assert [s.distance for s in good] == [0, 0]
    assert (good[1].start_s, good[0].voice, good[1].voice) == (3.0, "A", "B")
    bad = compare(LINES, [*heard("tu as vu mon chapeau vert"), *NO])
    limit = QC.dialogue.max_distance
    assert bad[0].distance > limit >= bad[1].distance and bad[0].heard.endswith("chapeau vert")
    silent = compare(LINES, heard("tu as vu ma chaussette rouge"))
    assert silent[1].distance == 1 and silent[1].start_s is None


def test_a_line_in_the_voice_of_somebody_else() -> None:
    lines = [*LINES, Line("l3", "sh2", "mira", "Alors c’est toi qui l’as prise !")]
    said = compare(
        lines,
        [
            *heard("tu as vu ma chaussette rouge", "A"),
            *NO,
            *heard("alors c'est toi qui l'as prise", "B", 6),
        ],
    )
    [wrong] = wrong_voices(said, readable=QC.dialogue.readable)
    assert wrong.other in ("mira", "gus")
    apart = compare(
        LINES,
        [*heard("tu as vu ma chaussette rouge"), *NO],
    )
    assert wrong_voices(apart, readable=0.5) == []
    alone = compare(LINES[:1], heard("tu as vu ma chaussette rouge"))
    assert wrong_voices(alone, readable=0.5) == []


# ---------------------------------------------------------------- the verdict (M6-05)
def fault(severity: str, confidence: float, code: DefectCode = DefectCode.ARTIFACT) -> Fault:
    return Fault(code, severity, confidence, 0, 1, "…")  # type: ignore[arg-type]


def test_the_confidence_falls_with_what_is_wrong() -> None:
    def sure(*faults: Fault, unsure: int = 0) -> float:
        return confidence_of(faults, unsure, QC.verdict, unanswered_costs=0.01)

    assert sure() == QC.verdict.best >= QC.verdict.accept_at
    assert sure(fault("high", 0.9)) < 0.4 < sure(fault("medium", 0.8)) < QC.verdict.accept_at
    assert sure(unsure=3) < sure() and 0 <= sure(*[fault("blocker", 1.0)] * 3) <= 1
    assert blocks("ARTIFACT", "high", 0.85, QC.verdict)
    assert not blocks("ARTIFACT", "high", 0.75, QC.verdict)  # not sure enough of it
    assert not blocks("ARTIFACT", "medium", 0.99, QC.verdict)


def test_one_clip_in_ten_is_looked_at() -> None:
    ids = [uuid.uuid5(uuid.NAMESPACE_URL, str(n)) for n in range(2000)]
    looked = [i for i in ids if audited(i, 0.1)]
    assert 140 < len(looked) < 260 and all(audited(i, 0.1) for i in looked)
    assert not any(audited(i, 0) for i in ids) and all(audited(i, 1) for i in ids)
