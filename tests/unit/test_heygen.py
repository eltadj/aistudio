"""ST-50: what HeyGen Video 1 does that the other engines do not. What every video engine must do
is in `test_video_contract.py`."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from studio_core.errors import ConfigError, ProviderError
from studio_core.ir.generation import RefRole
from studio_core.lab.generations import billing_units
from studio_core.lab.resolve import as_sent, cut_to
from studio_core.providers.base import ResolvedVideo, input_frame
from studio_core.providers.explain import explain
from studio_core.providers.fal_schema import input_problems
from studio_core.providers.pricing import PriceBook
from studio_core.providers.registry import load_capabilities
from tests.factories import ref_item, resolve, source_video, spec

CAPS = load_capabilities(Path(__file__).resolve().parents[2] / "config")
HEYGEN = "fal.heygen-video-1"
CAP = CAPS.get(HEYGEN)


def build(backend_id: str = HEYGEN, **kwargs: Any) -> tuple[str, dict[str, Any], float]:
    s = spec(backend_id=backend_id, **kwargs)
    adapter: Any = CAPS.build(backend_id, api_key="test-key-not-a-secret")
    request = adapter.build(s, resolve(s))
    endpoint = str(request.body["endpoint"])
    assert input_problems(endpoint, request.body["input"]) == []  # the published contract
    return endpoint.rsplit("/", 1)[-1], dict(request.body["input"]), request.estimated_cost_usd


def frame(i: int) -> Any:
    return ref_item("image", i).model_copy(update={"role": RefRole.KEYFRAME})


def test_words_alone_go_to_text_to_video() -> None:
    endpoint, payload, usd = build(prompt="A red apple rolls across a table.", images=0)
    assert endpoint == "text-to-video" and payload["aspect_ratio"] == "9:16"
    assert payload["resolution"] == "768p" and usd == pytest.approx(6 * 0.035)


def test_a_clip_opens_on_its_image_and_takes_its_frame() -> None:
    endpoint, payload, usd = build(prompt="From @Image1, the door opens.", references=[frame(0)])
    assert endpoint == "image-to-video" and "aspect_ratio" not in payload
    assert payload["image_url"].endswith(str(frame(0).asset_id))
    assert payload["prompt"] == "From the image, the door opens."
    assert usd == pytest.approx(6 * 0.035)  # the image it opens on is not billed


def test_an_image_with_a_voice_is_a_reference() -> None:
    """Somebody speaks: the first image goes with the voice, and the prompt names both."""
    endpoint, payload, _ = build(
        prompt="From @Image1, she says, voice @Audio1: « Bonjour. »",
        references=[frame(0), ref_item("audio", 0)],
    )
    assert endpoint == "reference-to-video"
    assert payload["prompt"] == "From Image 1, she says, voice Audio 1: « Bonjour. »"
    assert len(payload["reference_image_urls"]) == len(payload["reference_audio_urls"]) == 1


def test_the_words_go_as_they_are_unless_a_person_says_otherwise() -> None:
    """HeyGen rewrites a prompt by default: the studio's own words are what was checked."""
    params = {"duration": 6, "ratio": "9:16"}
    assert build(prompt="An apple.", images=0)[1]["prompt_enhancement"] == "disabled"
    _, payload, usd = build(
        prompt="An apple.",
        images=0,
        params={**params, "resolution": "1080p", "enhancement": "quality"},
    )
    assert payload["prompt_enhancement"] == "quality" and payload["resolution"] == "1080p"
    assert usd == pytest.approx(6 * 0.075)
    for wrong in ({"resolution": "720p"}, {"enhancement": "wild"}):
        with pytest.raises(ProviderError):
            build(prompt="An apple.", images=0, params={**params, **wrong})


def test_its_price_is_the_one_fal_works_out() -> None:
    """fal's own example: 10 s made from 8 s of video at 1080p cost 1.44 $."""
    quote = CAPS.prices.quote_video(HEYGEN, 18, resolution="1080p", referenced=True, images=1)
    assert quote.usd == Decimal("1.44")
    more = CAPS.prices.quote_video(HEYGEN, 18, resolution="1080p", referenced=True, images=4)
    assert more.usd == Decimal("1.48")  # two images are included, 0.02 $ each beyond
    s = spec(backend_id=HEYGEN, prompt="Like @Video1.", images=0, videos=1)
    assert billing_units(CAP, s, resolve(s)) == (10, "video_seconds")


