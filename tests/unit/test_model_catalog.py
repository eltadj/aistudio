"""M3-11: model catalog. Adjustable parameters in capabilities.yaml, checked at start-up and
against each value (422), and GET /capabilities filtered by the configured secrets."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from services.api.main import create_app
from studio_core.errors import ConfigError, InvalidInput
from studio_core.providers.params import ParamSpec, check_params, framed_like
from studio_core.providers.registry import CapabilityRegistry, load_capabilities
from studio_core.settings import Settings
from tests.conftest import make_settings, make_token

CONFIG = Path(__file__).resolve().parents[2] / "config"
CAPS = load_capabilities(CONFIG)


def entry(**extra: Any) -> dict[str, Any]:
    return {
        "kind": "image",
        "adapter": "studio_core.providers.fake:FakeImageBackend",
        "max_outputs": 10,
        "image_sizes": {"multiple": 16, "min_pixels": 262144, "max_pixels": 4608000},
        "cost_usd_per_image": 0.04,
        **extra,
    }


def registry(**models: dict[str, Any]) -> CapabilityRegistry:
    return CapabilityRegistry.from_mapping({"models": models})


# ---------------------------------------------------------------- start-up checks
def test_committed_params() -> None:
    video = CAPS.get("meta.muse-video-2")
    assert list(video.params) == ["duration", "ratio"]
    duration = video.params["duration"]
    assert (duration.type, duration.min, duration.max, duration.default) == ("int", 4, 30, 6)
    assert CAPS.get("fal.muse-video-2").params == video.params  # inherited through extends
    image = CAPS.get("meta.muse-image-2")
    assert image.params["n_outputs"].max == 10 and image.params["size"].default == "832x1216"
    assert CAPS.get("elevenlabs.voice-design").params["n_outputs"].max == 3
    assert [m.operators for m in CAPS.of_kind("voice")] == [
        ["tts"],  # fal: ready voices, then designed ones (L2-07)
        ["tts", "voice_design"],
        ["tts"],
        ["voice_design"],
        ["tts", "voice_design"],
    ]
    assert CAPS.get("meta.muse-image-2").cost.model_dump() == {
        "unit": "image",
        "usd_per_unit": 0.04,
    }


@pytest.mark.parametrize(
    ("params", "message"),
    [
        ({"sharpness": {"type": "int", "label": "x"}}, r"params: sharpness: unknown parameter"),
        ({"size": {"type": "enum", "values": ["1000x1000"], "label": "x"}}, "multiples of 16"),
        ({"n_outputs": {"type": "int", "min": 1, "max": 12, "label": "x"}}, "within 1-10"),
        ({"seed": {"type": "int", "label": "x"}}, "takes no seed"),
        ({"n_outputs": {"type": "int", "min": 1, "max": 4, "label": "x", "sharp": 1}}, "sharp"),
        ({"n_outputs": {"type": "int", "min": 1, "max": 4, "default": 9, "label": "x"}}, "9"),
        (
            {"n_outputs": {"type": "int", "min": 1, "max": 4, "label": "x", "operators": ["tts"]}},
            "operator tts not supported",
        ),
    ],
)
def test_a_bad_parameter_stops_the_start_up(params: dict[str, Any], message: str) -> None:
    supports = {"edit": True, "seed": False}
    with pytest.raises(ConfigError, match=message):
        registry(m=entry(params=params, supports=supports))


def test_video_parameters_must_fit_the_model() -> None:
    video = {
        "kind": "video",
        "adapter": "studio_core.providers.fake:FakeVideoBackend",
        "duration_s": {"min": 4, "max": 15},
        "ratios": ["9:16"],
        "cost_usd_per_s": 0.1,
    }
    with pytest.raises(ConfigError, match="within 4-15"):
        registry(
            v={**video, "params": {"duration": {"type": "int", "min": 4, "max": 30, "label": "d"}}}
        )
    with pytest.raises(ConfigError, match="among the model's ratios"):
        registry(
            v={**video, "params": {"ratio": {"type": "enum", "values": ["16:9"], "label": "r"}}}
        )


def test_secrets_are_named_and_known() -> None:
    real = entry(adapter="studio_core.providers.meta_muse_image:MetaMuseImageBackend")
    with pytest.raises(ConfigError, match="names its secret"):
        registry(m=real)
    with pytest.raises(ConfigError, match="pattern"):
        registry(m={**real, "secret": "meta key"})
    named = registry(m={**real, "secret": "ACME_API_KEY"})
    with pytest.raises(ConfigError, match=r"unknown secret \(m: ACME_API_KEY\)"):
        named.check_secrets(Settings.secret_names())
    CAPS.check_secrets(Settings.secret_names())  # the committed file names real settings
    assert {"META_MODEL_API_KEY", "FAL_KEY", "ELEVENLABS_API_KEY"} <= Settings.secret_names()


# ---------------------------------------------------------------- values
def test_values_are_checked_and_completed() -> None:
    image = CAPS.get("meta.muse-image-2").params
    checked = check_params(image, {"n_outputs": 2}, "generate")
    assert (checked.params, checked.n_outputs) == ({"size": "832x1216"}, 2)
    assert check_params(image, {}, "edit").params == {}  # size applies to generate only
    assert check_params(image, {}, "edit").n_outputs == 4

    video = CAPS.get("meta.muse-video-2").params
    assert check_params(video, {"duration": 12}, "generate").params == {
        "duration": 12,
        "ratio": "9:16",
    }
    assert check_params(video, {}, "continue").params == {"ratio": "9:16"}


@pytest.mark.parametrize(
    ("backend_id", "values", "operator", "message"),
    [
        ("meta.muse-video-2", {"duration": 31}, "generate", "between 4 and 30"),
        ("meta.muse-video-2", {"duration": 6.5}, "generate", "must be an integer"),
        ("meta.muse-video-2", {"duration": True}, "generate", "must be an integer"),
        ("meta.muse-video-2", {"ratio": "2:1"}, "generate", "must be one of 9:16"),
        ("meta.muse-video-2", {"duration": 6}, "edit", "does not apply to edit"),
        ("meta.muse-image-2", {"n_outputs": 0}, "generate", "between 1 and 10"),
        ("meta.muse-image-2", {"quality": "hd"}, "generate", "unknown parameter 'quality'"),
        ("elevenlabs.voice-design", {"n_outputs": 4}, "voice_design", "between 1 and 3"),
    ],
)
def test_a_value_out_of_bounds_is_a_422(
    backend_id: str, values: dict[str, Any], operator: str, message: str
) -> None:
    with pytest.raises(InvalidInput, match=message) as refused:
        check_params(CAPS.get(backend_id).params, values, operator)
    problem = refused.value.to_problem()
    assert problem["status"] == 422 and problem["field"].startswith("params.")


def test_param_spec_rules() -> None:
    assert ParamSpec(type="number", label="g", min=0, max=1).refuse(0.5) is None
    assert ParamSpec(type="bool", label="b").refuse("yes") == "must be true or false"
    assert ParamSpec(type="text", label="t", max_length=3).refuse("four") == (
        "has at most 3 characters"
    )
    for bad in (
        {"type": "enum", "label": "e"},
        {"type": "int", "label": "i", "values": ["a"]},
        {"type": "text", "label": "t", "min": 1},
        {"type": "int", "label": "i", "min": 1.5},
        {"type": "int", "label": "i", "min": 5, "max": 4},
        {"type": "enum", "label": "e", "values": ["a", "a"]},
        {"type": "int", "label": "i", "max_length": 3},
    ):
        with pytest.raises(ValueError):
            ParamSpec.model_validate(bad)


# ---------------------------------------------------------------- GET /capabilities
async def catalog(settings: Settings, **params: str) -> httpx.Response:
    app = create_app(settings=settings)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test/api/v1",
        headers={"Authorization": f"Bearer {make_token()}"},
    ) as client:
        return await client.get("/capabilities", params=params)


async def test_only_configured_back_ends_are_listed() -> None:
    r = await catalog(make_settings())
    assert r.status_code == 200, r.text
    fakes = ["fake.video", "fake.video-fine", "fake.image", "fake.image-fine", "fake.audio"]
    assert [m["backend_id"] for m in r.json()] == fakes

    with_meta = make_settings(meta_model_api_key=SecretStr("m" * 8))
    ids = [m["backend_id"] for m in (await catalog(with_meta)).json()]
    assert ids == ["meta.muse-video-2", "meta.muse-image-2", *fakes]
    assert "fal.muse-video-2" not in ids and "elevenlabs.tts" not in ids

    voice = make_settings(elevenlabs_api_key=SecretStr("e" * 8))
    voices = (await catalog(voice, kind="voice")).json()
    assert [m["backend_id"] for m in voices] == [
        "elevenlabs.tts",
        "elevenlabs.voice-design",
        "fake.audio",
    ]

    prod = make_settings(studio_env="prod", fal_key=SecretStr("f" * 8))
    assert [m["backend_id"] for m in (await catalog(prod)).json()] == [
        "fal.muse-video-2",
        "fal.seedance-2.5",  # the second engine (M6-08): never the default
        "fal.heygen-video-1",  # the third (ST-50)
        "fal.nano-banana-3",  # the default image model comes first (ST-13)
        "fal.gpt-image-2.6-flare",  # then the ones a person may prefer (ST-34)
        "fal.gpt-image-2.6-sunburst",
        "fal.muse-image-2",
        "fal.eleven-v3",  # the fal key alone gives voices (L2-07)
        "fal.qwen3-voice",
    ]  # no fakes in production
    assert (await catalog(make_settings(), kind="music")).status_code == 422


async def test_a_listed_model_carries_its_picker() -> None:
    settings = make_settings(meta_model_api_key=SecretStr("m" * 8))
    (video,) = (await catalog(settings, kind="video")).json()[:1]
    assert video["backend_id"] == "meta.muse-video-2" and video["fake"] is False
    assert video["operators"] == ["generate", "edit", "continue"]
    assert video["params"][0] == {
        "name": "duration",
        "type": "int",
        "label": "Durée (s)",
        "default": 6,
        "min": 4.0,
        "max": 30.0,
        "values": None,
        "value_labels": None,
        "max_length": None,
        "help": None,
        "operators": ["generate"],
    }
    assert video["params"][1]["values"] == ["9:16", "16:9", "1:1", "4:3", "3:4", "21:9"]
    assert video["limits"]["duration_s"] == {"min": 4, "max": 30}
    assert video["limits"]["max_ref_images"] == 20 and video["limits"]["image_sizes"] is None
    assert video["supports"]["continue"] is True and video["supports"]["seed"] is False
    assert video["cost"] == {"unit": "second", "usd_per_unit": 0.16}
    assert video["output_retention_days"] == 30
    assert "secret" not in video and "adapter" not in video  # nothing about the deployment


async def test_nano_banana_3_offers_ratio_resolution_and_a_token_price() -> None:
    """ST-13: with a fal key, the default image model, its picker and where its price comes
    from (per token, the call's reported cost being what is settled)."""
    settings = make_settings(fal_key=SecretStr("f" * 8))
    images = (await catalog(settings, kind="image")).json()
    nb3 = images[0]
    assert nb3["backend_id"] == "fal.nano-banana-3" and nb3["label"] == "Nano Banana 3 (fal)"
    assert [p["name"] for p in nb3["params"]] == ["ratio", "resolution", "thinking", "n_outputs"]
    resolution = nb3["params"][1]
    assert resolution["values"] == ["1K", "2K", "4K"] and resolution["default"] == "1K"
    assert nb3["limits"]["max_outputs"] == 4 and nb3["limits"]["image_sizes"] is None
    assert nb3["price"]["billed_per"] == "token" and nb3["price"]["kind"] == "list"
    assert [m["label"] for m in images[1:4]] == [
        "ChatGPT Image 2.6 Flare (fal)",
        "ChatGPT Image 2.6 Sunburst (fal)",
        "Muse Image 2 (fal)",
    ]
    flare = images[1]
    assert flare["about"] == "Rapide, pour tous les jours"
    quality = flare["params"][0]
    assert quality["values"] == ["low", "medium", "high", "xhigh", "max"]
    assert quality["value_labels"]["max"] == "Maximale"


# ------------------------------------------------------------------ the frame of an image (ST-22)
@pytest.mark.parametrize(
    ("backend", "operator", "size", "frame"),
    [
        ("fake.video", "generate", (832, 1216), {"ratio": "3:4"}),
        ("fake.video", "generate", (1376, 768), {"ratio": "16:9"}),
        ("fake.video", "generate", (1024, 1024), {"ratio": "1:1"}),
    ],
)
def test_a_result_keeps_the_frame_of_the_image_it_starts_from(
    backend: str, operator: str, size: tuple[int, int], frame: dict[str, str]
) -> None:
    assert framed_like(CAPS.get(backend).params, *size, operator) == frame


def test_a_model_without_a_choice_of_frame_is_left_alone() -> None:
    assert framed_like({}, 832, 1216, "generate") == {}


@pytest.mark.parametrize("backend", [caps.backend_id for caps in CAPS])
def test_the_closest_frame_is_always_one_the_model_accepts(backend: str) -> None:
    specs = CAPS.get(backend).params
    for size in ((832, 1216), (1920, 1080), (1000, 1000)):
        for operator in ("generate", "edit"):
            check_params(specs, framed_like(specs, *size, operator), operator)
