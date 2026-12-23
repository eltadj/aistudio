"""ST-43: the ways of making somebody speak are described, priced and valid for fal before a cent
is spent (config/evals/dialogue.yaml, ADR 0022)."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from studio_core.config import load_voices_config
from studio_core.perception.dialogue_set import SOURCE, DialogueSet, fill, load_dialogue_set, pick
from studio_core.providers.fal_schema import input_problems
from studio_core.providers.pricing import load_prices

CONFIG = Path(__file__).resolve().parents[2] / "config"
PLAN = load_dialogue_set(CONFIG)
SHOTS = pytest.mark.parametrize("shot", list(PLAN.shots))


@SHOTS
def test_every_request_is_one_fal_accepts(shot: str) -> None:
    steps = PLAN.plan(shot, PLAN.shots[shot].ways)
    media = {n: f"https://cdn.test/{n}" for n in [SOURCE, *steps]}
    for name in steps:
        step = PLAN.steps[name]
        if step.endpoint is None:
            continue
        payload = fill(step.input, {**PLAN.words_of(shot), **media})
        assert input_problems(step.endpoint, payload) == [], name
        assert "{" not in str(payload.get("prompt", "")), name


@SHOTS
def test_what_two_ways_share_is_paid_once(shot: str) -> None:
    ways = PLAN.shots[shot].ways
    together = PLAN.total(shot, PLAN.plan(shot, ways))
    assert together <= sum(PLAN.total(shot, PLAN.needed(shot, w)) for w in ways)
    assert together < Decimal(5)  # a trial stays under what a person approves in one go


def test_the_first_trial_costs_what_was_announced() -> None:
    needed = PLAN.needed("close", "convert")
    assert needed.index("drawn") < needed.index("film") < needed.index("played")
    assert PLAN.price("close", "film") == Decimal("0.4800")
    assert PLAN.price("close", "carried_on") == Decimal("0.8000")  # 4 s sent, 6 s made
    assert PLAN.price("close", "lips_drawn") == Decimal("0.8000")
    assert PLAN.price("close", "converted_clip") == 0  # made here
    assert Decimal("4") < PLAN.total("close", PLAN.plan("close", PLAN.shots["close"].ways)) < 5


def test_the_prices_are_those_of_the_studio() -> None:
    book = load_prices(CONFIG)
    muse, seedance = (book.rate(b).usd for b in ("fal.muse-video-2", "fal.seedance-2.5"))
    for endpoint, price in PLAN.prices.items():
        if endpoint.startswith("meta/muse-video-2/"):
            assert price.usd == muse
    assert PLAN.prices["bytedance/seedance-2.5/image-to-video"].usd == seedance


def test_the_voices_are_offered_by_the_studio() -> None:
    known = {v.id for v in load_voices_config(CONFIG).libraries["elevenlabs_presets"].voices}
    for shot in PLAN.shots.values():
        assert {str(v) for k, v in shot.words.items() if k.endswith("voice")} <= known


def test_a_name_takes_the_value_as_it_is() -> None:
    words = {"n": 6, "a": "{b}", "b": "https://cdn.test/b", "gone": None}
    asked = {"duration": "{n}", "image_urls": ["{a}", "{gone}"], "x": "{gone}", "say": "{n} s"}
    assert fill(asked, words) == {
        "duration": 6,
        "image_urls": ["https://cdn.test/b"],
        "say": "6 s",
    }


def test_the_address_of_a_result() -> None:
    stems = [{"type": t, "audio": {"url": t}} for t in ("speaker", "sfx")]
    answer = {"video": {"url": "v"}, "images": [{"url": "i"}], "stems": stems}
    found = {
        "video.url": "v",
        "images[0].url": "i",
        "stems[type=sfx].audio.url": "sfx",
        "stems[type!=speaker].audio.url": "sfx",
        "stems[type=bgm].audio.url": None,
        "images[3].url": None,
        "audio.url": None,
    }
    assert {path: pick(answer, path) for path in found} == found


def described(**changes: Any) -> dict[str, Any]:
    data = PLAN.model_dump(mode="json", by_alias=True)
    return data | changes


def test_a_plan_that_cannot_be_made_is_refused() -> None:
    steps = described()["steps"]
    circle = steps | {"film": steps["film"] | {"input": {"image_url": "{converted_clip}"}}}
    with pytest.raises(ValueError, match="circle"):
        DialogueSet.model_validate(described(steps=circle))
    lost = steps | {"film": steps["film"] | {"input": {"image_url": "{nowhere}"}}}
    with pytest.raises(ValueError, match="nothing is called 'nowhere'"):
        DialogueSet.model_validate(described(steps=lost))
    free = {k: v for k, v in described()["prices"].items() if "sync-lipsync" not in k}
    with pytest.raises(ValueError, match="no price for fal-ai/sync-lipsync/v3"):
        DialogueSet.model_validate(described(prices=free))
