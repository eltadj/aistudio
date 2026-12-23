"""ST-10: fal requests follow the schemas fal publishes, and a video goes to the endpoint
that fits what it carries (text, a first frame, references, a clip to edit or continue).

The 422 the creator met (« At least one reference image or audio clip is required ») came
from references sent as `image_urls` to `reference-to-video`, which reads
`reference_image_urls`: fal ignored them."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from studio_core.errors import ProviderError
from studio_core.ir.generation import RefRole
from studio_core.lab.jobs import failure_reason
from studio_core.lab.orchestration import GenerationFailure
from studio_core.providers.explain import explain
from studio_core.providers.fal_schema import SCHEMA_DIR, input_problems, input_schema
from studio_core.providers.registry import load_capabilities
from tests.factories import ref_item, resolve, source_video, spec

CONFIG = Path(__file__).resolve().parents[2] / "config"
CAPS = load_capabilities(CONFIG)
VIDEO = "fal.muse-video-2"


def adapter() -> Any:
    return CAPS.build(VIDEO, api_key="test-key-not-a-secret")


def build(**kwargs: Any) -> tuple[str, dict[str, Any]]:
    source = kwargs.pop("resolved_source", None)
    s = spec(backend_id=VIDEO, **kwargs)
    request = adapter().build(s, resolve(s, source=source))
    endpoint = str(request.body["endpoint"])
    assert input_problems(endpoint, request.body["input"]) == []  # the published contract
    return endpoint.rsplit("/", 1)[-1], dict(request.body["input"])


def keyframe(i: int = 0) -> Any:
    return ref_item("image", i).model_copy(update={"role": RefRole.KEYFRAME})


def test_a_clip_sent_is_billed_with_the_clip_made() -> None:
    """ST-42: 6 s received and 6 s made, as fal publishes it for an edit and a continuation."""
    for changes in ({"operator": "edit", "instruction": "Red scarf."}, {"operator": "continue"}):
        s = spec(backend_id=VIDEO, source=True, images=0, prompt="She waves.", **changes)
        request = adapter().build(s, resolve(s))
        assert request.estimated_cost_usd == pytest.approx(12 * 0.08)
    new = spec(backend_id=VIDEO, images=2, prompt="Mira @Image1 greets Gus @Image2.")
    assert adapter().build(new, resolve(new)).estimated_cost_usd == pytest.approx(6 * 0.08)


def test_every_published_schema_loads() -> None:
    files = sorted(SCHEMA_DIR.glob("*.json"))
    assert len(files) >= 9
    for path in files:
        endpoint = path.stem.replace("_", "/")
        schema, _ = input_schema(endpoint)
        what = {
            "prompt",
            "text",
            "audio_url",
            "source_audio_url",
        }  # a picture, a line said, a voice to clone
        assert what & set(schema["properties"]), path.name


def test_text_only_goes_to_text_to_video() -> None:
    endpoint, payload = build(prompt="A red apple rolls across a table.", images=0)
    assert endpoint == "text-to-video"
    assert set(payload) == {"prompt", "duration", "aspect_ratio", "resolution"}


def test_references_reach_the_provider_under_their_real_names() -> None:
    endpoint, payload = build(
        images=2, audios=1, prompt="Mira @Image1 sings @Audio1 to Gus @Image2."
    )
    assert endpoint == "reference-to-video"
    assert len(payload["reference_image_urls"]) == 2
    assert len(payload["reference_audio_urls"]) == 1
    assert "image_urls" not in payload and "audio_urls" not in payload


def test_a_single_keyframe_animates_that_image() -> None:
    endpoint, payload = build(references=[keyframe()], prompt="@Image1 slowly turns her head.")
    assert endpoint == "image-to-video"
    assert payload["image_url"].endswith(str(keyframe().asset_id))
    assert payload["prompt"] == "the image slowly turns her head."
    assert "reference_image_urls" not in payload


def test_two_images_to_start_from_are_references_for_muse() -> None:
    """Its image-to-video route has a first image, no last one (Seedance has both)."""
    endpoint, payload = build(references=[keyframe(0), keyframe(1)], prompt="@Image1 to @Image2.")
    assert endpoint == "reference-to-video" and len(payload["reference_image_urls"]) == 2


def test_a_keyframe_with_other_references_goes_to_references() -> None:
    endpoint, payload = build(
        references=[keyframe(0), ref_item("image", 1)], prompt="@Image1 then Gus @Image2."
    )
    assert endpoint == "reference-to-video" and len(payload["reference_image_urls"]) == 2


def test_an_identity_image_alone_is_a_reference_not_a_first_frame() -> None:
    endpoint, _ = build(images=1, prompt="Mira @Image1 waves.")
    assert endpoint == "reference-to-video"


def test_edit_sends_the_source_first_in_video_urls() -> None:
    endpoint, payload = build(
        operator="edit", source=True, prompt="", instruction="Make it night.", images=0
    )
    assert endpoint == "video-to-video"
    assert payload["video_urls"] == ["https://cdn.test/source.mp4"]
    assert "video_url" not in payload


def test_continue_sends_the_clip_untagged() -> None:
    endpoint, payload = build(
        operator="continue",
        source=True,
        prompt="Gus @Image1 rolls away.",
        images=1,
        params={"duration": 5},
        resolved_source=source_video(width=1280, height=720),
    )
    assert endpoint == "continue-video"
    assert payload["video_url"] == "https://cdn.test/source.mp4"
    assert len(payload["reference_image_urls"]) == 1


def test_a_reference_video_is_refused_for_a_new_video() -> None:
    s = spec(backend_id=VIDEO, images=0, videos=1, prompt="Like @Video1.")
    with pytest.raises(ProviderError, match="takes no reference video for a new video"):
        adapter().build(s, resolve(s))


def test_the_schema_catches_a_misnamed_field() -> None:
    problems = input_problems(
        "meta/muse-video-2/reference-to-video",
        {"prompt": "Mira @Image1.", "image_urls": ["https://cdn.test/a.png"], "duration": 3},
    )
    assert "unknown field 'image_urls'" in problems
    assert any(p.startswith("duration:") for p in problems)


def test_image_to_video_requires_its_image() -> None:
    problems = input_problems("meta/muse-video-2/image-to-video", {"prompt": "Turn."})
    assert any("'image_url' is a required property" in p for p in problems)


@pytest.mark.parametrize(
    ("message", "title"),
    [
        (
            "fal.muse-video-2: GET /meta/muse-video-2/requests/01a2 -> 422: Value error, "
            "At least one reference image or audio clip is required",
            "aucune image ni aucun son",
        ),
        ("prompt tag @Image3 has no media (2 image(s) given)", "référence qui n’est pas jointe"),
        ("fal.muse-video-2 takes no reference video for a new video: edit", "vidéo de référence"),
        ("content_policy_violation: flagged", "refusé le contenu"),
        # The sentences of https://docs.fal.ai/errors, with and without the error type.
        (
            "fal.nano-banana-3: POST /google/nano-banana-3 -> 422: The content could not be "
            "processed because it contained material flagged by a content checker.",
            "refusé le contenu",
        ),
        (
            "no_media_generated: The model did not generate the expected output for this prompt.",
            "rien produit",
        ),
        ("file_download_error: File download error", "pas pu lire une des images"),
        ("image_too_small: Image too small", "taille acceptée"),
        ("fal platform API unreachable: connection reset", "ne répond pas"),
    ],
)
def test_known_failures_are_explained_in_french_with_a_fix(message: str, title: str) -> None:
    explained = explain(message)
    assert explained is not None and title in explained.title and explained.hint


def test_an_unknown_failure_is_left_as_it_is() -> None:
    assert explain("something odd happened") is None


def test_a_failure_stored_on_a_generation_carries_the_explanation() -> None:
    failure = GenerationFailure(
        "provider_error", "Value error, At least one reference image or audio clip is required"
    )
    stored = failure.to_json()
    assert stored["message"].startswith("Value error")  # the technical message stays
    assert "aucune image" in stored["title"] and stored["hint"]
    assert failure_reason(stored) == f"{stored['title']} {stored['hint']}"
    # Stored before the explanations: explained when read (ST-26).
    old = {"code": failure.code, "message": failure.message, "retryable": False}
    assert failure_reason(old) == failure_reason(stored)
    assert "odd" not in (failure_reason({"code": "unknown", "message": "odd -> 499"}) or "")
    assert failure_reason({"code": "budget_exceeded", "message": "plafond atteint"}) == (
        "plafond atteint"
    )


async def test_the_api_answers_a_provider_refusal_in_french_with_the_fix() -> None:
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    from services.api.problems import install_problem_handlers

    app = FastAPI()
    install_problem_handlers(app)

    @app.get("/refused")
    async def refused() -> None:
        raise ProviderError("prompt tag @Image3 has no media (2 image(s) given)", retryable=False)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        problem = (await client.get("/refused")).json()
    assert problem["detail"] == "Le texte cite une référence qui n’est pas jointe."
    assert problem["hint"].startswith("Retirez la mention")
    assert problem["technical"].startswith("prompt tag @Image3")
