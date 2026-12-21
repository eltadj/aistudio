"""ST-13: Nano Banana 3 on fal, the default image model.

Requests are built from a GenerationSpec and checked against the schemas fal publishes
(`schemas/fal/google_nano-banana-3*.json`); the estimate is a token quote from
config/pricing.yaml; the settlement is the `usage.cost` fal returns. Calls are answered by an
httpx MockTransport: nothing reaches the network."""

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
from studio_core.providers.fal_nano_banana import FalNanoBananaImageBackend, model_prompt
from studio_core.providers.fal_schema import input_problems
from studio_core.providers.registry import load_capabilities
from tests.factories import asset_uuid, resolve, spec
from tests.snapshots import assert_snapshot
from tests.unit.test_pricing import tiny_png

CONFIG = Path(__file__).resolve().parents[2] / "config"
REGISTRY = load_capabilities(CONFIG)
BACKEND_ID = "fal.nano-banana-3"
PARAMS = {"ratio": "3:4", "resolution": "1K", "thinking": "medium"}


def backend(handler: Any = None) -> FalNanoBananaImageBackend:
    transport = httpx.MockTransport(handler or (lambda r: httpx.Response(500)))
    return FalNanoBananaImageBackend(
        REGISTRY.get(BACKEND_ID),
        api_key="k",
        client=httpx.AsyncClient(transport=transport),
        prices=REGISTRY.prices,
    )


def nb_spec(**kwargs: Any) -> Any:
    kwargs.setdefault("params", dict(PARAMS))
    return spec(media="image", backend_id=BACKEND_ID, **kwargs)


def payload(request: ProviderRequest) -> dict[str, Any]:
    return dict(request.body["input"])


def test_it_is_the_default_image_model_and_muse_image_2_stays() -> None:
    images = [m.backend_id for m in REGISTRY.of_kind("image") if not m.is_fake]
    assert images[0] == BACKEND_ID
    assert "fal.muse-image-2" in images
    caps = REGISTRY.get(BACKEND_ID)
    assert caps.label == "Nano Banana 3 (fal)" and caps.secret == "FAL_KEY"
    assert caps.operators == ["generate", "edit", "variation"]
    assert set(caps.params) == {"ratio", "resolution", "thinking", "n_outputs"}


def test_text_only_goes_to_the_generation_endpoint_framed_by_ratio() -> None:
    s = nb_spec(prompt="A laundromat on the moon, night.", images=0, n_outputs=2)
    request = backend().build(s, resolve(s))
    assert request.body["endpoint"] == "google/nano-banana-3"
    body = payload(request)
    assert body == {
        "prompt": "A laundromat on the moon, night.",
        "num_images": 2,
        "aspect_ratio": "3:4",
        "resolution": "1K",
        "thinking_level": "medium",
        "output_format": "png",
    }
    assert input_problems("google/nano-banana-3", body) == []
    assert_snapshot("fal_nano_banana/generate", request.body)


def test_references_are_sent_in_order_and_named_in_words() -> None:
    s = nb_spec(n_outputs=1)  # "Mira @Image1 raises the red scarf; Gus @Image2 watches."
    refs = resolve(s)
    request = backend().build(s, refs)
    assert request.body["endpoint"] == "google/nano-banana-3/edit"
    body = payload(request)
    assert body["image_urls"] == [r.url for r in refs.items]
    assert body["prompt"] == "Mira [image 1] raises the red scarf; Gus [image 2] watches."
    assert body["aspect_ratio"] == "3:4"  # a new image with references keeps the picker's frame
    assert input_problems("google/nano-banana-3/edit", body) == []
    assert_snapshot("fal_nano_banana/generate_references", request.body)


def test_an_edit_keeps_the_source_frame_and_puts_it_first() -> None:
    s = nb_spec(
        operator="edit",
        source=True,
        prompt="",
        instruction="Make the scarf red, @Image1 is the scarf.",
        images=1,
    )
    refs = resolve(s)
    body = payload(backend().build(s, refs))
    assert body["image_urls"] == ["https://cdn.test/source.png", refs.items[0].url]
    assert body["aspect_ratio"] == "auto"
    assert body["prompt"] == "Edit [image 1]. Make the scarf red, [image 2] is the scarf."


