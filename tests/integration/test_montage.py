"""M8-01 to M8-05: from the clips a person kept to the files to publish, on fake back ends.

The film lasts what its shots last, its subtitles follow what is said, each opening is a file
of its own, a published episode keeps its files, and it proposes images to the library.
"""

from __future__ import annotations

import io
import json
import uuid
import zipfile
from itertools import chain, repeat
from pathlib import Path
from typing import Any

import opentimelineio as otio
import pytest
from sqlalchemy import func, select

from scripts.fake_showrunner import judge_clip
from studio_core.config import MediaConfig, load_production_config
from studio_core.db import models
from studio_core.media import MediaTools
from studio_core.providers.llm import LLMCall
from tests.integration.conftest import lab as lab
from tests.integration.test_episode_compiler import studio as studio
from tests.integration.test_episodes_api import AGENT, Desk
from tests.integration.test_episodes_api import desk as desk

pytestmark = pytest.mark.integration
MEDIA = MediaTools(MediaConfig())
POST = load_production_config(Path(__file__).resolve().parents[2] / "config").post


async def to_final(desk: Desk) -> dict[str, Any]:
    await desk.to_clips()
    await desk.launch("clips")
    await desk.play()
    for clip in (await desk.ok("GET", "/episodes/{id}/clips"))["clips"]:
        [take] = clip["takes"]
        await desk.ok("POST", "/reviews", item_type="take", item_id=take["id"], verdict="accept")
    return await desk.play()


async def montage(desk: Desk) -> dict[str, Any]:
    found: dict[str, Any] = await desk.ok("GET", "/episodes/{id}/montage")
    return found


async def content(desk: Desk, asset_id: str) -> bytes:
    async with desk.studio.db.session() as s:
        asset = await s.get_one(models.Asset, uuid.UUID(asset_id))
        return await desk.studio.store.get_bytes(asset.storage_key)


