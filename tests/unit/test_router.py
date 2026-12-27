"""M9-07: which video model films a clip. The first one of the configuration, until another does
better on that kind of shot for a price that stays close."""

from __future__ import annotations

from pathlib import Path

import pytest

from studio_core.config import load_learning_config
from studio_core.ir.generation import GenerationUnitIR
from studio_core.learning.canaries import load_canaries
from studio_core.learning.router import CANARY, FIRST_PASS, Mark, Router, can_film
from studio_core.providers.base import DurationRange, ModelCapabilities
from studio_core.providers.registry import load_capabilities
from tests.factories import shot

CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"
CONFIG = load_learning_config(CONFIG_DIR).router
FAKE = load_capabilities(CONFIG_DIR).get("fake.video")


def model(name: str, usd: float = 0.1) -> ModelCapabilities:
    return FAKE.model_copy(update={"backend_id": name, "cost_usd_per_s": usd})


FIRST, OTHER = model("first"), model("other")


def chosen(marks: list[Mark], shot_class: str = "cu_single", *others: ModelCapabilities) -> str:
    return Router(CONFIG, marks).choose([FIRST, *(others or (OTHER,))], shot_class).backend_id


def kept(backend: str, value: float, n: int, shot_class: str = "cu_single") -> Mark:
    return Mark(backend, shot_class, FIRST_PASS, value, n)


def test_nothing_known_changes_nothing() -> None:
    assert chosen([]) == "first"
    # The other one shines, but nothing says what the first is worth: nothing to compare.
    assert chosen([kept("other", 1.0, 40)]) == "first"
    assert chosen([kept("first", 0.2, 40), kept("other", 1.0, 3)]) == "first"
    # Marks of something else (how good Claude's eyes are) are not marks of a video model.
    judge = Mark("other", "judge", "defect_recall", 1.0, 400)
    assert chosen([kept("first", 0.2, 40), judge]) == "first"


def test_the_one_that_does_better_films() -> None:
    marks = [kept("first", 0.5, 40), kept("other", 0.9, 40)]
    assert chosen(marks) == "other"
    assert chosen([kept("first", 0.85, 40), kept("other", 0.9, 40)]) == "first"  # hardly better


def test_each_kind_of_shot_has_its_own_model() -> None:
    marks = [
        kept("first", 0.9, 40, "cu_single"),
        kept("first", 0.3, 40, "ws_two_chars"),
        kept("other", 0.5, 40, "cu_single"),
        kept("other", 0.9, 40, "ws_two_chars"),
    ]
    assert chosen(marks, "cu_single") == "first"
    assert chosen(marks, "ws_two_chars") == "other"


def test_a_kind_never_filmed_is_guessed_from_the_others() -> None:
    marks = [kept("first", 0.4, 40), kept("other", 0.95, 40)]
    assert chosen(marks, "ms_single") == "other"


def test_a_dearer_model_is_not_taken_by_itself() -> None:
    marks = [kept("first", 0.3, 40), kept("dear", 1.0, 40), kept("close", 0.8, 40)]
    dear, close = model("dear", 0.1 * CONFIG.max_cost + 0.01), model("close", 0.1 * CONFIG.max_cost)
    assert chosen(marks, "cu_single", dear) == "first"
    assert chosen(marks, "cu_single", dear, close) == "close"


def test_trial_clips_say_less_than_those_of_an_episode() -> None:
    router = Router(CONFIG, [Mark("a", "cu_single", CANARY, 1.0, 10), kept("b", 1.0, 10)])
    assert router.known("a") == pytest.approx(10 * CONFIG.canary_weight)
    router = Router(CONFIG, [Mark("a", "cu_single", CANARY, 1.0, 40), kept("b", 1.0, 40)])
    tried, decided = router.reliability("a", "cu_single"), router.reliability("b", "cu_single")
    assert tried is not None and decided is not None and tried < decided


def test_the_trial_shots_are_of_every_common_kind() -> None:
    canaries = load_canaries(CONFIG_DIR)
    kinds = {canaries.shot_class(name) for name in canaries.set.clips}
    assert len(kinds) == len(canaries.set.clips)  # no two say the same thing
    assert {"cu_single", "ms_two_chars", "ws_location"} <= kinds
    for name in canaries.set.clips:
        found = canaries.case(name, at_most=20)
        assert found.questions and found.shot.duration_s == canaries.set.seconds
        assert all((canaries.pictures / picture).is_file() for _, picture in found.shown)
    # One round is enough for a model to be compared, once its clips are weighed.
    assert len(canaries.set.clips) * CONFIG.rounds * CONFIG.canary_weight >= CONFIG.needed


def test_a_model_films_only_what_it_can() -> None:
    """ST-51: chosen by a person or by the trials, a model never gets a shot longer than its longest
    clip, nor a frame it does not make; a shot shorter than its shortest is cut at the edit."""
    short = model("short").model_copy(update={"duration_s": DurationRange(min=5, max=15)})

    def unit(seconds: float, aspect: str = "9:16") -> GenerationUnitIR:
        only = shot(1, duration_s=seconds)
        return GenerationUnitIR(
            unit_id="ep14.uA", shot_ids=[only.shot_id], duration_s=8, aspect=aspect, shots=[only]
        )

    assert can_film(short, unit(2)) and can_film(short, unit(15))
    assert not can_film(short, unit(16))
    assert not can_film(short.model_copy(update={"ratios": ["16:9"]}), unit(8))
    assert not can_film(short.model_copy(update={"prompt_dialect": None}), unit(8))
