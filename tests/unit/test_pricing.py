"""ST-12: prices per back end, dated rates and promotions, token quotes (config/pricing.yaml)."""

from __future__ import annotations

import struct
import tempfile
import zlib
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest

from studio_core.errors import ConfigError
from studio_core.providers.fal_muse import FalMuseImageBackend
from studio_core.providers.pricing import PriceBook, TokenUse, load_prices
from studio_core.providers.registry import CapabilityRegistry, load_capabilities
from tests.factories import resolve, spec

CONFIG = Path(__file__).resolve().parents[2] / "config"


def tiny_png() -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        )

    header = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    pixels = zlib.compress(b"\x00\xff\x00\x00")
    return (
        b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", pixels) + chunk(b"IEND", b"")
    )


def book(**models: Any) -> PriceBook:
    return PriceBook.from_mapping({"models": models})


def per_second(*rates: dict[str, Any]) -> dict[str, Any]:
    return {"unit": "second", "rates": list(rates)}


def test_committed_prices_are_fal_published_ones() -> None:
    prices = load_prices(CONFIG)
    video = prices.quote_units("fal.muse-video-2", 6)
    assert video.usd == Decimal("0.48") and video.confirmed  # 6 s x 0.08
    assert video.rate.source.startswith("https://fal.ai/models/meta/muse-video-2")
    assert prices.quote_units("fal.muse-image-2", 4).usd == Decimal("0.04")  # 4 x 0.01
    # Meta has published nothing: the amount is kept, marked as such.
    assert not prices.quote_units("meta.muse-video-2", 6).confirmed


def test_every_real_back_end_has_a_price_and_the_catalogue_shows_it() -> None:
    registry = load_capabilities(CONFIG)
    for caps in registry:
        if not caps.is_fake:
            assert caps.backend_id in registry.prices
            assert caps.cost.usd_per_unit == registry.prices.per_unit_usd(caps.backend_id)
    assert registry.get("fal.muse-video-2").cost.usd_per_unit == 0.08


def test_a_promotion_wins_while_it_lasts_then_the_list_price_applies() -> None:
    prices = book(
        **{
            "acme.video": per_second(
                {"kind": "list", "usd": 0.16, "source": "acme"},
                {"kind": "promotion", "usd": 0.08, "until": "2026-12-31", "source": "acme"},
            )
        }
    )
    assert prices.quote_units("acme.video", 10, date(2026, 12, 31)).usd == Decimal("0.80")
    after = prices.quote_units("acme.video", 10, date(2027, 1, 1))
    assert after.usd == Decimal("1.60") and after.rate.kind == "list"


def test_a_rate_change_on_a_date_reprices_from_that_day() -> None:
    prices = book(
        **{
            "acme.video": per_second(
                {"kind": "list", "usd": 0.10, "until": "2026-06-30", "source": "acme"},
                {"kind": "list", "usd": 0.12, "from": "2026-07-01", "source": "acme"},
            )
        }
    )
    assert prices.rate("acme.video", date(2026, 6, 30)).usd == Decimal("0.10")
    assert prices.rate("acme.video", date(2026, 7, 1)).usd == Decimal("0.12")


def test_a_day_without_a_rate_is_a_config_error() -> None:
    prices = book(
        **{
            "acme.video": per_second(
                {"kind": "list", "usd": 0.1, "from": "2027-01-01", "source": "a"}
            )
        }
    )
    with pytest.raises(ConfigError, match="no rate"):
        prices.rate("acme.video", date(2026, 12, 21))


def test_token_quote_matches_fal_worked_example() -> None:
    """fal's example: 1,120 output image tokens, 30 input, 200 text ≈ 0.0413 $."""
    prices = load_prices(CONFIG)
    use = TokenUse(input_tokens=30, output_text_tokens=200, output_image_tokens=1120)
    quote = prices.quote_tokens("fal.nano-banana-3", use, with_margin=False)
    assert quote.usd == Decimal("0.0413")
    assert [line.unit for line in quote.lines] == ["token"] * 3
    # The reservation keeps a margin over the expected use (the settlement is fal's cost).
    assert prices.quote_tokens("fal.nano-banana-3", use).usd == Decimal("0.0517")


