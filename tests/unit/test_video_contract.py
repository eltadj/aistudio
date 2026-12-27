"""M3-04, M3-05, M6-08, ST-50: one contract suite for every video adapter (Muse Video 2 on the
Meta Model API and on fal, Seedance 2.5 and HeyGen Video 1 on fal).

Each back end is described by a `Wire` (where its cassettes and snapshots live, how its body
names things); the tests themselves are the same for all. Request bodies are snapshot-tested
for the three operators; statuses and errors are replayed from hand-written cassettes
(record_mode=none: no request ever reaches the network)."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

from studio_core.errors import (
    ConfigError,
    ContentPolicyViolation,
    ProviderError,
    ProviderUnavailable,
    RateLimited,
)
from studio_core.ir.lab import Region
from studio_core.learning.canaries import load_canaries
from studio_core.providers.base import (
    ErrorCode,
    JobHandle,
    JobState,
    ProviderRequest,
    VideoBackend,
    is_retryable,
)
from studio_core.providers.registry import load_capabilities
from tests.factories import ref_item, resolve, source_video, spec
from tests.snapshots import assert_snapshot
from tests.vcr_replay import Recorder, header

CONFIG = Path(__file__).resolve().parents[2] / "config"
CAPS = load_capabilities(CONFIG)


class Wire:
    """How one back end puts a request on the wire (accessors read a built request)."""

    backend_id = ""
    usd_per_s = 0.0
    folder = ""  # cassettes and snapshots
    key_name = ""
    auth_scheme = ""
    job = ""
    edit_shape: tuple[int | str, str] = (6, "9:16")  # sent with an edit: those of the source
    # What an edit (6 s, with a reference video of 4 s) and a continuation of 5 s cost.
    edit_usd = 0.0
    continue_usd = 0.0
    continue_ratio = "16:9"
    continue_prompt = ""  # said before the person's words

    @property
    def changes_clips(self) -> bool:
        """It edits a clip and carries one on; a model that does not refuses both."""
        return CAPS.get(self.backend_id).supports.edit

    def said(self, prompt: str) -> str:
        """What the provider reads of a prompt written by the dialect."""
        return prompt

    def usd(self, seconds: float, images: int) -> float:
        """A new clip made from this many images."""
        return seconds * self.usd_per_s

    def payload(self, request: ProviderRequest) -> dict[str, Any]:
        """What goes over the wire, as JSON."""
        raise NotImplementedError

    def images(self, request: ProviderRequest) -> list[str]:
        raise NotImplementedError

    def videos(self, request: ProviderRequest) -> list[str]:
        """The tagged videos, @Video1 first."""
        raise NotImplementedError

    def previous(self, request: ProviderRequest) -> str | None:
        """The clip a continuation extends."""
        raise NotImplementedError

    def shape(self, request: ProviderRequest) -> tuple[int | str, str]:
        raise NotImplementedError

    def forged(self, prompt: str) -> ProviderRequest:
        """A request with one image reference whatever its prompt says (never built)."""
        raise NotImplementedError


class MetaWire(Wire):
    backend_id = "meta.muse-video-2"
    usd_per_s = 0.16  # config/pricing.yaml: unconfirmed, no published Meta price
    folder = "meta_muse_video"
    key_name = "META_MODEL_API_KEY"
    auth_scheme = "Bearer"
    job = "vid_8f2c41"
    edit_usd, continue_usd = 0.96, 0.80

    def payload(self, request: ProviderRequest) -> dict[str, Any]:
        return dict(request.body)

    def images(self, request: ProviderRequest) -> list[str]:
        return [i["image_url"] for i in request.body.get("reference_images", [])]

    def videos(self, request: ProviderRequest) -> list[str]:
        return [v["video_url"] for v in request.body.get("reference_videos", [])]

    def previous(self, request: ProviderRequest) -> str | None:
        previous = request.body.get("previous_video")
        return previous["video_url"] if previous else None

    def shape(self, request: ProviderRequest) -> tuple[int, str]:
        return request.body["duration"], request.body["ratio"]

    def forged(self, prompt: str) -> ProviderRequest:
        body = {"model": "muse-video-2.0", "prompt": prompt, "reference_images": [{}]}
        return ProviderRequest.of(self.backend_id, body, 0.96)


class FalWire(Wire):
    backend_id = "fal.muse-video-2"
    usd_per_s = 0.08  # config/pricing.yaml: fal's published price
    folder = "fal_muse_video"
    key_name = "FAL_KEY"
    auth_scheme = "Key"
    job = "8e3b1c74-5d2a-4f0e-9a61-2c7f0b9d4e18"
    # What is sent is billed too (ST-42): the clip (6 s), the reference video (4 s).
    edit_usd, continue_usd = 16 * 0.08, 11 * 0.08

    def payload(self, request: ProviderRequest) -> dict[str, Any]:
        return dict(request.body["input"])

    def images(self, request: ProviderRequest) -> list[str]:
        return list(request.body["input"].get("reference_image_urls", []))

    def videos(self, request: ProviderRequest) -> list[str]:
        return list(request.body["input"].get("video_urls", []))  # the source first on edits

    def previous(self, request: ProviderRequest) -> str | None:
        return request.body["input"].get("video_url")

    def shape(self, request: ProviderRequest) -> tuple[int, str]:
        payload = request.body["input"]
        length = payload["duration"]
        return length if length == "auto" else int(length), payload["aspect_ratio"]

    def forged(self, prompt: str) -> ProviderRequest:
        body = {
            "endpoint": "meta/muse-video-2/reference-to-video",
            "input": {"prompt": prompt, "reference_image_urls": ["https://cdn.test/a.png"]},
        }
        return ProviderRequest.of(self.backend_id, body, 0.96)


class SeedanceWire(FalWire):
    """One endpoint for references, edits and continuations: `task` says which. A video sent
    is billed with the seconds made, at a lower rate (ADR 0017)."""

    backend_id = "fal.seedance-2.5"
    usd_per_s = 0.473
    folder = "fal_seedance"
    edit_shape = ("auto", "auto")  # the model keeps those of the clip
    edit_usd = (6 + 6 + 4) * 0.283
    continue_usd = (6 + 5) * 0.283
    continue_ratio = "auto"
    continue_prompt = "Carry on from the end of @Video1. "

    def images(self, request: ProviderRequest) -> list[str]:
        return list(request.body["input"].get("image_urls", []))

    def videos(self, request: ProviderRequest) -> list[str]:
        return [] if self._extends(request) else list(request.body["input"].get("video_urls", []))

    def previous(self, request: ProviderRequest) -> str | None:
        return request.body["input"]["video_urls"][0] if self._extends(request) else None

    @staticmethod
    def _extends(request: ProviderRequest) -> bool:
        return request.body["input"].get("task") == "extension"

    def forged(self, prompt: str) -> ProviderRequest:
        body = {
            "endpoint": "bytedance/seedance-2.5/reference-to-video",
            "input": {"prompt": prompt, "image_urls": ["https://cdn.test/a.png"]},
        }
        return ProviderRequest.of(self.backend_id, body, 2.838)


class HeyGenWire(FalWire):
    """New videos only. Its price follows the resolution and the route, and each image beyond the
    second is billed (ADR 0024)."""

    backend_id = "fal.heygen-video-1"
    usd_per_s = 0.05  # from references, at 768p
    folder = "fal_heygen"

    def said(self, prompt: str) -> str:
        return re.sub(r"@(Image|Video|Audio)(\d+)", r"\1 \2", prompt)

    def usd(self, seconds: float, images: int) -> float:
        return seconds * self.usd_per_s + max(images - 2, 0) * 0.02

    def videos(self, request: ProviderRequest) -> list[str]:
        return list(request.body["input"].get("reference_video_urls", []))

    def forged(self, prompt: str) -> ProviderRequest:
        body = {
            "endpoint": "heygen/heygen-video/reference-to-video",
            "input": {"prompt": prompt, "reference_image_urls": ["https://cdn.test/a.png"]},
        }
        return ProviderRequest.of(self.backend_id, body, 0.3)


WIRES = [MetaWire(), FalWire(), SeedanceWire(), HeyGenWire()]
by_backend = pytest.mark.parametrize("wire", WIRES, ids=[w.backend_id for w in WIRES])
CHANGING = [w for w in WIRES if w.changes_clips]
by_changing_backend = pytest.mark.parametrize(
    "wire", CHANGING, ids=[w.backend_id for w in CHANGING]
)


def backend(wire: Wire, **kwargs: Any) -> Any:
    kwargs.setdefault("api_key", "test-key-not-a-secret")
    return CAPS.build(wire.backend_id, **kwargs)


def video_spec(wire: Wire, **kwargs: Any):  # type: ignore[no-untyped-def]
    return spec(backend_id=wire.backend_id, **kwargs)


def handle(wire: Wire) -> JobHandle:
    return JobHandle(
        backend_id=wire.backend_id, provider_job_id=wire.job, submitted_at=datetime.now(UTC)
    )


# ---------------------------------------------------------------- construction
@by_backend
def test_needs_a_key_and_satisfies_the_protocol(wire: Wire) -> None:
    with pytest.raises(ConfigError, match=wire.key_name):
        backend(wire, api_key=None)
    adapter = backend(wire)
    assert isinstance(adapter, VideoBackend)
    assert adapter.capabilities().backend_id == wire.backend_id


# ---------------------------------------------------------------- pure builder
@by_backend
def test_generate_body_snapshot(wire: Wire) -> None:
    s = video_spec(
        wire,
        prompt=(
            "Shot 1, 0-2s: medium close-up, slow push-in.\nMira @Image1 raises the red scarf. "
            'Gus @Image2 watches.\nMira, whispered, voice @Audio1: "That\'s the sock!"'
        ),
        images=2,
        audios=1,
        params={"duration": 6, "ratio": "9:16"},
    )
    request = backend(wire).build(s, resolve(s))
    assert request.estimated_cost_usd == pytest.approx(wire.usd(6, 2))
    assert wire.images(request) == [f"https://cdn.test/{r.item.asset_id}" for r in s.references[:2]]
    assert wire.videos(request) == [] and wire.previous(request) is None
    assert wire.shape(request) == (6, "9:16")
    assert wire.payload(request)["prompt"] == wire.said(s.prompt)  # the dialect's text, as is
    assert_snapshot(f"{wire.folder}/generate", request.model_dump(mode="json"))


@by_changing_backend
def test_edit_body_snapshot_shifts_video_tags_and_words_the_region(wire: Wire) -> None:
    s = video_spec(
        wire,
        operator="edit",
        source=True,
        prompt="",
        instruction="Make the scarf red and match the motion of @Video1.",
        images=1,
        videos=1,
        region=Region(box=(0.25, 0.5, 0.5, 0.25), t_start_ms=2000, t_end_ms=3500),
    )
    request = backend(wire).build(s, resolve(s))
    prompt = wire.payload(request)["prompt"]
    assert wire.videos(request) == [
        "https://cdn.test/source.mp4",  # the source clip is @Video1
        f"https://cdn.test/{s.references[1].item.asset_id}",
    ]
    assert prompt.startswith("Edit @Video1. Make the scarf red and match the motion of @Video2.")
    assert "25% from the left and 50% from the top, 50% wide and 25% high" in prompt
    assert "Change only 2-3.5s." in prompt
    assert wire.shape(request) == wire.edit_shape
    assert request.estimated_cost_usd == pytest.approx(wire.edit_usd)
    assert_snapshot(f"{wire.folder}/edit", request.model_dump(mode="json"))


@by_changing_backend
def test_continue_body_snapshot(wire: Wire) -> None:
    s = video_spec(
        wire,
        operator="continue",
        source=True,
        prompt="Gus @Image1 rolls out of frame, the neon flickers.",
        images=1,
        params={"duration": 5},
    )
    request = backend(wire).build(s, resolve(s, source=source_video(width=1280, height=720)))
    assert wire.previous(request) == "https://cdn.test/source.mp4" and wire.videos(request) == []
    assert wire.payload(request)["prompt"] == wire.continue_prompt + s.prompt
    assert wire.shape(request) == (5, wire.continue_ratio)
    assert request.estimated_cost_usd == pytest.approx(wire.continue_usd)
    assert_snapshot(f"{wire.folder}/continue", request.model_dump(mode="json"))


@by_backend
def test_each_route_is_priced_by_its_own_rate(wire: Wire) -> None:
    """ST-12: the same model costs what each provider charges (Muse on fal: 0.08 $/s)."""
    s = video_spec(wire, params={"duration": 8, "ratio": "16:9"})
    assert backend(wire).build(s, resolve(s)).estimated_cost_usd == pytest.approx(wire.usd(8, 2))


@by_backend
def test_the_trial_shots_are_asked_like_a_clip_of_an_episode(wire: Wire) -> None:
    """M9-07: a model with a dialect films the trial shots as they are, at the price announced."""
    canaries, model = load_canaries(CONFIG), CAPS.get(wire.backend_id)
    for name in canaries.set.clips:
        shown = canaries.case(name, at_most=1).shown
        stored = {picture: (uuid4(), "a" * 64) for _, picture in shown}
        s = canaries.request(name, model, stored)
        request = backend(wire).build(s, resolve(s))
        assert len(wire.images(request)) == len(shown)
        assert wire.shape(request) == (canaries.seconds(model), "9:16")
        assert request.estimated_cost_usd == pytest.approx(
            wire.usd(canaries.seconds(model), len(shown))
        )


# `{images}` and `{videos}` in a message are what the model accepts; "one too many" and "all"
# count from there.
REFUSALS = [
    ({"prompt": "Mira @Image3 waves."}, None, "@Image3 has no media"),
    ({"prompt": "@Audio1 hums.", "images": 0}, None, "@Audio1 has no media"),
    ({"images": "one too many"}, None, "{images} reference image"),
    ({"params": {"duration": 31, "ratio": "9:16"}}, None, "duration 31s"),
    ({"params": {"duration": 6, "ratio": "2:1"}}, None, "ratio 2:1"),
    ({"n_outputs": 2}, None, "2 outputs"),
    (
        {"operator": "edit", "source": True, "instruction": "x", "videos": "all", "prompt": ""},
        None,
        "{videos} reference video",  # the source clip takes one of the slots
    ),
    (
        {"operator": "edit", "source": True, "instruction": "x", "prompt": ""},
        source_video(width=1080, height=1920),
        "not an output size",
    ),
    (
        {"operator": "continue", "source": True, "params": {"duration": 6}},
        source_video().model_copy(update={"fps": 30.0}),
        "30.0 fps, needs 24",
    ),
    (
        {"operator": "continue", "source": True, "params": {"duration": 6}},
        source_video(duration_s=2.5),
        "lasts 2.5s",
    ),
    (
        {
            "operator": "edit",
            "source": True,
            "instruction": "x",
            "prompt": "",
            "region": Region(mask_asset_id=ref_item("image", 9).asset_id),
        },
        None,
        "mask edits not supported",
    ),
]


@by_backend
@pytest.mark.parametrize(("kwargs", "source", "message"), REFUSALS)
def test_build_refuses_before_sending(
    wire: Wire, kwargs: dict[str, Any], source: Any, message: str
) -> None:
    caps = CAPS.get(wire.backend_id)
    counts = {"one too many": caps.max_ref_images + 1, "all": caps.max_ref_videos}
    kwargs = {k: counts.get(v, v) if isinstance(v, str) else v for k, v in kwargs.items()}
    message = message.format(images=caps.max_ref_images, videos=caps.max_ref_videos)
    s = video_spec(wire, **kwargs)
    if s.operator != "generate" and not wire.changes_clips:
        message = f"operator {s.operator} not supported"
    with pytest.raises(ProviderError, match=message) as refused:
        backend(wire).build(s, resolve(s, source=source))
    assert refused.value.extra["provider_code"] == "invalid" and not is_retryable(refused.value)


# ---------------------------------------------------------------- network (cassettes)
@by_backend
async def test_submit_sends_the_exact_body(wire: Wire) -> None:
    rec = Recorder(wire.folder)
    s = video_spec(wire)
    adapter = backend(wire)
    request = adapter.build(s, resolve(s))
    with rec.cassette("submit_ok") as cassette:
        submitted = await adapter.submit(request)
    assert cassette.all_played
    assert submitted.provider_job_id == wire.job and submitted.backend_id == wire.backend_id
    assert json.loads(rec.sent[0].body) == wire.payload(request)  # nothing added or dropped
    assert header(rec.sent[0], "authorization") == f"{wire.auth_scheme} test-key-not-a-secret"


@by_backend
async def test_a_tag_without_media_is_never_sent(wire: Wire) -> None:
    rec = Recorder(wire.folder)
    with rec.cassette("no_request"), pytest.raises(ProviderError, match="@Image2 has no media"):
        await backend(wire).submit(wire.forged("Mira @Image2"))
    assert rec.sent == []


@by_backend
@pytest.mark.parametrize(
    ("cassette", "exception", "code", "retryable"),
    [
        ("submit_content_policy", ContentPolicyViolation, "content_policy", False),
        ("submit_rate_limited", RateLimited, "rate_limited", True),
        ("submit_overloaded", ProviderUnavailable, "overloaded", True),
    ],
)
async def test_submit_errors_are_normalised(
    wire: Wire, cassette: str, exception: type[Exception], code: str, retryable: bool
) -> None:
    s = video_spec(wire)
    adapter = backend(wire)
    with Recorder(wire.folder).cassette(cassette), pytest.raises(exception) as raised:
        await adapter.submit(adapter.build(s, resolve(s)))
    assert raised.value.extra["provider_code"] == code  # type: ignore[attr-defined]
    assert is_retryable(raised.value) is retryable
    if cassette == "submit_rate_limited":
        assert raised.value.extra["retry_after"] == "20"  # type: ignore[attr-defined]


@by_backend
async def test_poll_lifecycle(wire: Wire) -> None:
    adapter = backend(wire)
    with Recorder(wire.folder).cassette("poll_lifecycle") as cassette:
        states = [(await adapter.poll(handle(wire))).state for _ in range(3)]
    assert states == [JobState.QUEUED, JobState.RUNNING, JobState.COMPLETED]
    assert cassette.all_played


@by_backend
@pytest.mark.parametrize(
    ("cassette", "code", "retryable", "exception"),
    [
        ("poll_failed_retryable", ErrorCode.OVERLOADED, True, ProviderUnavailable),
        # A content-policy refusal is never retried as is, whatever the provider says.
        ("poll_failed_policy", ErrorCode.CONTENT_POLICY, False, ContentPolicyViolation),
    ],
)
async def test_poll_failures(
    wire: Wire, cassette: str, code: ErrorCode, retryable: bool, exception: type[Exception]
) -> None:
    with Recorder(wire.folder).cassette(cassette):
        status = await backend(wire).poll(handle(wire))
    assert status.state is JobState.FAILED and status.done
    assert status.error_code is code and status.retryable is retryable
    with pytest.raises(exception):
        status.raise_for_failure()


@by_backend
async def test_download_copies_the_file(wire: Wire, tmp_path: Path) -> None:
    dest = tmp_path / "takes" / "take.mp4"
    rec = Recorder(wire.folder)
    with rec.cassette("download_ok") as cassette:
        out = await backend(wire).download(handle(wire), dest)
    assert cassette.all_played
    assert out == dest and dest.read_bytes().startswith(b"fake-mp4-bytes")
    assert list(dest.parent.iterdir()) == [dest]  # no partial file left behind
    cdn = [r for r in rec.sent if r.host != rec.sent[0].host]  # vcrpy may capture a call twice
    assert all(header(r, "authorization") is None for r in cdn)  # no provider key on a CDN
    if isinstance(wire, FalWire):
        assert {r.host for r in cdn} == {"v3.fal.media"}


@by_backend
async def test_download_of_an_expired_video(wire: Wire, tmp_path: Path) -> None:
    dest = tmp_path / "take.mp4"
    with Recorder(wire.folder).cassette("download_expired"), pytest.raises(ProviderError) as raised:
        await backend(wire).download(handle(wire), dest)
    assert raised.value.extra["http_status"] == 404 and not is_retryable(raised.value)
    assert not dest.exists() and not (tmp_path / ".take.mp4.part").exists()
