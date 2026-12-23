"""ST-34: GPT Image 2.6 (OpenAI) on fal, and the quality its creator picks.

Requests are checked against the schemas fal publishes (`schemas/fal/openai_gpt-image-2.6*.json`),
the price rule against what fal publishes by size and quality. Calls are answered by
an httpx MockTransport: nothing reaches the network."""

from __future__ import annotations

import hashlib
import tempfile
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest

from studio_core.errors import ProviderError
from studio_core.ir.lab import Region
from studio_core.providers.base import ProviderRequest, ResolvedImage
from studio_core.providers.fal_gpt_image import (
    MAX_PIXELS,
    MAX_SIDE,
    MIN_PIXELS,
    STEP,
    FalGptImageBackend,
    frame,
    keep_size,
)
from studio_core.providers.fal_schema import input_problems
from studio_core.providers.registry import load_capabilities
from tests.factories import asset_uuid, resolve, spec
from tests.snapshots import assert_snapshot
from tests.unit.test_pricing import tiny_png

CONFIG = Path(__file__).resolve().parents[2] / "config"
REGISTRY = load_capabilities(CONFIG)
BACKEND_ID = "fal.gpt-image-2.6-flare"
SUNBURST = "fal.gpt-image-2.6-sunburst"
FLARE = "openai/gpt-image-2.6/flare"
PARAMS = {"ratio": "3:4", "resolution": "1K", "quality": "high", "thinking": "medium"}
# high, xhigh, max: https://fal.ai/learn/devs/gpt-image-2-5-vs-gpt-image-2 on 2026-12-23, for
# GPT Image 2.5, whose rates and sizes 2.6 keeps. https://fal.ai/gpt-image-2.6 gives the high of
# the square, of 1536 x 1024 and of 1920 x 1088: 0.053, 0.041 and 0.040.
TABLE = {
    (1024, 768): ("0.03612", "0.06420", "0.14445"),
    (1024, 1024): ("0.05268", "0.09366", "0.21072"),
    (1024, 1536): ("0.04116", "0.07377", "0.16464"),
    (1920, 1080): ("0.03960", "0.07041", "0.15840"),
    (2560, 1440): ("0.05529", "0.09828", "0.22110"),
    (3840, 2160): ("0.10008", "0.17790", "0.40026"),
}
# The lower qualities, which 2.6 draws with more tokens than 2.5: measured by people, in tokens.
MEASURED = {
    ("low", (1024, 1024)): 823,
    ("medium", (1024, 1024)): 1449,
    ("low", (1024, 1536)): 664,
    ("medium", (1024, 1536)): 1132,
}


def backend(handler: Any = None, backend_id: str = BACKEND_ID) -> FalGptImageBackend:
    transport = httpx.MockTransport(handler or (lambda r: httpx.Response(500)))
    return FalGptImageBackend(
        REGISTRY.get(backend_id),
        api_key="k",
        client=httpx.AsyncClient(transport=transport),
        prices=REGISTRY.prices,
    )


def gpt_spec(**kwargs: Any) -> Any:
    kwargs.setdefault("params", dict(PARAMS))
    return spec(media="image", backend_id=BACKEND_ID, **kwargs)


def payload(request: ProviderRequest) -> dict[str, Any]:
    return dict(request.body["input"])


def test_they_are_models_to_pick_with_their_quality_and_the_default_does_not_change() -> None:
    images = [m.backend_id for m in REGISTRY.of_kind("image") if not m.is_fake]
    assert images[:3] == ["fal.nano-banana-3", BACKEND_ID, SUNBURST]
    flare, sunburst = REGISTRY.get(BACKEND_ID), REGISTRY.get(SUNBURST)
    assert flare.label == "ChatGPT Image 2.6 Flare (fal)" and flare.secret == "FAL_KEY"
    assert sunburst.label == "ChatGPT Image 2.6 Sunburst (fal)"
    assert flare.about and sunburst.about and flare.about != sunburst.about
    for caps in (flare, sunburst):
        assert caps.operators == ["generate", "edit", "variation"]
        quality = caps.params["quality"]
        assert quality.operators is None and quality.default == "high"
        assert quality.value_labels == {
            "low": "Basse",
            "medium": "Moyenne",
            "high": "Haute",
            "xhigh": "Très haute",
            "max": "Maximale",
        }
    assert REGISTRY.prices.per_unit_usd(BACKEND_ID) == REGISTRY.prices.per_unit_usd(SUNBURST)


