"""M3-06: one contract suite for every Muse Image adapter (Meta Model API, fal).

generate (1 to 10 outputs), edit and variation built from a GenerationSpec; sizes follow
`image_sizes` (sides multiple of 16, pixel range); one file per returned image; a region is
sent as a mask when the model supports masks, otherwise worded in the instruction, and that
fallback is the spec `region_fallback` returns (the one the caller stores). Responses are
replayed from hand-written cassettes (record_mode=none: nothing reaches the network)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from studio_core.errors import (
    ConfigError,
    ContentPolicyViolation,
    ProviderError,
    ProviderUnavailable,
    RateLimited,
)
from studio_core.ir.lab import Region
from studio_core.providers.base import (
    ImageBackend,
    ProviderRequest,
    ResolvedImage,
    is_retryable,
    region_fallback,
)
from studio_core.providers.registry import load_capabilities
from tests.factories import asset_uuid, ref_item, resolve, source_image, spec
from tests.snapshots import assert_snapshot
from tests.vcr_replay import Recorder, header

CONFIG = Path(__file__).resolve().parents[2] / "config"
CAPS = load_capabilities(CONFIG)
PNG = b"\x89PNG\r\n\x1a\n"


class Wire:
    """How one back end puts an image request on the wire."""

    backend_id = ""
    usd_per_image = 0.0
    folder = ""  # cassettes and snapshots
    key_name = ""
    auth_scheme = ""

    def payload(self, request: ProviderRequest) -> dict[str, Any]:
        return dict(request.body["input"])

    def with_inputs(self, request: ProviderRequest) -> bool:
        """Whether the request went to the endpoint that takes input images."""
        raise NotImplementedError

    def images(self, request: ProviderRequest) -> list[str]:
        raise NotImplementedError

    def mask(self, request: ProviderRequest) -> str | None:
        raise NotImplementedError

    def size(self, request: ProviderRequest) -> str:
        raise NotImplementedError

    def n(self, request: ProviderRequest) -> int:
        raise NotImplementedError

    def forged(self, prompt: str) -> ProviderRequest:
        """A request with one input image whatever its prompt says (never built)."""
        raise NotImplementedError


class MetaWire(Wire):
    backend_id = "meta.muse-image-2"
    usd_per_image = 0.04  # config/pricing.yaml: unconfirmed
    folder = "meta_muse_image"
    key_name = "META_MODEL_API_KEY"
    auth_scheme = "Bearer"

    def with_inputs(self, request: ProviderRequest) -> bool:
        return bool(request.body["endpoint"] == "/images/edits")

    def images(self, request: ProviderRequest) -> list[str]:
        return [i["image_url"] for i in request.body["input"].get("images", [])]

    def mask(self, request: ProviderRequest) -> str | None:
        mask = request.body["input"].get("mask")
        return mask["image_url"] if mask else None

    def size(self, request: ProviderRequest) -> str:
        return str(request.body["input"]["size"])

    def n(self, request: ProviderRequest) -> int:
        return int(request.body["input"]["n"])

    def forged(self, prompt: str) -> ProviderRequest:
        body = {
            "endpoint": "/images/edits",
            "input": {"prompt": prompt, "images": [{"image_url": "https://cdn.test/a.png"}]},
        }
        return ProviderRequest.of(self.backend_id, body, 0.04)


class FalWire(Wire):
    backend_id = "fal.muse-image-2"
    usd_per_image = 0.01  # config/pricing.yaml: fal's published price
    folder = "fal_muse_image"
    key_name = "FAL_KEY"
    auth_scheme = "Key"

    def with_inputs(self, request: ProviderRequest) -> bool:
        return str(request.body["endpoint"]).endswith("/edit")

    def images(self, request: ProviderRequest) -> list[str]:
        return list(request.body["input"].get("image_urls", []))

    def mask(self, request: ProviderRequest) -> str | None:
        return request.body["input"].get("mask_url")

    def size(self, request: ProviderRequest) -> str:
        size = request.body["input"]["image_size"]
        return f"{size['width']}x{size['height']}"

    def n(self, request: ProviderRequest) -> int:
        return int(request.body["input"]["num_images"])

    def forged(self, prompt: str) -> ProviderRequest:
        body = {
            "endpoint": "meta/muse-image-2/edit",
            "input": {"prompt": prompt, "image_urls": ["https://cdn.test/a.png"]},
        }
        return ProviderRequest.of(self.backend_id, body, 0.04)


WIRES = [MetaWire(), FalWire()]
by_backend = pytest.mark.parametrize("wire", WIRES, ids=[w.backend_id for w in WIRES])


def backend(wire: Wire, *, mask_edit: bool | None = None, **kwargs: Any) -> Any:
    kwargs.setdefault("api_key", "test-key-not-a-secret")
    caps = CAPS.get(wire.backend_id)
    if mask_edit is not None:
        caps = caps.model_copy(
            update={"supports": caps.supports.model_copy(update={"mask_edit": mask_edit})}
        )
    return CAPS.adapter_class(wire.backend_id)(caps, **kwargs)


def image_spec(wire: Wire, **kwargs: Any):  # type: ignore[no-untyped-def]
    return spec(media="image", backend_id=wire.backend_id, **kwargs)


def mask_image() -> ResolvedImage:
    return ResolvedImage(
        asset_id=asset_uuid("mask", 0),
        sha256=hashlib.sha256(b"mask").hexdigest(),
        url="https://cdn.test/mask.png",
        width=720,
        height=1280,
    )


# ---------------------------------------------------------------- construction
@by_backend
def test_needs_a_key_and_satisfies_the_protocol(wire: Wire) -> None:
    with pytest.raises(ConfigError, match=wire.key_name):
        backend(wire, api_key=None)
    adapter = backend(wire)
    assert isinstance(adapter, ImageBackend)
    assert adapter.capabilities().backend_id == wire.backend_id


# ---------------------------------------------------------------- pure builder
@by_backend
def test_generate_from_text_alone(wire: Wire) -> None:
    s = image_spec(
        wire,
        prompt="Turnaround sheet of a small grey sock puppet, flat light.",
        images=0,
        n_outputs=4,
        params={"size": "832x1216"},
    )
    request = backend(wire).build(s, resolve(s))
    assert not wire.with_inputs(request) and wire.images(request) == []
    assert (wire.size(request), wire.n(request)) == ("832x1216", 4)
    assert request.estimated_cost_usd == pytest.approx(4 * wire.usd_per_image)
    assert_snapshot(f"{wire.folder}/generate", request.model_dump(mode="json"))


@by_backend
def test_generate_with_references(wire: Wire) -> None:
    s = image_spec(wire, n_outputs=3)
    request = backend(wire).build(s, resolve(s))
    assert wire.with_inputs(request)
    assert wire.images(request) == [f"https://cdn.test/{r.item.asset_id}" for r in s.references]
    assert wire.payload(request)["prompt"] == s.prompt  # @Image1 and @Image2, as written
    assert_snapshot(f"{wire.folder}/generate_references", request.model_dump(mode="json"))


@by_backend
def test_edit_puts_the_source_first_and_words_the_box(wire: Wire) -> None:
    s = image_spec(
        wire,
        operator="edit",
        source=True,
        prompt="",
        instruction="Give her the red scarf of @Image1.",
        images=1,
        params={},  # no size: the source's
        region=Region(box=(0.25, 0.5, 0.5, 0.25)),
    )
    request = backend(wire).build(s, resolve(s, source=source_image(832, 1216)))
    assert wire.images(request) == [
        "https://cdn.test/source.png",  # the source is @Image1
        f"https://cdn.test/{s.references[0].item.asset_id}",
    ]
    assert wire.payload(request)["prompt"] == (
        "Edit @Image1. Give her the red scarf of @Image2. Change only the area 25% from the "
        "left and 50% from the top, 50% wide and 25% high. Keep everything else identical."
    )
    assert wire.size(request) == "832x1216" and wire.mask(request) is None
    assert_snapshot(f"{wire.folder}/edit", request.model_dump(mode="json"))


@by_backend
def test_variation_needs_no_prompt(wire: Wire) -> None:
    s = image_spec(
        wire, operator="variation", source=True, prompt="", images=0, n_outputs=4, params={}
    )
    request = backend(wire).build(s, resolve(s, source=source_image(1024, 1024)))
    assert wire.images(request) == ["https://cdn.test/source.png"]
    assert wire.payload(request)["prompt"].startswith("Make a variation of @Image1")
    assert (wire.size(request), wire.n(request)) == ("1024x1024", 4)
    assert_snapshot(f"{wire.folder}/variation", request.model_dump(mode="json"))


@by_backend
def test_region_fallback_is_noted_in_the_spec(wire: Wire) -> None:
    caps = CAPS.get(wire.backend_id)
    assert not caps.supports.mask_edit
    s = image_spec(
        wire,
        operator="edit",
        source=True,
        prompt="",
        instruction="Make the scarf red.",
        images=0,
        region=Region(box=(0.1, 0.2, 0.3, 0.4)),
    )
    noted = region_fallback(caps, s)
    assert noted.region is None
    assert noted.instruction == (
        "Make the scarf red. Change only the area 10% from the left and 20% from the top, "
        "30% wide and 40% high. Keep everything else identical."
    )
    assert region_fallback(caps, noted) == noted  # idempotent
    adapter = backend(wire)
    # What is sent is what the stored spec says: same request, same sha256.
    assert adapter.build(s, resolve(s)) == adapter.build(noted, resolve(noted))


@by_backend
def test_a_mask_goes_as_such_when_the_model_supports_it(wire: Wire) -> None:
    s = image_spec(
        wire,
        operator="edit",
        source=True,
        prompt="",
        instruction="Make the scarf red.",
        images=0,
        region=Region(mask_asset_id=asset_uuid("mask", 0)),
    )
    if wire.backend_id.startswith("fal."):  # fal publishes no mask field for Muse Image 2
        with pytest.raises(ProviderError, match="unknown field 'mask_url'"):
            backend(wire, mask_edit=True).build(s, resolve(s, mask=mask_image()))
        return
    request = backend(wire, mask_edit=True).build(s, resolve(s, mask=mask_image()))
    assert wire.mask(request) == "https://cdn.test/mask.png"
    assert "Change only" not in wire.payload(request)["prompt"]
    with pytest.raises(ProviderError, match="mask edits not supported"):
        backend(wire).build(s, resolve(s, mask=mask_image()))


REFUSALS = [
    ({"params": {"size": "830x1216"}}, "multiples of 16"),
    ({"params": {"size": "256x256"}}, "65536 pixels, allowed 262144-4608000"),
    ({"params": {"size": "4096x4096"}}, "allowed 262144-4608000"),
    ({"params": {}}, "params.size is required"),
    ({"images": 11, "prompt": "A crowd."}, "10 reference image"),
    (
        {"operator": "edit", "source": True, "instruction": "x", "images": 10, "prompt": ""},
        "accepts 10 input image",  # the source takes one of the ten slots
    ),
    ({"prompt": "Mira @Image3 waves."}, "@Image3 has no media"),
    ({"prompt": "Mira @Video1 dances.", "images": 1}, "@Video1 has no media"),
    ({"images": 1, "videos": 1, "prompt": "Mira @Image1."}, "0 reference video"),
    ({"operator": "upscale", "source": True, "prompt": ""}, "operator upscale not supported"),
    (
        {
            "operator": "edit",
            "source": True,
            "instruction": "x",
            "prompt": "",
            "region": Region(mask_asset_id=ref_item("image", 9).asset_id),
        },
        "mask edits not supported",
    ),
]


@by_backend
@pytest.mark.parametrize(("kwargs", "message"), REFUSALS)
def test_build_refuses_before_sending(wire: Wire, kwargs: dict[str, Any], message: str) -> None:
    s = image_spec(wire, **kwargs)
    with pytest.raises(ProviderError, match=message) as refused:
        backend(wire).build(s, resolve(s))
    assert refused.value.extra["provider_code"] == "invalid" and not is_retryable(refused.value)


# ---------------------------------------------------------------- network (cassettes)
@by_backend
async def test_run_writes_one_file_per_output(wire: Wire, tmp_path: Path) -> None:
    rec = Recorder(wire.folder)
    s = image_spec(wire, n_outputs=3)
    adapter = backend(wire)
    request = adapter.build(s, resolve(s))
    with rec.cassette("run_ok") as cassette:
        paths = await adapter.run(request, tmp_path / "out")
    assert cassette.all_played
    assert [p.name for p in paths] == [f"{request.request_hash[:16]}-0{i}.png" for i in (1, 2, 3)]
    contents = [p.read_bytes() for p in paths]
    assert all(c.startswith(PNG) for c in contents) and len(set(contents)) == 3
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == [p.name for p in paths]
    assert json.loads(rec.sent[0].body) == wire.payload(request)  # nothing added or dropped
    assert header(rec.sent[0], "authorization") == f"{wire.auth_scheme} test-key-not-a-secret"
    cdn = [r for r in rec.sent if r.host != rec.sent[0].host]
    if isinstance(wire, FalWire):
        assert {r.host for r in cdn} == {"v3.fal.media"}
    assert all(header(r, "authorization") is None for r in cdn)  # no provider key on a CDN


@by_backend
async def test_a_tag_without_media_is_never_sent(wire: Wire, tmp_path: Path) -> None:
    rec = Recorder(wire.folder)
    with rec.cassette("no_request"), pytest.raises(ProviderError, match="@Image2 has no media"):
        await backend(wire).run(wire.forged("Mira @Image2"), tmp_path)
    assert rec.sent == []


@by_backend
@pytest.mark.parametrize(
    ("cassette", "exception", "code", "retryable"),
    [
        ("run_content_policy", ContentPolicyViolation, "content_policy", False),
        ("run_rate_limited", RateLimited, "rate_limited", True),
        ("run_overloaded", ProviderUnavailable, "overloaded", True),
    ],
)
async def test_run_errors_are_normalised(
    wire: Wire,
    cassette: str,
    exception: type[Exception],
    code: str,
    retryable: bool,
    tmp_path: Path,
) -> None:
    s = image_spec(wire)
    adapter = backend(wire)
    with Recorder(wire.folder).cassette(cassette), pytest.raises(exception) as raised:
        await adapter.run(adapter.build(s, resolve(s)), tmp_path)
    assert raised.value.extra["provider_code"] == code  # type: ignore[attr-defined]
    assert is_retryable(raised.value) is retryable
    if cassette == "run_rate_limited":
        assert raised.value.extra["retry_after"] == "20"  # type: ignore[attr-defined]


@by_backend
@pytest.mark.parametrize(
    ("cassette", "message"),
    [("run_empty", "no image in the response"), ("run_not_an_image", "not a PNG, JPEG or WebP")],
)
async def test_unusable_answers_leave_nothing(
    wire: Wire, cassette: str, message: str, tmp_path: Path
) -> None:
    s = image_spec(wire)
    adapter = backend(wire)
    out = tmp_path / "out"
    with Recorder(wire.folder).cassette(cassette), pytest.raises(ProviderError, match=message):
        await adapter.run(adapter.build(s, resolve(s)), out)
    assert not out.exists() or list(out.iterdir()) == []


async def test_meta_outputs_given_as_urls_are_copied(tmp_path: Path) -> None:
    wire = MetaWire()
    rec = Recorder(wire.folder)
    s = image_spec(wire)
    adapter = backend(wire)
    request = adapter.build(s, resolve(s))
    with rec.cassette("run_urls") as cassette:
        paths = await adapter.run(request, tmp_path)
    assert cassette.all_played and len(paths) == 1  # fewer than asked: kept, and logged
    assert paths[0].read_bytes().startswith(PNG)
    cdn = [r for r in rec.sent if r.host != "api.meta.ai"]
    assert cdn and all(header(r, "authorization") is None for r in cdn)
