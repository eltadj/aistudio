"""M6-08: what Seedance 2.5 does that Muse Video 2 does not. What every video engine must do is
in `test_video_contract.py`."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from studio_core.compiler.dialects import render_prompt
from studio_core.errors import ConfigError, ProviderError
from studio_core.ir.generation import RefRole
from studio_core.lab.generations import billing_units
from studio_core.providers.base import billed_seconds
from studio_core.providers.explain import explain
from studio_core.providers.fal_schema import input_problems
from studio_core.providers.pricing import PriceBook
from studio_core.providers.registry import load_capabilities
from tests.factories import generation_unit, ref_item, resolve, resolved_refs, source_video, spec
from tests.snapshots import assert_snapshot

CAPS = load_capabilities(Path(__file__).resolve().parents[2] / "config")
SEEDANCE = "fal.seedance-2.5"
CAP = CAPS.get(SEEDANCE)


def build(**kwargs: Any) -> tuple[str, dict[str, Any], float]:
    source = kwargs.pop("resolved_source", None)
    s = spec(backend_id=SEEDANCE, **kwargs)
    adapter: Any = CAPS.build(SEEDANCE, api_key="test-key-not-a-secret")
    request = adapter.build(s, resolve(s, source=source))
    endpoint = str(request.body["endpoint"])
    assert input_problems(endpoint, request.body["input"]) == []  # the published contract
    return endpoint.rsplit("/", 1)[-1], dict(request.body["input"]), request.estimated_cost_usd


def frame(i: int) -> Any:
    return ref_item("image", i).model_copy(update={"role": RefRole.KEYFRAME})


def test_words_alone_go_to_text_to_video() -> None:
    endpoint, payload, _ = build(prompt="Shot 1: a red apple rolls across a table.", images=0)
    assert endpoint == "text-to-video" and "task" not in payload


def test_a_clip_starts_and_ends_on_the_images_given() -> None:
    endpoint, payload, _ = build(prompt="From @Image1, the door opens.", references=[frame(0)])
    assert endpoint == "image-to-video" and "end_image_url" not in payload
    assert payload["image_url"].endswith(str(frame(0).asset_id))
    assert payload["prompt"] == "From the first image, the door opens."

    endpoint, payload, _ = build(prompt="From @Image1 to @Image2.", references=[frame(0), frame(1)])
    assert endpoint == "image-to-video"
    assert payload["end_image_url"].endswith(str(frame(1).asset_id))
    assert payload["prompt"] == "From the first image to the last image."


def test_a_new_video_follows_a_movement_and_the_video_sent_is_billed() -> None:
    """What `fal.muse-video-2` refuses (ADR 0011): 6 s made and 4 s sent, at the lower rate."""
    endpoint, payload, usd = build(prompt="Gus @Image1 walks as in @Video1.", images=1, videos=1)
    assert endpoint == "reference-to-video" and payload["task"] == "reference"
    assert len(payload["video_urls"]) == 1 and payload["duration"] == "6"
    assert usd == pytest.approx(10 * 0.283)


def test_what_is_reserved_says_how_it_is_billed() -> None:
    alone = spec(backend_id=SEEDANCE, prompt="A red apple.", images=0)
    assert billing_units(CAP, alone, resolve(alone)) == (6, "seconds")
    edit = spec(
        backend_id=SEEDANCE, operator="edit", source=True, prompt="", instruction="Red scarf."
    )
    assert billing_units(CAP, edit, resolve(edit)) == (12, "video_seconds")
    # Muse Video 2 on fal too: 0.08 $ for a second received as for a second made (ST-42).
    muse = CAPS.get("fal.muse-video-2")
    same = edit.model_copy(update={"backend_id": muse.backend_id})
    assert billing_units(muse, same, resolve(same)) == (12, "video_seconds")


def test_a_reference_video_of_unknown_length_has_no_price() -> None:
    s = spec(backend_id=SEEDANCE, prompt="Like @Video1.", images=0, videos=1)
    refs = resolve(s)
    unknown = refs.items[0].model_copy(update={"duration_s": None})
    with pytest.raises(ProviderError, match="length of a reference video is unknown"):
        billed_seconds(CAP, s, refs.model_copy(update={"items": [unknown]}))


def test_too_long_videos_are_refused_before_sending() -> None:
    with pytest.raises(ProviderError, match=r"32s of reference video, 30\.2s at most") as refused:
        build(
            operator="edit",
            source=True,
            prompt="",
            instruction="Red scarf, moving as in @Video1.",
            videos=1,
            resolved_source=source_video(duration_s=28),
        )
    assert (said := explain(str(refused.value))) is not None
    assert said.title == "Les vidéos ou les sons de référence sont trop longs pour ce modèle."


def test_the_dialect_writes_the_script_this_model_cuts_on() -> None:
    text = render_prompt("seedance", generation_unit(), resolved_refs())
    lines = text.splitlines()
    assert lines[0].startswith("Shot 1: 2 seconds, medium close-up")
    assert any(line.startswith("Shot 2: 4 seconds, ") for line in lines)
    muse = render_prompt("muse_video", generation_unit(), resolved_refs()).splitlines()
    assert len(muse) == len(lines)
    differ = [n for n, pair in enumerate(zip(lines, muse, strict=True)) if pair[0] != pair[1]]
    assert all(lines[n].startswith("Shot ") for n in differ) and len(differ) == 2
    assert_snapshot("dialects/seedance", {"prompt": lines})


def test_a_rate_with_a_video_is_for_a_price_per_second() -> None:
    rate = {"kind": "list", "usd": 1, "with_video_usd": 0.5, "source": "https://fal.ai/x"}
    book = PriceBook.from_mapping({"models": {"m": {"unit": "second", "rates": [rate]}}})
    assert float(book.quote_units("m", 10, with_video=True).usd) == 5
    with pytest.raises(ConfigError, match="priced per second"):
        PriceBook.from_mapping({"models": {"m": {"unit": "image", "rates": [rate]}}})
    del rate["with_video_usd"]
    book = PriceBook.from_mapping({"models": {"m": {"unit": "second", "rates": [rate]}}})
    with pytest.raises(ConfigError, match="no rate for a video sent"):
        book.quote_units("m", 10, with_video=True)