def test_expected_tokens_grow_with_resolution_images_and_references() -> None:
    prices = load_prices(CONFIG)
    small = prices.expected_tokens(
        "fal.nano-banana-3", images_out=1, resolution="1K", prompt_chars=400, images_in=0
    )
    big = prices.expected_tokens(
        "fal.nano-banana-3", images_out=2, resolution="4K", prompt_chars=400, images_in=3
    )
    assert big.output_image_tokens == 2 * 2000 and small.output_image_tokens == 1120
    assert big.input_tokens == small.input_tokens + 3 * 560
    with pytest.raises(ConfigError, match="no token count"):
        prices.expected_tokens(
            "fal.nano-banana-3", images_out=1, resolution="16K", prompt_chars=1, images_in=0
        )


def test_characters_are_billed_per_thousand() -> None:
    prices = book(
        **{
            "acme.voice": {
                "unit": "1k_chars",
                "rates": [{"kind": "list", "usd": 0.3, "source": "a"}],
            }
        }
    )
    assert prices.quote_units("acme.voice", 500).usd == Decimal("0.15")


def test_invalid_pricing_entries_stop_the_process() -> None:
    with pytest.raises(ConfigError, match="needs `usd`"):
        book(**{"a": per_second({"kind": "list", "source": "x"})})
    with pytest.raises(ConfigError, match="estimate"):
        book(
            **{
                "a": {
                    "unit": "token",
                    "rates": [
                        {
                            "kind": "list",
                            "source": "x",
                            "tokens": {
                                "input_usd_per_m": 1,
                                "output_text_usd_per_m": 1,
                                "output_image_usd_per_m": 1,
                            },
                        }
                    ],
                }
            }
        )


def test_a_priced_model_cannot_also_set_its_cost_in_capabilities() -> None:
    entry = {
        "kind": "image",
        "adapter": "studio_core.providers.fal_muse:FalMuseImageBackend",
        "model": "acme/img",
        "secret": "FAL_KEY",
        "max_ref_images": 1,
        "max_outputs": 1,
        "image_sizes": {"multiple": 16, "min_pixels": 1, "max_pixels": 10_000_000},
        "cost_usd_per_image": 0.5,
    }
    prices = book(
        **{"acme.img": {"unit": "image", "rates": [{"kind": "list", "usd": 0.01, "source": "a"}]}}
    )
    with pytest.raises(ConfigError, match=r"pricing\.yaml, not here"):
        CapabilityRegistry.from_mapping({"models": {"acme.img": entry}}, prices=prices)
    del entry["cost_usd_per_image"]
    with pytest.raises(ConfigError, match=r"no price for acme\.img"):
        CapabilityRegistry.from_mapping({"models": {"acme.img": entry}}, prices=book())


async def test_fal_sync_call_keeps_its_request_id_and_reported_cost() -> None:
    """ST-12: what fal says about a call (header x-fal-request-id, usage.cost) is kept."""
    image_bytes = tiny_png()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "fal.run":
            return httpx.Response(
                200,
                headers={"x-fal-request-id": "req-42"},
                json={
                    "images": [{"url": "https://cdn.fal.test/a.png"}],
                    "usage": {"cost": 0.0123, "output_image_tokens": 1120},
                },
            )
        return httpx.Response(200, content=image_bytes, headers={"content-type": "image/png"})

    registry = load_capabilities(CONFIG)
    backend = FalMuseImageBackend(
        registry.get("fal.muse-image-2"),
        api_key="k",
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        prices=registry.prices,
    )
    s = spec(
        media="image",
        backend_id="fal.muse-image-2",
        prompt="A laundromat on the moon.",
        images=0,
        n_outputs=1,
        params={"size": "1024x1024"},
    )
    request = backend.build(s, resolve(s))
    assert request.estimated_cost_usd == pytest.approx(0.01)
    with tempfile.TemporaryDirectory() as tmp:
        await backend.run(request, Path(tmp))
    billing = backend.pop_billing(request.request_hash)
    assert billing is not None and billing.request_id == "req-42" and billing.usd == 0.0123
    assert billing.usage["output_image_tokens"] == 1120
    assert backend.pop_billing(request.request_hash) is None
