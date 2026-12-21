"""ST-16: where each reference of the next generation goes in the provider's request."""

from __future__ import annotations

from pathlib import Path

from studio_core.ir.generation import RefRole
from studio_core.lab.delivery import delivery
from studio_core.providers.base import ProviderRequest
from studio_core.providers.registry import load_capabilities
from tests.factories import ref_item, resolve, spec

CONFIG = Path(__file__).resolve().parents[2] / "config"
CAPS = load_capabilities(CONFIG)


def sent(backend_id: str, **kwargs: object):  # type: ignore[no-untyped-def]
    s = spec(backend_id=backend_id, **kwargs)
    refs = resolve(s)
    keys = {} if CAPS.get(backend_id).is_fake else {"api_key": "test-key-not-a-secret"}
    adapter = CAPS.build(backend_id, **keys)
    return delivery(adapter.build(s, refs), refs)


def test_references_go_to_reference_to_video_under_its_field_names() -> None:
    d = sent(
        "fal.muse-video-2", images=2, audios=1, prompt="Mira @Image1 sings @Audio1 to @Image2."
    )
    assert d.endpoint is not None and d.endpoint.endswith("/reference-to-video")
    assert [(r.tag, r.fields) for r in d.references] == [
        ("@Image1", ["reference_image_urls[0]"]),
        ("@Image2", ["reference_image_urls[1]"]),
        ("@Audio1", ["reference_audio_urls[0]"]),
    ]
    assert d.missing == []


def test_a_keyframe_alone_is_the_first_image() -> None:
    first = ref_item("image", 0).model_copy(update={"role": RefRole.KEYFRAME})
    d = sent("fal.muse-video-2", references=[first], prompt="@Image1 turns her head.")
    assert d.endpoint is not None and d.endpoint.endswith("/image-to-video")
    assert [(r.tag, r.fields, r.asset_id) for r in d.references] == [
        ("@Image1", ["image_url"], first.asset_id)
    ]


def test_nano_banana_sends_its_images_in_order() -> None:
    d = sent(
        "fal.nano-banana-3",
        media="image",
        images=2,
        prompt="@Image1 meets @Image2.",
        params={"ratio": "3:4", "resolution": "1K"},
    )
    assert [(r.tag, r.fields) for r in d.references] == [
        ("@Image1", ["image_urls[0]"]),
        ("@Image2", ["image_urls[1]"]),
    ]


def test_a_reference_missing_from_the_body_is_said() -> None:
    s = spec(backend_id="fal.muse-video-2", images=2, prompt="@Image1 and @Image2.")
    refs = resolve(s)
    body = {"endpoint": "x/reference-to-video", "input": {"image_urls": [refs.items[0].url]}}
    d = delivery(ProviderRequest.of("fal.muse-video-2", body, 0.0), refs)
    assert [r.tag for r in d.missing] == ["@Image2"]
    assert d.references[0].fields == ["image_urls[0]"]


def test_the_fake_sends_each_reference_with_its_tag() -> None:
    d = sent("fake.image", media="image", images=2, prompt="@Image1 and @Image2.")
    assert d.endpoint is None
    assert [r.fields for r in d.references] == [["references[0].url"], ["references[1].url"]]