async def test_the_film_its_files_and_what_it_gives_back(desk: Desk, tmp_path: Path) -> None:
    now = await to_final(desk)
    assert (now["status"], now["waits"], now["doing"]) == ("final_review", "final_gate", None)
    film = await montage(desk)
    assert film["complete"] and not film["released"] and film["files"] == []
    shots = [(c["key"], c["start_s"], c["seconds"]) for c in film["cuts"]]
    assert [key for key, _, _ in shots] == ["ep13.sh01", "ep13.sh02"]
    # M8-02: the film lasts what its shots last, to a frame.
    assert film["seconds"] == pytest.approx(sum(s for _, _, s in shots))
    assert shots[1][1] == pytest.approx(shots[0][2])
    # M8-03: the words of the script, while they are said in the clip.
    [caption] = film["captions"]
    assert caption["lines"] == ["Ma chaussette !"]
    async with desk.studio.db.session() as s:
        a = models.Artifact
        [heard] = await s.scalars(select(a).where(a.kind == "transcript"))
    words = json.loads(await content(desk, str(heard.asset_id)))["words"]
    assert caption["start_s"] == pytest.approx(shots[1][1] + words[0][1], abs=0.15)
    assert caption["end_s"] >= shots[1][1] + words[-1][2] - 0.15

    previews = {o["key"]: o["preview"] for o in film["openings"]}
    assert set(previews) == {"direct", "close", "moment"}
    assert {(p["width"], p["height"]) for p in previews.values()} == {(540, 960)}
    assert len({p["sha256"] for p in previews.values()}) == 3
    lengths = {k: p["duration_ms"] / 1000 for k, p in previews.items()}
    assert lengths["direct"] == pytest.approx(film["seconds"], abs=0.06)
    assert lengths["moment"] == pytest.approx(film["seconds"] + POST.openings.seconds, abs=0.06)
    # The story turns nowhere in this script: the other shot opens the third version.
    assert film["moment_shot_id"] == film["cuts"][1]["shot_id"] and not film["moment_chosen"]

    await desk.gate("final")
    now = await desk.play()
    assert now["status"] == "published"
    film = await montage(desk)
    files = {f["key"]: f for f in film["files"]}
    assert film["released"] and list(files) == [
        "direct",
        "close",
        "moment",
        "clean",
        "subtitles",
        "timeline",
    ]
    for name in ("direct", "close", "moment", "clean"):
        asset = files[name]["asset"]
        assert (asset["width"], asset["height"], asset["mime"]) == (1080, 1920, "video/mp4")
        assert files[name]["name"].startswith("ep13-") and files[name]["name"].endswith(".mp4")
    # M8-02: the loudness the platforms expect.
    master = tmp_path / "master.mp4"
    master.write_bytes(await content(desk, files["direct"]["asset"]["id"]))
    said = await MEDIA.ffmpeg_says(
        *("-i", str(master), "-af", "loudnorm=print_format=json", "-f", "null", "-")
    )
    measured = json.loads(said[said.rindex("{") : said.rindex("}") + 1])
    assert float(measured["input_i"]) == pytest.approx(-14, abs=1)

    # M8-01: the timeline opens elsewhere, with its media beside it.
    pack = zipfile.ZipFile(io.BytesIO(await content(desk, files["timeline"]["asset"]["id"])))
    names = pack.namelist()
    assert {"ep13.otio", "ep13.srt"} < set(names) and len(names) == 4
    timeline = otio.adapters.read_from_string(pack.read("ep13.otio").decode(), "otio_json")
    targets = {c.media_reference.target_url for c in timeline.find_clips()}
    assert targets <= set(names)
    assert timeline.duration().to_seconds() == pytest.approx(film["seconds"])
    subtitles = (await content(desk, files["subtitles"]["asset"]["id"])).decode()
    assert "Ma chaussette !" in subtitles and pack.read("ep13.srt").decode() == subtitles

    # Saved under its own name.
    r = await desk.api.get(f"/assets/{files['moment']['asset']['id']}/content?download=true")
    assert files["moment"]["name"] in r.headers["location"]

    mira_shot = film["cuts"][1]["shot_id"]
    # M8-05: images of the kept takes, proposed and nothing more.
    proposed = film["proposed"]
    assert {(p["entity_name"], p["shot_key"]) for p in proposed} == {
        ("Gus", "ep13.sh01"),
        ("Mira", "ep13.sh02"),
    }
    assert {p["status"] for p in proposed} == {"candidate"}
    mira = next(p for p in proposed if p["entity_name"] == "Mira")
    items = await desk.api.get(f"/entities/{mira['entity_id']}/capsule?status=candidate")
    [item] = [i for i in items.json()["items"] if i["id"] == mira["item_id"]]
    clip = (await desk.ok("GET", "/episodes/{id}/clips"))["clips"][1]["takes"][0]
    assert item["from_take"] == {
        "episode_id": desk.id,
        "episode_number": 13,
        "shot_id": mira_shot,
        "shot": "ep13.sh02",
        "take_id": clip["id"],
        "clip_id": clip["clip"]["id"],
        "at_s": pytest.approx(item["from_take"]["at_s"]),
    }


async def test_the_strong_moment_is_a_choice_and_only_its_opening_is_made_again(
    desk: Desk,
) -> None:
    await to_final(desk)
    before = await montage(desk)
    first = before["cuts"][0]["shot_id"]
    r = await desk.api.patch(
        f"/episodes/{desk.id}/montage", json={"moment_shot_id": first}, headers=AGENT
    )
    assert r.status_code == 403
    now = await desk.ok("PATCH", "/episodes/{id}/montage", moment_shot_id=first)
    assert (now["doing"], now["waits"], now["done"], now["total"]) == ("assembly", None, 2, 3)
    r = await desk.call("POST", "/episodes/{id}/gates/final", decision="approve")
    assert r.status_code == 409  # what is approved is what was watched
    assert (await montage(desk))["openings"][2]["preview"] is None

    now = await desk.play()
    assert now["waits"] == "final_gate"
    after = await montage(desk)
    assert after["moment_shot_id"] == first and after["moment_chosen"]
    old, new = before["openings"], after["openings"]
    assert [o["preview"]["id"] for o in old[:2]] == [o["preview"]["id"] for o in new[:2]]
    assert old[2]["preview"]["id"] != new[2]["preview"]["id"]

    r = await desk.call("PATCH", "/episodes/{id}/montage", moment_shot_id=str(uuid.uuid4()))
    assert r.status_code == 404
    # Back to what the studio chose: it is made already.
    now = await desk.ok("PATCH", "/episodes/{id}/montage", moment_shot_id=None)
    assert now["waits"] == "final_gate"