def test_sunburst_asks_the_same_of_its_own_endpoints() -> None:
    s = gpt_spec(n_outputs=1)
    one = backend().build(s, resolve(s))
    s = s.model_copy(update={"backend_id": SUNBURST})
    other = backend(backend_id=SUNBURST).build(s, resolve(s))
    assert other.body["endpoint"] == "openai/gpt-image-2.6/sunburst/edit"
    assert payload(one) == payload(other)
    assert input_problems(other.body["endpoint"], payload(other)) == []


def test_text_only_goes_to_the_generation_endpoint_in_exact_pixels() -> None:
    s = gpt_spec(prompt="A laundromat on the moon, night.", images=0, n_outputs=2)
    request = backend().build(s, resolve(s))
    assert request.body["endpoint"] == f"{FLARE}/text-to-image"
    assert payload(request) == {
        "prompt": "A laundromat on the moon, night.",
        "image_size": {"width": 864, "height": 1152},
        "quality": "high",
        "reasoning_effort": "medium",
        "num_images": 2,
        "output_format": "png",
    }
    assert input_problems(f"{FLARE}/text-to-image", payload(request)) == []
    assert_snapshot("fal_gpt_image/generate", request.body)


def test_references_are_sent_in_order_and_named_in_words() -> None:
    s = gpt_spec(n_outputs=1)  # "Mira @Image1 raises the red scarf; Gus @Image2 watches."
    refs = resolve(s)
    request = backend().build(s, refs)
    assert request.body["endpoint"] == f"{FLARE}/edit"
    body = payload(request)
    assert body["image_urls"] == [r.url for r in refs.items]
    assert body["prompt"] == "Mira [image 1] raises the red scarf; Gus [image 2] watches."
    assert body["image_size"] == {"width": 864, "height": 1152}
    assert input_problems(f"{FLARE}/edit", body) == []
    assert_snapshot("fal_gpt_image/generate_references", request.body)


@pytest.mark.parametrize("operator", ["edit", "variation"])
def test_an_edit_and_a_variation_keep_the_size_of_their_source(operator: str) -> None:
    s = gpt_spec(
        operator=operator,
        source=True,
        prompt="",
        instruction="Make the scarf red, @Image1 is the scarf.",
        images=1,
        params={"quality": "max", "thinking": "low"},
    )
    refs = resolve(s)
    source = refs.source
    assert isinstance(source, ResolvedImage)
    body = payload(backend().build(s, refs))
    assert body["image_urls"] == ["https://cdn.test/source.png", refs.items[0].url]
    assert body["image_size"] == {"width": source.width, "height": source.height}
    assert (body["quality"], body["reasoning_effort"]) == ("max", "low")
    assert "[image 2] is the scarf" in body["prompt"]
    assert input_problems(f"{FLARE}/edit", body) == []


def test_a_mask_goes_as_mask_url_at_the_size_of_its_image() -> None:
    mask = ResolvedImage(
        asset_id=asset_uuid("mask", 0),
        sha256=hashlib.sha256(b"mask").hexdigest(),
        url="https://cdn.test/mask.png",
        width=720,
        height=1280,
    )
    s = gpt_spec(
        operator="edit",
        source=True,
        prompt="",
        instruction="Make the scarf red.",
        images=0,
        params={},
        region=Region(mask_asset_id=asset_uuid("mask", 0)),
    )
    body = payload(backend().build(s, resolve(s, mask=mask)))
    assert body["mask_url"] == "https://cdn.test/mask.png"
    assert body["image_size"] == {"width": 720, "height": 1280}
    # Nothing asked: what fal does by itself, said aloud.
    assert (body["quality"], body["reasoning_effort"]) == ("high", "high")
    assert input_problems(f"{FLARE}/edit", body) == []