def test_a_variation_names_its_source() -> None:
    s = nb_spec(operator="variation", source=True, prompt="", images=0)
    body = payload(backend().build(s, resolve(s)))
    assert body["image_urls"] == ["https://cdn.test/source.png"]
    assert body["prompt"].startswith("Make a variation of [image 1]")


def test_a_mask_goes_as_mask_url() -> None:
    mask = ResolvedImage(
        asset_id=asset_uuid("mask", 0),
        sha256=hashlib.sha256(b"mask").hexdigest(),
        url="https://cdn.test/mask.png",
        width=720,
        height=1280,
    )
    s = nb_spec(
        operator="edit",
        source=True,
        prompt="",
        instruction="Make the scarf red.",
        images=0,
        region=Region(mask_asset_id=asset_uuid("mask", 0)),
    )
    body = payload(backend().build(s, resolve(s, mask=mask)))
    assert body["mask_url"] == "https://cdn.test/mask.png"
    assert body["image_urls"][0] == "https://cdn.test/source.png"
    assert input_problems("google/nano-banana-3/edit", body) == []


def test_the_estimate_is_a_token_quote_that_grows_with_resolution_and_images() -> None:
    def usd(**kw: Any) -> float:
        params = {**PARAMS, **kw.pop("params", {})}
        s = nb_spec(prompt="A laundromat on the moon.", images=0, params=params, **kw)
        return backend().build(s, resolve(s)).estimated_cost_usd

    one = usd(n_outputs=1)
    use = REGISTRY.prices.expected_tokens(
        BACKEND_ID,
        images_out=1,
        resolution="1K",
        prompt_chars=len("A laundromat on the moon."),
        images_in=0,
        thinking="medium",
    )
    assert Decimal(str(one)) == REGISTRY.prices.quote_tokens(BACKEND_ID, use).usd
    assert 0.03 < one < 0.08  # about 0.04 $ an image at 1K, with the reservation margin
    assert usd(n_outputs=4) > 3.5 * one
    assert usd(n_outputs=1, params={"resolution": "4K"}) > 1.5 * one
    assert usd(n_outputs=1, params={"thinking": "minimal"}) < one


@pytest.mark.parametrize(
    ("change", "match"),
    [
        ({"n_outputs": 5}, "5 outputs, allowed 1-4"),
        ({"prompt": "Mira @Image3 waves."}, "@Image3 has no media"),
        ({"params": {**PARAMS, "resolution": "16K"}}, "resolution"),
    ],
)
def test_refusals_before_anything_is_sent(change: dict[str, Any], match: str) -> None:
    s = nb_spec(**change)
    with pytest.raises(ProviderError, match=match):
        backend().build(s, resolve(s))


def test_model_prompt_rewrites_only_image_tags() -> None:
    assert model_prompt("@Image1 and @Image12, not @Video1") == (
        "[image 1] and [image 12], not @Video1"
    )


async def test_a_call_keeps_the_images_and_the_cost_fal_reports() -> None:
    image_bytes = tiny_png()
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.host == "fal.run":
            return httpx.Response(
                200,
                headers={"x-fal-request-id": "req-nb3"},
                json={
                    "images": [
                        {"url": "https://cdn.fal.test/a.png"},
                        {"url": "https://cdn.fal.test/b.png"},
                    ],
                    "description": "",
                    "usage": {"cost": 0.0791, "output_image_tokens": 2240},
                },
            )
        return httpx.Response(200, content=image_bytes, headers={"content-type": "image/png"})

    nb = backend(handler)
    s = nb_spec(images=1, prompt="Mira @Image1 on the roof.", n_outputs=2)
    request = nb.build(s, resolve(s))
    with tempfile.TemporaryDirectory() as tmp:
        paths = await nb.run(request, Path(tmp))
        assert [p.read_bytes() for p in paths] == [image_bytes, image_bytes]
    assert str(seen[0].url) == "https://fal.run/google/nano-banana-3/edit"
    assert seen[0].headers["authorization"] == "Key k"
    billing = nb.pop_billing(request.request_hash)
    assert billing is not None
    assert billing.usd == pytest.approx(0.0791) and billing.request_id == "req-nb3"