async def test_a_gesture_is_over_before_the_film_moves_on(desk: Desk) -> None:
    """TM-05: Claude says when the gesture of each clip is finished, in the answer it already
    gives; the studio does not cut before, as long as the clip lasts."""

    def judged(call: LLMCall) -> dict[str, Any]:
        first = str(call.metadata["unit"]).endswith(".uA")
        return judge_clip(call) | {"action_over": [0 if first else 1]}

    desk.llm.on(purpose="production.judge_clip", respond=judged)
    await to_final(desk)
    [one, two] = (await montage(desk))["cuts"]
    takes = (await desk.ok("GET", "/episodes/{id}/film-edit"))["takes"]
    whole = [t["asset"]["duration_ms"] / 1000 for t in takes]
    assert one["seconds"] == pytest.approx(whole[0], abs=1 / 24) and one["seconds"] > 2
    assert two["seconds"] < whole[1]  # nothing to finish there: the length it was asked for
    # The table says it, so that a person can cut there too.
    assert [t["action_end_s"] for t in takes] == [pytest.approx(whole[0], abs=0.1), None]


async def test_another_take_makes_another_film(desk: Desk) -> None:
    await to_final(desk)
    before = await montage(desk)
    second = before["cuts"][1]["shot_id"]
    now = await desk.gate("final", decision="changes", note="Plus près", shots=[second])
    assert now["status"] == "generating"
    now = await desk.play()
    assert now["waits"] == "takes"
    clips = (await desk.ok("GET", "/episodes/{id}/clips"))["clips"]
    [take] = [t for t in clips[1]["takes"] if t["status"] == "needs_review"]
    await desk.ok("POST", "/reviews", item_type="take", item_id=take["id"], verdict="accept")
    now = await desk.play()
    assert now["waits"] == "final_gate"
    after = await montage(desk)
    assert after["openings"][0]["preview"]["id"] != before["openings"][0]["preview"]["id"]


async def test_a_montage_that_fails_is_tried_again(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    from studio_core.errors import MediaError
    from studio_core.production.montage import MontageService

    real = MontageService.assemble

    async def broken(self: MontageService, episode_id: uuid.UUID) -> None:
        raise MediaError("ffmpeg stopped")

    monkeypatch.setattr(MontageService, "assemble", broken)
    await desk.to_clips()
    await desk.launch("clips")
    await desk.play()
    for clip in (await desk.ok("GET", "/episodes/{id}/clips"))["clips"]:
        await desk.ok(
            "POST", "/reviews", item_type="take", item_id=clip["takes"][0]["id"], verdict="accept"
        )
    now = await desk.play()
    assert (now["doing"], now["waits"], now["problem"]["step"]) == (None, None, "assembly")

    monkeypatch.setattr(MontageService, "assemble", real)
    await desk.ok("POST", "/episodes/{id}/retry")
    now = await desk.play()
    assert (now["waits"], now["problem"]) == ("final_gate", None)


async def test_images_far_from_the_official_ones_are_left_out(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    from studio_core.production.enrich import Enrichment

    likeness = chain((0.4, 0.93), repeat(0.4))

    async def measured(self: Enrichment, *args: Any) -> float:
        return next(likeness)

    monkeypatch.setattr(Enrichment, "_likeness", measured)
    await to_final(desk)
    await desk.gate("final")
    assert (await desk.play())["status"] == "published"
    [kept] = (await montage(desk))["proposed"]
    assert kept["identity"] == pytest.approx(0.93)
    # Asked twice, nothing is proposed twice.
    assert await desk.deps.enrichment().propose(uuid.UUID(desk.id)) == []
    async with desk.studio.db.session() as s:
        ci = models.CapsuleItem
        found = await s.scalar(
            select(func.count()).select_from(ci).where(ci.id == uuid.UUID(kept["item_id"]))
        )
    assert found == 1
