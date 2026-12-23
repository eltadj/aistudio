"""M3-01: provider contract, capability registry and error normalisation."""

from __future__ import annotations

import hashlib
import json
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
import yaml
from pydantic import ValidationError

from studio_core.errors import (
    ConfigError,
    ContentPolicyViolation,
    NotFound,
    ProviderError,
    ProviderUnavailable,
    RateLimited,
)
from studio_core.ir.base import EntityRef
from studio_core.ir.generation import ReferenceItem, RefRole
from studio_core.providers.base import (
    ErrorCode,
    ImageSizeRules,
    JobHandle,
    JobState,
    JobStatus,
    ModelCapabilities,
    ProviderRequest,
    ResolvedReference,
    ResolvedReferences,
    canonical_json,
    code_from_http,
    is_retryable,
    provider_exception,
)
from studio_core.providers.registry import CapabilityRegistry, load_capabilities
from tests.conftest import make_settings

CONFIG = Path(__file__).resolve().parents[2] / "config"


def video_entry(**extra: Any) -> dict[str, Any]:
    return {
        "kind": "video",
        "adapter": "studio_core.providers.fake:FakeVideoBackend",
        "duration_s": {"min": 4, "max": 30},
        "cost_usd_per_s": 0.1,
        **extra,
    }


def registry(models: dict[str, Any], **top: Any) -> CapabilityRegistry:
    return CapabilityRegistry.from_mapping({"models": models, **top})


# ---------------------------------------------------------------- registry
def test_committed_capabilities_load() -> None:
    caps = load_capabilities(CONFIG)
    meta = caps.get("meta.muse-video-2")
    assert meta.kind == "video" and meta.model == "muse-video-2.0"
    assert meta.max_ref_images == 20 and meta.max_ref_videos == 5 and meta.max_ref_audios == 5
    assert 4 in meta.duration_s and 30 in meta.duration_s and 31 not in meta.duration_s  # type: ignore[operator]
    assert meta.supports.edit and meta.supports.continue_ and not meta.supports.seed
    assert meta.fps == 24 and meta.output_retention_days == 30

    # `extends` keeps the parent's values and replaces what the child names.
    fal = caps.get("fal.muse-video-2")
    assert fal.adapter.endswith("fal_muse:FalMuseVideoBackend")
    assert fal.model == "meta/muse-video-2"
    prices = {"cost_usd_per_s", "cost_usd_per_s_with_video"}
    own = {"backend_id", "adapter", "model", "secret", "label", "supports", *prices}
    assert fal.model_dump(exclude=own) == meta.model_dump(exclude=own)
    # A nested mapping merges: fal only says that a new video takes no reference video (L2-08).
    assert meta.supports.reference_videos and not fal.supports.reference_videos
    # And that an image alone is the first image of the clip (ST-37).
    assert fal.supports.first_frame_param and not meta.supports.first_frame_param
    assert fal.supports == meta.supports.model_copy(
        update={"reference_videos": False, "first_frame_param": True}
    )
    # Prices come from pricing.yaml, per back end (ST-12): fal's published 0.08 $/s.
    assert (fal.cost_usd_per_s, meta.cost_usd_per_s) == (0.08, 0.16)
    assert (meta.secret, fal.secret) == ("META_MODEL_API_KEY", "FAL_KEY")
    image = caps.get("meta.muse-image-2")
    assert image.image_sizes == ImageSizeRules(multiple=16, min_pixels=262144, max_pixels=4608000)
    assert {m.backend_id for m in caps.of_kind("video")} >= {"fake.video", "meta.muse-video-2"}
    with pytest.raises(NotFound):
        caps.get("acme.nope")


def test_unknown_key_is_refused() -> None:
    with pytest.raises(ConfigError, match=r"m\.video: max_ref_imgs: unknown key"):
        registry({"m.video": video_entry(max_ref_imgs=3)})
    with pytest.raises(ConfigError, match=r"supports\.sed: unknown key"):
        registry({"m.video": video_entry(supports={"seed": True, "sed": True})})
    with pytest.raises(ConfigError, match="unknown top-level key"):
        registry({"m.video": video_entry()}, defaults={})
    with pytest.raises(ConfigError, match="backend_id: unknown key"):
        registry({"m.video": video_entry(backend_id="other")})