@pytest.mark.parametrize("ratio", ["3:4", "9:16", "1:1", "4:3", "16:9", "21:9"])
@pytest.mark.parametrize("resolution", ["1K", "2K", "4K"])
def test_every_format_is_drawn_exactly_and_within_what_fal_accepts(
    ratio: str, resolution: str
) -> None:
    width, height = frame(ratio, resolution)
    w, h = (int(side) for side in ratio.split(":"))
    assert width * h == height * w
    assert width % STEP == 0 and height % STEP == 0 and max(width, height) <= MAX_SIDE
    assert MIN_PIXELS <= width * height <= MAX_PIXELS


@pytest.mark.parametrize(
    ("source", "drawn"),
    [
        ((832, 1216), (832, 1216)),
        ((720, 1280), (720, 1280)),
        ((300, 400), (704, 944)),  # too small: drawn larger
        ((4096, 4096), (2880, 2880)),  # too large: drawn smaller
        ((809, 811), (816, 816)),  # sides that are not multiples of 16
        ((1200, 400), (1408, 480)),
    ],
)
def test_a_source_the_model_cannot_draw_gets_the_closest_size(
    source: tuple[int, int], drawn: tuple[int, int]
) -> None:
    assert keep_size(*source) == drawn


def test_a_strip_is_refused_in_words() -> None:
    with pytest.raises(ProviderError, match="3:1 at most"):
        keep_size(4000, 400)


@pytest.mark.parametrize("size", list(TABLE))
def test_the_price_rule_gives_what_fal_publishes(size: tuple[int, int]) -> None:
    for quality, published in zip(("high", "xhigh", "max"), TABLE[size], strict=True):
        use = REGISTRY.prices.expected_tokens(
            BACKEND_ID, images_out=1, size=size, quality=quality, prompt_chars=0, images_in=0
        )
        quoted = REGISTRY.prices.quote_tokens(BACKEND_ID, use, with_margin=False).usd
        assert abs(quoted - Decimal(published)) <= Decimal("0.0006"), (size, quality, quoted)


@pytest.mark.parametrize(("asked", "measured"), list(MEASURED.items()))
def test_the_lower_qualities_are_close_to_what_people_measured(
    asked: tuple[str, tuple[int, int]], measured: int
) -> None:
    quality, size = asked
    use = REGISTRY.prices.expected_tokens(
        BACKEND_ID, images_out=1, size=size, quality=quality, prompt_chars=0, images_in=0
    )
    assert use.output_image_tokens == pytest.approx(measured, rel=0.03)


def test_the_estimate_follows_the_quality_the_images_made_and_the_images_sent() -> None:
    def usd(images: int = 0, n: int = 1, **params: Any) -> float:
        s = gpt_spec(
            prompt="A laundromat on the moon.",
            images=images,
            n_outputs=n,
            params={**PARAMS, **params},
        )
        return backend().build(s, resolve(s)).estimated_cost_usd

    prices = [usd(quality=q) for q in ("low", "medium", "high", "xhigh", "max")]
    assert prices == sorted(prices) and prices[0] < 0.035 and prices[4] < 0.25
    high = prices[2]
    assert usd(thinking="low") < high < usd(thinking="high")
    assert usd(n=4) == pytest.approx(4 * high, rel=0.12)
    assert usd(images=2) == pytest.approx(high + 2 * 1536 * 8e-6 * 1.05, abs=0.0002)
    assert usd(resolution="4K") > 1.5 * high


async def test_a_call_keeps_the_images_and_settles_the_estimate() -> None:
    image_bytes = tiny_png()
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.host == "fal.run":
            return httpx.Response(
                200,
                headers={"x-fal-request-id": "req-gpt"},
                json={"images": [{"url": "https://cdn.fal.test/a.png"}]},
            )
        return httpx.Response(200, content=image_bytes, headers={"content-type": "image/png"})

    gpt = backend(handler)
    s = gpt_spec(images=1, prompt="Mira @Image1 on the roof.", n_outputs=1)
    request = gpt.build(s, resolve(s))
    with tempfile.TemporaryDirectory() as tmp:
        [path] = await gpt.run(request, Path(tmp))
        assert path.read_bytes() == image_bytes
    assert str(seen[0].url) == f"https://fal.run/{FLARE}/edit"
    billing = gpt.pop_billing(request.request_hash)
    # fal says who it was, not what it cost: the ledger keeps the estimate, then fal's bill.
    assert billing is not None and billing.usd is None and billing.request_id == "req-gpt"
