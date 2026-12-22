"""M4-01: a script becomes shots. Acceptance: the durations add up to the target ± 2 s and
every line is said in exactly one shot."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from studio_core.agents.production import ProductionAgents, ShotBrief
from studio_core.agents.prompts import PromptLibrary
from studio_core.compiler.lowering import (
    CastEntry,
    ShotListDraft,
    ShotListInvalid,
    check_length,
    fit_durations,
    lower_story,
    speech_seconds,
)
from studio_core.config import load_llm_config, load_production_config
from studio_core.errors import AgentOutputInvalid, InvalidInput
from studio_core.ir import DialogueLine, StoryIR
from studio_core.providers.fake import FakeLLM
from studio_core.settings import AgentModels
from tests.factories import GUS, LAUNDROMAT, MIRA, RED_SOCK, story

ROOT = Path(__file__).resolve().parents[2]
CONFIG = load_production_config(ROOT / "config")
RULES = CONFIG.shots
CAST: Mapping[str, CastEntry] = {
    "mira": CastEntry(MIRA, "character", "Mira", "girl, 12, yellow raincoat"),
    "gus": CastEntry(GUS, "creature", "Gus", "small round cleaning robot"),
    "laundromat": CastEntry(LAUNDROMAT, "location", "Moon Laundromat"),
    "red-sock": CastEntry(RED_SOCK, "prop", "red sock"),
}


def draft_shot(beat: str = "ep14.s1.b1", **changes: Any) -> dict[str, Any]:
    return {
        "beat_id": beat,
        "duration_s": 6,
        "framing": "medium",
        "yaw_deg": 0,
        "pitch_deg": 0,
        "lens_mm": 35,
        "move": "static",
        "placements": [
            {"entity": "gus", "mark": None, "facing": "camera", "action": "rolls to the bin"}
        ],
        "line_ids": [],
        "description": "Gus rolls to the lost-and-found bin.",
        "intent": "curiosity",
        "continuous_with_previous": False,
        **changes,
    }


def draft(*shots: dict[str, Any]) -> ShotListDraft:
    return ShotListDraft.model_validate({"shots": list(shots)})


def full_list(seconds: float = 6) -> ShotListDraft:
    """Five shots of the demo script, all of `seconds`."""
    mira = {"entity": "mira", "mark": "counter", "facing": "left", "action": "raises the scarf."}
    return draft(
        draft_shot(duration_s=seconds, framing="wide"),
        draft_shot(duration_s=seconds, continuous_with_previous=True),
        draft_shot(duration_s=seconds),
        draft_shot("ep14.s1.b2", duration_s=seconds, placements=[mira]),
        draft_shot(
            "ep14.s1.b2",
            duration_s=seconds,
            placements=[mira, {**mira, "entity": "red-sock", "action": ""}],
            line_ids=["ep14.s1.l1"],
            yaw_deg=270,
        ),
    )


def test_shots_take_their_ids_time_and_words_from_the_script() -> None:
    shots = lower_story(story(), full_list(), CAST, RULES)
    assert [s.shot_id for s in shots] == [f"ep14.sh0{n}" for n in range(1, 6)]
    assert [(s.time.scene, s.time.beat, s.time.shot) for s in shots] == [
        (1, 1, 1),
        (1, 1, 2),
        (1, 1, 3),
        (1, 2, 4),
        (1, 2, 5),
    ]
    assert [s.time.pos for s in shots] == sorted(s.time.pos for s in shots)
    assert abs(sum(s.duration_s for s in shots) - 45) <= RULES.tolerance_s
    # The line is copied from the script, never from the agent.
    assert [line for s in shots for line in s.dialogue] == story().scenes[0].beats[1].dialogue
    last = shots[-1]
    assert last.location == LAUNDROMAT
    assert last.camera.yaw_deg == -90
    assert [(p.entity, p.action, p.facing) for p in last.placements] == [
        (MIRA, "raises the scarf", "left"),
        (RED_SOCK, "", "left"),
    ]
    assert [s.continuous_with_previous for s in shots] == [False, True, False, False, False]


def test_a_shot_never_carries_on_from_another_scene() -> None:
    base = story()
    second = base.scenes[0].model_copy(
        update={
            "scene_id": "ep14.s2",
            "beats": [base.scenes[0].beats[0].model_copy(update={"beat_id": "ep14.s2.b1"})],
        }
    )
    two = base.model_copy(update={"scenes": [*base.scenes, second], "target_seconds": 20})
    shots = lower_story(
        two,
        draft(
            draft_shot(continuous_with_previous=True),
            draft_shot("ep14.s1.b2", line_ids=["ep14.s1.l1"]),
            draft_shot("ep14.s2.b1", continuous_with_previous=True),
        ),
        CAST,
        RULES,
    )
    assert [s.continuous_with_previous for s in shots] == [False, False, False]
    assert shots[2].time.scene == 2


@pytest.mark.parametrize(
    ("shots", "expected"),
    [
        ([], "the list is empty"),
        ([draft_shot()], "beat ep14.s1.b2: no shot shows it"),
        ([draft_shot(), draft_shot("ep14.s9")], "beat 'ep14.s9' is not in the script"),
        (
            [draft_shot("ep14.s1.b2", line_ids=["ep14.s1.l1"]), draft_shot()],
            "follow the order of the beats",
        ),
        (
            [draft_shot(), draft_shot("ep14.s1.b2")],
            "line ep14.s1.l1 must be said in exactly one of its shots, found 0",
        ),
        (
            [
                draft_shot(),
                draft_shot("ep14.s1.b2", line_ids=["ep14.s1.l1"]),
                draft_shot("ep14.s1.b2", line_ids=["ep14.s1.l1"]),
            ],
            "found 2",
        ),
        (
            [draft_shot(line_ids=["ep14.s1.l1"]), draft_shot("ep14.s1.b2")],
            "beat ep14.s1.b1: line 'ep14.s1.l1' is not one of its lines",
        ),
        (
            [
                draft_shot(
                    placements=[
                        {"entity": "zorro", "mark": None, "facing": "camera", "action": ""},
                        {"entity": "laundromat", "mark": None, "facing": "camera", "action": ""},
                        {"entity": "mira", "mark": None, "facing": "camera", "action": ""},
                        {"entity": "gus", "mark": None, "facing": "camera", "action": ""},
                        {"entity": "gus", "mark": None, "facing": "left", "action": ""},
                    ]
                ),
                draft_shot("ep14.s1.b2", line_ids=["ep14.s1.l1"]),
            ],
            "'zorro' is not an entity you were given; shot 1: laundromat is a place: the shot is "
            "already set there; shot 1: mira is not in the cast of beat ep14.s1.b1; shot 1: gus "
            "is placed twice",
        ),
    ],
)
def test_a_list_that_leaves_the_script_is_refused(
    shots: list[dict[str, Any]], expected: str
) -> None:
    with pytest.raises(ShotListInvalid) as caught:
        lower_story(story(), draft(*shots), CAST, RULES)
    assert expected in str(caught.value)


@given(
    wanted=st.lists(st.floats(0.1, 30), min_size=1, max_size=20),
    target=st.integers(15, 90),
    spoken=st.lists(st.floats(0, 8), min_size=20, max_size=20),
)
def test_lengths_fit_the_target_or_are_refused(
    wanted: list[float], target: int, spoken: list[float]
) -> None:
    said = spoken[: len(wanted)]
    try:
        lengths = fit_durations(wanted, said, target, RULES)
    except ShotListInvalid:
        shortest = sum(max(RULES.min_s, s) for s in said)
        longest = sum(max(RULES.max_s, s) for s in said)
        step = RULES.step_s * len(wanted)
        assert shortest + step > target + RULES.tolerance_s or longest < target - RULES.tolerance_s
        return
    assert abs(sum(lengths) - target) <= RULES.tolerance_s
    assert all(
        length >= max(RULES.min_s, s) - 1e-6 for length, s in zip(lengths, said, strict=True)
    )
    assert all(length % RULES.step_s == 0 for length in lengths)


def test_lengths_keep_the_rhythm_that_already_fits() -> None:
    assert fit_durations([3, 5.2, 7], [0, 0, 0], 15, RULES) == [3, 5, 7]
    # Twice too long: every shot is shortened, the long one the most.
    assert fit_durations([10, 20], [0, 0], 15, RULES) == [5, 10]
    # What is said is never cut.
    assert fit_durations([4, 12, 12], [0, 9.8, 0], 15, RULES) == [1.5, 10, 3.5]


def test_a_script_too_talkative_is_refused_before_paying() -> None:
    def talking(*texts: str) -> StoryIR:
        base = story()
        beat = (
            base.scenes[0]
            .beats[1]
            .model_copy(
                update={
                    "dialogue": [
                        DialogueLine(line_id=f"l{n}", speaker=MIRA, text=t)
                        for n, t in enumerate(texts)
                    ]
                }
            )
        )
        scene = base.scenes[0].model_copy(update={"beats": [base.scenes[0].beats[0], beat]})
        return base.model_copy(update={"scenes": [scene]})

    check_length(talking("Bonjour."), RULES)
    with pytest.raises(InvalidInput, match="Les répliques durent environ"):
        check_length(talking(*(["x" * 300] * 3)), RULES)
    with pytest.raises(InvalidInput, match="coupez-la en plusieurs"):
        check_length(talking("x" * 500), RULES)
    line = DialogueLine(line_id="l", speaker=MIRA, text="a" * 14)
    assert speech_seconds([line, line], RULES) == pytest.approx(2.8)


class _Budget:
    """Records what the agent reserves, and on whose account."""

    def __init__(self) -> None:
        self.scopes: list[tuple[str, uuid.UUID | None]] = []

    def spend(self, **kwargs: Any) -> _Budget:
        self.scopes.append((kwargs["scope"], kwargs["episode_id"]))
        return self

    async def __aenter__(self) -> _Budget:
        return self

    async def __aexit__(self, *_: object) -> None: ...

    def record(self, usd: Decimal, units: int = 0) -> None: ...


def agents(llm: FakeLLM, budget: _Budget) -> ProductionAgents:
    return ProductionAgents(
        llm=llm,
        budget=budget,  # type: ignore[arg-type]
        config=load_llm_config(ROOT / "config"),
        models=AgentModels(),
        prompts=PromptLibrary(ROOT / "agents/prompts"),
        production=CONFIG,
    )


BRIEF = ShotBrief(
    series="Moon Laundromat",
    story=story(),
    cast=CAST,
    style={"look": "flat 2D, soft grain"},
    marks={"laundromat": ["counter", "door"]},
)


async def test_the_cinematographer_is_told_what_is_wrong_and_corrects_it() -> None:
    bad = draft(draft_shot(), draft_shot("ep14.s1.b2"))
    answers = iter([bad, full_list()])
    llm, budget = FakeLLM(lambda call: next(answers)), _Budget()
    studio, episode = agents(llm, budget), uuid.uuid4()
    prepared = studio.shots(BRIEF)
    assert studio.estimate(prepared).usd > 0

    run = await studio.run(prepared, episode_id=episode)

    assert run.attempts == 2
    assert [s.shot_id for s in run.output][:1] == ["ep14.sh01"]
    assert budget.scopes == [("episode", episode)] * 2
    first, second = llm.calls
    assert first.purpose == "production.lower_story"
    assert first.model == AgentModels().cinematographer
    assert first.metadata["episode_id"] == str(episode)
    assert "flat 2D, soft grain" in first.system
    assert "Marks of the set: counter, door" in first.prompt
    assert 'line ep14.s1.l1, mira (whispered), about 1.5 s: "That\'s the sock!"' in first.prompt
    assert "- red-sock: red sock" in first.prompt
    assert "line ep14.s1.l1 must be said in exactly one" in second.prompt


async def test_three_bad_lists_are_a_visible_failure() -> None:
    llm = FakeLLM(default=draft(draft_shot()))
    with pytest.raises(AgentOutputInvalid, match="a shot list of the script after 3 attempts"):
        await (studio := agents(llm, _Budget())).run(studio.shots(BRIEF), episode_id=uuid.uuid4())