def test_extends_errors() -> None:
    with pytest.raises(ConfigError, match="extends unknown model 'ghost'"):
        registry({"m.video": video_entry(extends="ghost")})
    with pytest.raises(ConfigError, match="circular extends"):
        registry({"a": video_entry(extends="b"), "b": video_entry(extends="a")})
    # A child that only overrides one nested flag keeps the parent's other flags.
    caps = registry(
        {
            "base": video_entry(supports={"edit": True, "continue": True}),
            "child": {"extends": "base", "supports": {"edit": False}},
        }
    )
    assert not caps.get("child").supports.edit and caps.get("child").supports.continue_


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        (video_entry(cost_usd_per_s=None), "a video model needs cost_usd_per_s"),
        ({"kind": "image", "adapter": "a.b:C"}, "needs image_sizes or ratios, cost_usd_per_image"),
        ({"kind": "voice", "adapter": "a.b:C"}, "needs cost_usd_per_1k_chars"),
        (video_entry(adapter="no_colon"), "adapter"),
        (video_entry(kind="music"), "kind"),
        (video_entry(duration_s={"min": 10, "max": 4}), "greater than"),
        (video_entry(ratios=["5:4"]), "ratios"),
        (video_entry(concurrency=0), "concurrency"),
    ],
)
def test_invalid_entries(entry: dict[str, Any], message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        registry({"m": entry})


def test_missing_or_empty_file(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="missing"):
        load_capabilities(tmp_path)
    (tmp_path / "capabilities.yaml").write_text("models: {}\n")
    (tmp_path / "pricing.yaml").write_text("models: {}\n")
    with pytest.raises(ConfigError, match="non-empty"):
        load_capabilities(tmp_path)


def test_adapters_are_imported_lazily() -> None:
    caps = registry(
        {
            "ok": video_entry(adapter="studio_core.providers.fake:FakeLLM"),
            "no.module": video_entry(adapter="studio_core.providers.nowhere:X", secret="X_KEY"),
            "no.class": video_entry(adapter="studio_core.providers.fake:Nothing"),
        }
    )
    from studio_core.providers.fake import FakeLLM

    assert caps.adapter_class("ok") is FakeLLM
    with pytest.raises(ConfigError, match="cannot import adapter module"):
        caps.adapter_class("no.module")
    with pytest.raises(ConfigError, match="has no class Nothing"):
        caps.adapter_class("no.class")


def test_api_refuses_to_start_with_an_unknown_key(tmp_path: Path) -> None:
    from services.api.main import create_app

    config = tmp_path / "config"
    shutil.copytree(CONFIG, config)
    data = yaml.safe_load((config / "capabilities.yaml").read_text())
    data["models"]["meta.muse-video-2"]["max_duration"] = 30
    (config / "capabilities.yaml").write_text(yaml.safe_dump(data))

    with pytest.raises(ConfigError, match=r"meta\.muse-video-2: max_duration: unknown key"):
        create_app(make_settings(config_dir=config))
    assert create_app(make_settings(config_dir=CONFIG)).state.capabilities.get("fake.video")


# ---------------------------------------------------------------- requests and jobs
def test_provider_request_hash_is_the_canonical_sha256() -> None:
    body = {"prompt": "Mira waves", "duration": 6, "reference_images": [{"image_url": "u"}]}
    req = ProviderRequest.of("meta.muse-video-2", body, 0.96)
    expected = hashlib.sha256(
        json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    assert req.request_hash == expected
    reordered = dict(reversed(list(body.items())))
    assert ProviderRequest.of("x", reordered, 0).request_hash == expected
    assert canonical_json({"b": 1, "a": "é"}) == '{"a":"é","b":1}'

    with pytest.raises(ValidationError, match="request_hash"):
        ProviderRequest(backend_id="x", body=body, estimated_cost_usd=0, request_hash="0" * 64)
    with pytest.raises(ValidationError):
        req.body = {}  # type: ignore[misc]


def test_job_status_failure_mapping() -> None:
    handle = JobHandle(backend_id="b", provider_job_id="v1", submitted_at=datetime.now(UTC))
    assert handle.provider_job_id == "v1"
    assert not JobStatus(state=JobState.RUNNING).done
    JobStatus(state=JobState.COMPLETED).raise_for_failure()  # no-op

    with pytest.raises(ValidationError, match="needs an error_code"):
        JobStatus(state=JobState.FAILED)
    with pytest.raises(ValidationError, match="only a failed job"):
        JobStatus(state=JobState.RUNNING, error_code=ErrorCode.UNKNOWN)

    def failure(code: ErrorCode, retryable: bool = False) -> Exception:
        status = JobStatus(state="failed", error_code=code, retryable=retryable, error_message="m")
        assert status.done
        with pytest.raises(Exception) as caught:
            status.raise_for_failure()
        return caught.value

    policy = failure(ErrorCode.CONTENT_POLICY, retryable=True)
    assert isinstance(policy, ContentPolicyViolation) and not is_retryable(policy)
    assert policy.extra["provider_code"] == "content_policy"
    limited = failure(ErrorCode.RATE_LIMITED)
    assert isinstance(limited, RateLimited) and is_retryable(limited)
    overloaded = failure(ErrorCode.OVERLOADED)
    assert isinstance(overloaded, ProviderUnavailable) and is_retryable(overloaded)
    invalid = failure(ErrorCode.INVALID, retryable=True)
    assert type(invalid) is ProviderError and not is_retryable(invalid)
    assert is_retryable(failure(ErrorCode.UNKNOWN, retryable=True))
    assert not is_retryable(failure(ErrorCode.UNKNOWN))


def test_error_helpers() -> None:
    assert [code_from_http(s) for s in (400, 404, 422, 429, 500, 503, 529)] == [
        ErrorCode.INVALID,
        ErrorCode.INVALID,
        ErrorCode.INVALID,
        ErrorCode.RATE_LIMITED,
        ErrorCode.UNKNOWN,
        ErrorCode.OVERLOADED,
        ErrorCode.OVERLOADED,
    ]
    # The class decides by default; an explicit flag wins.
    assert RateLimited("slow down").is_retryable
    assert not ProviderError("bad").is_retryable
    assert not ProviderUnavailable("down", retryable=False).is_retryable
    assert not is_retryable(ValueError("x"))
    exc = provider_exception(ErrorCode.UNKNOWN, "odd", retryable=True, job="v1")
    assert exc.extra == {"provider_code": "unknown", "job": "v1"}


# ---------------------------------------------------------------- capabilities helpers
def test_costs_and_image_sizes() -> None:
    caps = load_capabilities(CONFIG)
    assert caps.get("meta.muse-video-2").video_cost(6) == pytest.approx(0.96)
    assert caps.get("meta.muse-image-2").image_cost(3) == pytest.approx(0.12)
    assert caps.get("elevenlabs.tts").voice_cost(2000) == pytest.approx(0.6)
    with pytest.raises(ProviderError, match="per-image"):
        caps.get("meta.muse-video-2").image_cost(1)

    rules = caps.get("meta.muse-image-2").image_sizes
    assert rules is not None
    assert rules.check(720, 1280) is None
    assert "multiples of 16" in (rules.check(1000, 1000) or "")
    assert "pixels" in (rules.check(256, 256) or "")
    assert "pixels" in (rules.check(4096, 4096) or "")


def test_model_capabilities_are_frozen() -> None:
    caps = ModelCapabilities.model_validate({"backend_id": "m", **video_entry()})
    with pytest.raises(ValidationError):
        caps.concurrency = 9  # type: ignore[misc]


# ---------------------------------------------------------------- reference tags
def ref(media: str, role: RefRole, entity: EntityRef | None, label: str) -> ResolvedReference:
    item = ReferenceItem(
        asset_id=uuid4(),
        sha256="0" * 64,
        media=media,  # type: ignore[arg-type]
        role=role,
        entity=entity,
        label=label,
        reason="test",
    )
    return ResolvedReference(item=item, url=f"https://cdn.test/{label}")


def test_tags_are_numbered_per_media_in_array_order() -> None:
    mira = EntityRef(entity_id=uuid4(), slug="mira")
    gus = EntityRef(entity_id=uuid4(), slug="gus")
    laundromat = EntityRef(entity_id=uuid4(), slug="laundromat")
    refs = ResolvedReferences(
        items=[
            ref("image", RefRole.IDENTITY, mira, "mira-front"),
            ref("image", RefRole.IDENTITY, gus, "gus-front"),
            ref("audio", RefRole.VOICE, mira, "mira-voice"),
            ref("image", RefRole.OUTFIT, mira, "mira-raincoat"),
            ref("video", RefRole.MOTION, gus, "gus-rolls"),
            ref("image", RefRole.LOCATION_PLATE, laundromat, "plate"),
            ref("image", RefRole.STYLE, None, "style"),
        ]
    )
    assert refs.tags() == [
        "@Image1",
        "@Image2",
        "@Audio1",
        "@Image3",
        "@Video1",
        "@Image4",
        "@Image5",
    ]
    assert refs.tags_for(mira) == "@Image1 @Image3"  # the voice is not an appearance tag
    assert refs.tags_for(gus) == "@Image2 @Video1"
    assert refs.tags_for(laundromat) == "@Image4"
    assert refs.tags_for_role("style") == "@Image5"
    assert refs.voice_tag(mira) == "@Audio1"
    assert refs.voice_tag(gus) == ""
    assert [r.item.label for r in refs.of_media("image")][:2] == ["mira-front", "gus-front"]
