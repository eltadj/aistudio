"""The recorded fal of the production rehearsal (`scripts/recorded_providers.py`) answers and
bills as fal does: what a job costs there is what its estimate said (M6-08)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from scripts.recorded_providers import RecordedFal
from studio_core.config import MediaConfig
from studio_core.media import MediaTools
from studio_core.providers.base import JobState
from studio_core.providers.registry import load_capabilities
from tests.factories import resolve, source_video, spec

CONFIG = Path(__file__).resolve().parents[2] / "config"
CAPS = load_capabilities(CONFIG)
VIDEOS = ["fal.muse-video-2", "fal.seedance-2.5"]


@pytest.mark.parametrize("backend_id", VIDEOS)
@pytest.mark.parametrize("operator", ["generate", "edit", "continue"])
async def test_a_job_costs_what_its_estimate_said(
    tmp_path: Path, backend_id: str, operator: str
) -> None:
    media = MediaTools(MediaConfig())
    clip = await media.color_clip(tmp_path / "s.mp4", width=1280, height=720, duration_s=5)

    def stored(request: httpx.Request) -> httpx.Response:
        video = request.url.path.endswith(".mp4")
        return httpx.Response(200, content=clip.read_bytes() if video else b"a picture")

    journal = tmp_path / "bills.jsonl"
    fal = RecordedFal(CAPS, media, video_s=0, journal=journal)
    fal.busy = 0
    fal.storage = httpx.AsyncClient(transport=httpx.MockTransport(stored))

    adapter: Any = CAPS.build(backend_id, api_key="k", client=httpx.AsyncClient(transport=fal))
    changed = operator != "generate"
    s = spec(
        backend_id=backend_id,
        operator=operator,
        source=changed,
        images=1,
        prompt="" if operator == "edit" else "Gus @Image1 rolls away.",
        instruction="Make @Image1 blue." if operator == "edit" else "",
        params={"duration": 4, "ratio": "16:9"},
    )
    source = source_video(duration_s=5, width=1280, height=720) if changed else None
    request = adapter.build(s, resolve(s, source=source))
    handle = await adapter.submit(request)
    assert (await adapter.poll(handle)).state is JobState.COMPLETED
    made = await media.probe(await adapter.download(handle, tmp_path / "out.mp4"))
    assert (made.width, made.height) == (1280, 720)
    assert made.duration_ms == pytest.approx(5000 if operator == "edit" else 4000, abs=100)

    bill = json.loads(journal.read_text())
    assert bill["request_id"] == handle.provider_job_id
    assert bill["cost_total"] == pytest.approx(request.estimated_cost_usd)


HEYGEN = "fal.heygen-video-1"


@pytest.mark.parametrize(
    ("asks", "frame", "usd"),
    [
        ({"images": 0}, (768, 1344), 6 * 0.035),
        ({"images": 0, "resolution": "1080p"}, (1080, 1890), 6 * 0.075),
        # The clip sent is billed with the clip made, and the images beyond the second.
        ({"images": 3, "videos": 1}, (768, 1344), 10 * 0.05 + 0.02),
    ],
)
async def test_heygen_bills_its_resolution_and_its_references(
    tmp_path: Path, asks: dict[str, Any], frame: tuple[int, int], usd: float
) -> None:
    media = MediaTools(MediaConfig())
    clip = await media.color_clip(tmp_path / "s.mp4", width=720, height=1280, duration_s=4)
    journal = tmp_path / "bills.jsonl"
    fal = RecordedFal(CAPS, media, video_s=0, journal=journal)
    fal.busy = 0
    fal.storage = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, content=clip.read_bytes()))
    )
    adapter: Any = CAPS.build(HEYGEN, api_key="k", client=httpx.AsyncClient(transport=fal))
    s = spec(
        backend_id=HEYGEN,
        prompt="A red apple rolls.",
        images=asks["images"],
        videos=asks.get("videos", 0),
        params={"duration": 6, "ratio": "9:16"}
        | ({"resolution": asks["resolution"]} if "resolution" in asks else {}),
    )
    request = adapter.build(s, resolve(s))
    handle = await adapter.submit(request)
    made = await media.probe(await adapter.download(handle, tmp_path / "out.mp4"))
    assert (made.width, made.height) == frame
    assert request.estimated_cost_usd == pytest.approx(usd)
    assert json.loads(journal.read_text())["cost_total"] == pytest.approx(usd)
