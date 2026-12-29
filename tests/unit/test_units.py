"""M4-03: shots grouped into clips. Acceptance, by properties: no unit longer than the model
allows; every shot once, in order."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from studio_core.compiler.units import cast_of, fitted, group_units, unit_key
from studio_core.config import UnitsConfig
from studio_core.errors import InvalidInput
from studio_core.ir import DialogueLine, EntityRef, Placement, ShotIR, StoryTime
from studio_core.ir.generation import GenerationUnitIR
from studio_core.providers.base import DurationRange
from tests.factories import GUS, LAUNDROMAT, MIRA, RED_SOCK, shot

MUSE = DurationRange(min=4, max=30)
CONFIG = UnitsConfig(max_shots=5, settle_s=0.5)
STREET = EntityRef(entity_id=RED_SOCK.entity_id, slug="street")


def one(
    n: int,
    *who: EntityRef,
    seconds: float = 4,
    scene: int = 1,
    location: EntityRef = LAUNDROMAT,
    follows: bool = False,
    speaker: EntityRef | None = None,
) -> ShotIR:
    said = [DialogueLine(line_id=f"l{n}", speaker=speaker, text="Oh!")] if speaker else []
    return shot(n, duration_s=seconds).model_copy(
        update={
            "placements": [Placement(entity=e) for e in who],
            "location": location,
            "time": StoryTime(episode=14, scene=scene, beat=1, shot=n),
            "dialogue": said,
            "continuous_with_previous": follows,
        }
    )


def grouped(shots: list[ShotIR], **kwargs: object) -> list[GenerationUnitIR]:
    return group_units(shots, MUSE, CONFIG, aspect="9:16", **kwargs)  # type: ignore[arg-type]


def ids(units: list[GenerationUnitIR]) -> list[list[int]]:
    return [[int(i[-2:]) for i in u.shot_ids] for u in units]


entities = st.sampled_from([MIRA, GUS, RED_SOCK])
shot_specs = st.lists(
    st.tuples(
        st.integers(2, 60).map(lambda n: n / 2),  # 1 to 30 s
        st.lists(entities, max_size=3, unique_by=lambda e: e.slug),
        st.sampled_from([LAUNDROMAT, STREET]),
        st.integers(0, 1),
    ),
    min_size=1,
    max_size=24,
)


@given(specs=shot_specs, low=st.integers(4, 6), high=st.integers(30, 40), data=st.data())
def test_no_unit_is_too_long_and_no_shot_is_lost(
    specs: list[tuple[float, list[EntityRef], EntityRef, int]],
    low: int,
    high: int,
    data: st.DataObject,
) -> None:
    shots, scene = [], 1
    for n, (seconds, who, place, turn) in enumerate(specs, start=1):
        scene += turn
        shots.append(one(n, *who, seconds=seconds, scene=scene, location=place))
    durations = DurationRange(min=low, max=min(high, 30))
    # Groups of another version of the episode, valid or not.
    cuts = sorted(data.draw(st.sets(st.integers(1, len(shots)), max_size=6)))
    keep = [[s.shot_id for s in shots[a:b]] for a, b in zip([0, *cuts], [*cuts, None], strict=True)]
    for kept in ([], keep):
        units = group_units(shots, durations, CONFIG, aspect="9:16", keep=kept)
        assert [i for u in units for i in u.shot_ids] == [s.shot_id for s in shots]
        assert [s for u in units for s in u.shots] == shots
        assert len({u.unit_id for u in units}) == len(units)
        for unit in units:
            total = sum(s.duration_s for s in unit.shots)
            assert total <= unit.duration_s <= durations.max
            assert unit.duration_s >= durations.min and unit.duration_s < max(low, total) + 1
            assert len(unit.shots) <= CONFIG.max_shots or list(unit.shot_ids) in kept
            assert len({s.location for s in unit.shots}) == 1
            assert len({s.time.scene for s in unit.shots}) == 1


def test_a_unit_changes_with_the_place_the_scene_and_the_faces() -> None:
    assert ids(grouped([one(1, MIRA), one(2, MIRA), one(3, MIRA, location=STREET)])) == [
        [1, 2],
        [3],
    ]
    assert ids(grouped([one(1, MIRA), one(2, MIRA, scene=2)])) == [[1], [2]]
    # One new face at a time.
    assert ids(grouped([one(1, MIRA), one(2, MIRA, GUS)])) == [[1, 2]]
    assert ids(grouped([one(1, MIRA), one(2, GUS, RED_SOCK)])) == [[1], [2]]
    assert ids(grouped([one(1), one(2, MIRA, GUS)])) == [[1], [2]]
    # A voice is somebody too.
    assert cast_of(one(1, MIRA, speaker=GUS)) == {MIRA.entity_id, GUS.entity_id}


def test_a_unit_stays_within_five_shots_and_the_longest_clip() -> None:
    assert ids(grouped([one(n, MIRA, seconds=2) for n in range(1, 8)])) == [[1, 2, 3, 4, 5], [6, 7]]
    long = grouped([one(1, MIRA, seconds=12), one(2, MIRA, seconds=18), one(3, MIRA, seconds=1)])
    assert ids(long) == [[1, 2], [3]]
    assert [u.duration_s for u in long] == [30, 4]  # the model makes 4 s at least
    assert grouped([one(1, MIRA, seconds=4.5)])[0].duration_s == 5
    with pytest.raises(InvalidInput, match=r"ep14.sh01 dure 12 s.*8 s au plus"):
        group_units([one(1, seconds=12)], DurationRange(min=2, max=8), CONFIG, aspect="9:16")


def test_a_unit_that_carries_on_names_the_one_before() -> None:
    units = grouped(
        [one(1, MIRA, follows=True), one(2, MIRA, seconds=28, follows=True), one(3, seconds=9)]
    )
    assert [(u.unit_id, u.previous_unit_id) for u in units] == [
        ("ep14.uA", None),
        ("ep14.uB", "ep14.uA"),
        ("ep14.uC", None),
    ]


def test_the_groups_of_an_episode_hold_when_one_shot_changes() -> None:
    before = [one(n, MIRA, seconds=6) for n in range(1, 11)]
    groups = [u.shot_ids for u in grouped(before)]
    assert ids(grouped(before)) == [[1, 2, 3, 4, 5], [6, 7, 8, 9, 10]]
    # Shot 2 lasts longer: its own unit is cut in two, the other one stays whole.
    after = [s if s.shot_id != "ep14.sh02" else one(2, MIRA, seconds=9) for s in before]
    assert ids(grouped(after)) == [[1, 2, 3, 4], [5, 6, 7, 8, 9], [10]]
    assert ids(grouped(after, keep=groups)) == [[1, 2, 3, 4], [5], [6, 7, 8, 9, 10]]
    # A shot added between two groups is on its own, the groups stay.
    added = [*before[:5], one(11, MIRA), *before[5:]]
    assert ids(grouped(added, keep=groups)) == [[1, 2, 3, 4, 5], [11], [6, 7, 8, 9, 10]]


def test_each_shot_has_its_own_clip_but_those_filmed_together() -> None:
    """ST-37: what the studio asks for now. A clip already filmed holds the shots it was filmed
    with, however many."""
    alone = UnitsConfig(max_shots=1, settle_s=0.5)
    shots = [one(n, MIRA, seconds=2) for n in range(1, 6)]
    made = group_units(shots, MUSE, alone, aspect="9:16")
    assert ids(made) == [[1], [2], [3], [4], [5]] and {u.duration_s for u in made} == {4}
    filmed = [["ep14.sh02", "ep14.sh03", "ep14.sh04"]]
    assert ids(group_units(shots, MUSE, alone, aspect="9:16", keep=filmed)) == [[1], [2, 3, 4], [5]]


def test_a_clip_lasts_what_its_model_can_make() -> None:
    """ST-51: the same shots, by another model: its own shortest clip, cut at the edit; the shots
    stay together."""
    [unit] = group_units(
        [one(1, MIRA, seconds=2.4)], MUSE, UnitsConfig(max_shots=1, settle_s=0.5), aspect="9:16"
    )
    heygen = DurationRange(min=5, max=15)
    assert (unit.duration_s, fitted(unit, heygen).duration_s) == (4, 5)
    assert fitted(unit, heygen).shots == unit.shots
    assert fitted(fitted(unit, heygen), MUSE) == unit


def test_unit_keys_go_on_after_z() -> None:
    assert [unit_key(14, n) for n in (0, 1, 25, 26, 27, 52)] == [
        "ep14.uA",
        "ep14.uB",
        "ep14.uZ",
        "ep14.uAA",
        "ep14.uAB",
        "ep14.uBA",
    ]
    assert grouped([]) == []