def test_a_price_by_resolution_is_whole() -> None:
    video = {
        "alone": {"480p": 1, "1080p": 2},
        "with_references": {"480p": 2, "1080p": 3},
    }
    rate = {"kind": "list", "usd": 1, "video": video, "source": "https://fal.ai/x"}

    def book(unit: str = "second", **changes: Any) -> PriceBook:
        entry = {"unit": unit, "rates": [{**rate, **changes}]}
        return PriceBook.from_mapping({"models": {"m": entry}})

    assert book().quote_video("m", 2, resolution="1080p", referenced=True).usd == 6
    with pytest.raises(ConfigError):
        book().quote_video("m", 2, resolution="4k", referenced=False)
    for wrong in (
        {"unit": "image"},
        {"usd": 5},  # the price shown must be one of its prices
        {"video": {**video, "with_references": {"480p": 2}}},
    ):
        with pytest.raises(ConfigError):
            book(**wrong)


def test_a_reference_video_has_a_length() -> None:
    s = spec(backend_id=HEYGEN, prompt="Like @Video1.", images=0, videos=1)
    refs = resolve(s)
    long = refs.items[0].model_copy(update={"duration_s": 16.0})
    adapter: Any = CAPS.build(HEYGEN, api_key="k")
    with pytest.raises(ProviderError, match="16s of reference video, 15s at most") as refused:
        adapter.build(s, refs.model_copy(update={"items": [long]}))
    assert (said := explain(str(refused.value))) is not None and "trop longs" in said.title


def test_it_says_that_it_does_not_change_a_clip() -> None:
    with pytest.raises(ProviderError) as refused:
        build(operator="edit", source=True, prompt="", instruction="Red scarf.")
    assert (said := explain(str(refused.value))) is not None
    assert said.title.startswith("Ce modèle fait de nouvelles vidéos")


# ------------------------------------------------------- its clips, in the hands of another model
MUSE = CAPS.get("fal.muse-video-2")


@pytest.mark.parametrize(
    ("size", "sent"),
    [
        ((768, 1344), (720, 1280)),
        ((1344, 768), (1280, 720)),
        ((1080, 1890), (720, 1280)),
        ((768, 768), (720, 720)),
        ((720, 1280), (720, 1280)),
        ((1000, 1280), None),  # another shape: nothing is cut that much
    ],
)
def test_the_frame_another_model_receives(
    size: tuple[int, int], sent: tuple[int, int] | None
) -> None:
    assert input_frame(MUSE, *size) == sent


@pytest.mark.parametrize("backend_id", ["fal.muse-video-2", "fal.seedance-2.5"])
def test_a_clip_of_heygen_can_be_changed_by_another_model(backend_id: str) -> None:
    caps = CAPS.get(backend_id)
    s = spec(
        backend_id=backend_id, operator="edit", source=True, prompt="", instruction="Red scarf."
    )
    refs = resolve(s, source=source_video(width=768, height=1344))
    adapter: Any = CAPS.build(backend_id, api_key="k")
    with pytest.raises(ProviderError, match="not an output size"):
        adapter.build(s, refs)
    cut = as_sent(caps, refs, "https://cdn.test/cut.mp4")
    assert isinstance(cut.source, ResolvedVideo)
    assert (cut.source.width, cut.source.height) == (720, 1280)
    assert "https://cdn.test/cut.mp4" in adapter.build(s, cut).body["input"]["video_urls"]
    # Priced before the launch, when nothing is cut yet: the same amount.
    priced = adapter.build(s, as_sent(caps, refs)).estimated_cost_usd
    assert priced == adapter.build(s, cut).estimated_cost_usd


def test_a_clip_that_fits_goes_as_it_is() -> None:
    fits = source_video()
    assert cut_to(MUSE, fits) is None
    assert cut_to(MUSE, fits.model_copy(update={"fps": 30.0})) == (720, 1280)  # its pace
    s = spec(backend_id=MUSE.backend_id, operator="edit", source=True, prompt="", instruction="x")
    assert as_sent(MUSE, refs := resolve(s)) is refs
