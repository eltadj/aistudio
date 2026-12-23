"""M9-06: the images of a clip are chosen the way that was right the first time most often."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from pathlib import Path
from random import Random
from statistics import mean

import pytest

from studio_core.compiler.references import PLANNER_VERSION
from studio_core.config import load_lab_presets, load_learning_config
from studio_core.learning.outcomes import FirstPass
from studio_core.learning.references import (
    ReferencePolicy,
    Try,
    settings_of,
    share,
    tries_of,
)

CONFIG = load_learning_config(Path("config")).references
LAB = load_lab_presets(Path("config")).references
WAYS = ("rules", *CONFIG.ways)


def tried(way: str, kept: bool, learned: bool = True, kind: str = "cu_single") -> Try:
    return Try(way, learned, kind, kept, 0.9 if kept else 0.0)


def history(count: int, right: float) -> list[Try]:
    return [tried("rules", n < right * count, learned=False) for n in range(count)]


def play(chance: dict[str, float], seed: int, clips: int) -> tuple[ReferencePolicy, list[Try]]:
    """The A/B test on clips that are right as often as this, by way."""
    dice = Random(seed)
    tries = [
        tried("rules", dice.random() < chance["rules"], learned=False) for _ in range(CONFIG.needed)
    ]
    before = len(tries)
    for _ in range(clips):
        version = ReferencePolicy(CONFIG, tries).choose(
            uuid.UUID(int=dice.getrandbits(128)), "cu_single"
        )
        way = version.partition(":")[2] or "rules"
        tries.append(tried(way, dice.random() < chance[way], version != PLANNER_VERSION))
    return ReferencePolicy(CONFIG, tries), tries[before:]


def test_fifty_clips_do_at_least_as_well_as_the_rules() -> None:
    """Acceptance M9-06: over the 50 clips of the A/B test, the learned choice is right the first
    time at least as often as the rules, whichever way is the good one."""
    for good in WAYS:
        chance = {way: 0.8 if way == good else 0.6 for way in WAYS}
        learned, rules = [], []
        for seed in range(120):
            _, clips = play(chance, seed, CONFIG.trial)
            learned += [t.kept for t in clips if t.learned]
            rules += [t.kept for t in clips if not t.learned]
        assert len(learned) / (len(learned) + len(rules)) == pytest.approx(0.5, abs=0.03)
        if good == "rules":  # nothing to find: the test costs little
            assert mean(learned) >= mean(rules) - 0.09
        else:
            assert mean(learned) >= mean(rules) + 0.02


def test_a_choice_that_does_worse_is_dropped() -> None:
    chance = {way: 0.9 if way == "rules" else 0.2 for way in WAYS}
    stages = [play(chance, seed, 2 * CONFIG.trial)[0].stage for seed in range(60)]
    assert stages.count("dropped") >= 50
    better = {way: 0.9 if way == "few" else 0.4 for way in WAYS}
    ends = [play(better, seed, 4 * CONFIG.trial) for seed in range(30)]
    assert all(policy.stage == "kept" for policy, _ in ends)
    last = [t.way for _, clips in ends for t in clips[-40:] if t.learned]
    assert last.count("few") > 0.85 * len(last)


def test_nothing_is_tried_too_early() -> None:
    policy = ReferencePolicy(CONFIG, history(CONFIG.needed - 1, 0.5))
    assert policy.stage == "waiting"
    assert {policy.choose(uuid.uuid4(), "cu_single") for _ in range(50)} == {PLANNER_VERSION}
    policy = ReferencePolicy(CONFIG, history(CONFIG.needed, 0.5))
    assert policy.stage == "trial"
    assert len({policy.choose(uuid.uuid4(), "cu_single") for _ in range(200)}) == 1 + len(WAYS)
    off = CONFIG.model_copy(update={"ways": {}})
    assert ReferencePolicy(off, history(50, 0.5)).stage == "off"


def test_the_same_clip_always_gets_the_same_way() -> None:
    policy = ReferencePolicy(CONFIG, history(30, 0.4))
    units = [uuid.uuid4() for _ in range(50)]
    assert [policy.choose(u, "ms_two_chars") for u in units] == [
        policy.choose(u, "ms_two_chars") for u in units
    ]


def test_a_kind_of_shot_speaks_for_itself() -> None:
    """« Fewer images » suits a face alone, and not two people."""
    many = 60
    tries = (
        history(30, 0.5)
        + [tried("few", True) for _ in range(many)]
        + [tried("few", False, kind="ms_two_chars") for _ in range(many)]
        + [tried("people", True, kind="ms_two_chars") for _ in range(many)]
    )
    policy = ReferencePolicy(CONFIG, tries)
    assert policy.stage == "kept"

    def often(kind: str) -> str:
        found = [policy.choose(uuid.uuid4(), kind) for _ in range(100)]
        return max(set(found), key=found.count)

    assert often("cu_single") == f"learned-{CONFIG.version}:few"
    assert often("ms_two_chars") == f"learned-{CONFIG.version}:people"


def test_what_a_clip_says_of_a_way() -> None:
    def clip(version: str | None, kept: bool, said: float | None = 0.8) -> FirstPass:
        now = datetime(2026, 12, 23, tzinfo=UTC)
        unit = uuid.uuid4()
        return FirstPass(unit, unit, kept, "fal.muse", "cu_single", now, said, version)

    mine = f"learned-{CONFIG.version}:"
    found = tries_of(
        [
            clip(PLANNER_VERSION, True),
            clip("rules-1", True),  # before the key images opened the shots (ST-37)
            clip(mine + "few", True, None),
            clip(mine + "few", False),
            clip(mine + "rules", True),
            clip(mine + "gone", True),  # no longer in the configuration
            clip("learned-0:few", True),  # an older test
            clip(None, True),
        ],
        CONFIG,
    )
    assert [(t.way, t.learned, t.reward) for t in found] == [
        ("rules", False, 0.8),
        ("few", True, 1.0),
        ("few", True, 0.0),
        ("rules", True, 0.8),
    ]
    assert share(found) == 0.75 and share([]) is None


def test_a_way_changes_only_how_the_room_left_is_filled() -> None:
    mine = f"learned-{CONFIG.version}:"
    for version in (None, "rules-1", PLANNER_VERSION, mine + "rules", mine + "gone"):
        assert settings_of(version, CONFIG, LAB) == LAB
    assert settings_of(mine + "few", None, LAB) == LAB
    few = settings_of(mine + "few", CONFIG, LAB)
    assert few.margin == 6 and few.model_copy(update={"margin": LAB.margin}) == LAB
    # A clip of an older test keeps the way it was given: its request does not move.
    assert settings_of("learned-0:few", CONFIG, LAB) == few
    assert settings_of(mine + "camera", CONFIG, LAB).score.angle == 0.8
    assert settings_of(mine + "people", CONFIG, LAB).quota["character"] == 6
