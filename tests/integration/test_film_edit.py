"""TM-01 and TM-02: the film of an episode in the hands of a person, on fake back ends.

What they do on the editing table is a draft; put in use it is the film, made by the studio and
kept as a version. A published episode can be cut again: it gets new files, the canon does not
move.
"""

from __future__ import annotations

import io
import uuid
import zipfile
from typing import Any

import opentimelineio as otio
import pytest
from sqlalchemy import func, select

from studio_core.db import models
from studio_core.media.synth import tone_pcm, wav_bytes
from tests.integration.conftest import lab as lab
from tests.integration.test_episode_compiler import studio as studio
from tests.integration.test_episodes_api import AGENT, Desk
from tests.integration.test_episodes_api import desk as desk
from tests.integration.test_montage import content, montage, to_final

pytestmark = pytest.mark.integration


async def table(desk: Desk) -> dict[str, Any]:
    found: dict[str, Any] = await desk.ok("GET", "/episodes/{id}/film-edit")
    return found


async def save(desk: Desk, edit: dict[str, Any], revision: int) -> int:
    r = await desk.call("PUT", "/episodes/{id}/film-edit", edit=edit, revision=revision)
    assert r.status_code == 200, r.text
    found: int = r.json()["revision"]
    return found


async def a_music(desk: Desk) -> str:
    data = wav_bytes(tone_pcm(2.0, frequency=700), sample_rate=48000)
    async with desk.studio.db.session() as s:
        made = await desk.deps.assets(s).put(data, mime="audio/wav")
        return str(made.asset.id)


async def test_a_person_makes_the_montage(desk: Desk) -> None:
    await to_final(desk)
    before = await montage(desk)
    assert (before["version"], before["draft"], before["editable"]) == (0, False, True)
    first = await table(desk)
    assert (first["revision"], first["changed"], first["versions"]) == (0, False, [])
    edit = first["edit"]
    assert edit == first["automatic"]
    one, two = edit["pieces"]
    assert [p["shot_id"] for p in edit["pieces"]] == [c["shot_id"] for c in before["cuts"]]
    assert one["follow"] and one["frames"] == round(before["cuts"][0]["seconds"] * 24)
    # Everything the episode has can be put in it, with what is said in each clip.
    assert [(t["number"], t["kept"]) for t in first["takes"]] == [(1, True), (1, True)]
    [said] = first["takes"][1]["said"]
    assert " ".join(w["text"] for row in said["rows"] for w in row) == "Ma chaussette !"
    # Colours are brought together place by place, no further than the configuration says.
    assert len({s["place_id"] for s in first["shots"]}) == 1
    config = desk.deps.production
    assert config and first["settings"]["match"] == config.post.table.match.model_dump()

    # The first shot loses its beginning, the second one comes first, slower, with a title and a
    # music under them.
    music = await a_music(desk)
    edit["pieces"] = [
        two | {"speed": 0.5},
        one
        | {"start": 12, "frames": one["frames"] - 12, "join": {"kind": "dissolve", "frames": 8}},
    ]
    edit["sounds"] = [
        {"id": "m1", "asset_id": music, "at": 0, "frames": 240, "loop": True, "duck": True}
    ]
    edit["titles"] = [{"id": "t1", "text": "La chaussette", "at": 4, "frames": 30}]
    r = await desk.api.put(
        f"/episodes/{desk.id}/film-edit", json={"edit": edit, "revision": 0}, headers=AGENT
    )
    assert r.status_code == 403
    assert await save(desk, edit, 0) == 1
    # Saved from another tab: nothing is lost without a word.
    r = await desk.call("PUT", "/episodes/{id}/film-edit", edit=edit, revision=0)
    assert (r.status_code, r.json()["code"]) == (409, "stale_revision")
    now = await montage(desk)
    assert (now["draft"], now["version"], now["openings"]) == (True, 0, before["openings"])
    again = await table(desk)
    assert (again["revision"], again["changed"]) == (1, True)
    assert again["film"] == first["film"]
    assert again["edit"]["pieces"][0]["speed"] == 0.5
    assert [a["id"] for a in again["media"]] == [music]

    used = await desk.ok("POST", "/episodes/{id}/film-edit/use", revision=1)
    assert (used["in_use"], used["revision"], used["changed"]) == (1, 0, False)
    assert used["film"] == used["edit"]
    assert (await desk.ok("GET", "/episodes/{id}"))["doing"] == "assembly"
    now = await desk.play()
    # A person made it: nobody is paid to watch it again.
    assert now["waits"] == "final_gate"
    film = await montage(desk)
    assert (film["version"], film["draft"]) == (1, False)
    assert [c["key"] for c in film["cuts"]] == ["ep13.sh02", "ep13.sh01"]
    assert film["seconds"] == pytest.approx(before["seconds"] - 0.5)
    # The line is said at half the pace: its subtitle stays twice as long.
    [caption], [heard] = film["captions"], before["captions"]
    assert caption["lines"] == ["Ma chaussette !"]
    long, short = (c["end_s"] - c["start_s"] for c in (caption, heard))
    assert long > short
    preview = film["openings"][0]["preview"]
    assert preview["duration_ms"] / 1000 == pytest.approx(film["seconds"], abs=0.06)

    # Back to the montage of the studio: what was made then is found again.
    revision = await save(desk, first["automatic"], 0)
    used = await desk.ok("POST", "/episodes/{id}/film-edit/use", revision=revision)
    assert [v["seconds"] for v in used["versions"]] == [None, pytest.approx(film["seconds"])]
    assert (await desk.ok("GET", "/episodes/{id}"))["waits"] == "final_gate"
    back = await montage(desk)
    assert (back["version"], back["openings"]) == (0, before["openings"])
    r = await desk.call("POST", "/episodes/{id}/film-edit/use", revision=0)
    assert r.status_code == 409  # nothing changed

    # An earlier version can be laid on the table again.
    old = await desk.ok("GET", "/episodes/{id}/film-edit/versions/1")
    assert old["edit"]["titles"][0]["text"] == "La chaussette" and old["changed"]
    assert (await desk.call("GET", "/episodes/{id}/film-edit/versions/9")).status_code == 404


async def test_a_published_episode_is_cut_again(desk: Desk) -> None:
    await to_final(desk)
    await desk.gate("final")
    assert (await desk.play())["status"] == "published"
    before = await montage(desk)
    async with desk.studio.db.session() as s:
        facts = await s.scalar(select(func.count()).select_from(models.Event))
    first = await table(desk)
    edit = first["edit"]
    one, two = edit["pieces"]
    half = one["frames"] // 2
    # Its first shot cut in two, and what is left of it held longer than it was filmed.
    edit["pieces"] = [
        one | {"frames": half},
        one | {"id": "b", "start": half, "frames": 200, "view": {"zoom": 2, "x": -1}},
        two,
    ]
    revision = await save(desk, edit, 0)
    await desk.ok("POST", "/episodes/{id}/film-edit/use", revision=revision)
    now = await desk.ok("GET", "/episodes/{id}")
    assert (now["status"], now["doing"], now["waits"]) == ("published", "export", None)
    # Until they are ready, the episode is what it was.
    assert (await montage(desk))["files"] == before["files"]
    now = await desk.play()
    assert (now["status"], now["doing"], now["problem"]) == ("published", None, None)
    after = await montage(desk)
    assert after["released"] and after["seconds"] == pytest.approx(
        before["seconds"] + (half + 200 - one["frames"]) / 24
    )
    old, new = ({f["key"]: f for f in m["files"]} for m in (before, after))
    assert old.keys() == new.keys()
    assert all(old[k]["asset"]["id"] != new[k]["asset"]["id"] for k in old)
    async with desk.studio.db.session() as s:
        assert await s.scalar(select(func.count()).select_from(models.Event)) == facts

    pack = zipfile.ZipFile(io.BytesIO(await content(desk, new["timeline"]["asset"]["id"])))
    film = otio.adapters.read_from_string(pack.read("ep13.otio").decode(), "otio_json")
    assert {c.media_reference.target_url for c in film.find_clips()} <= set(pack.namelist())
    assert film.duration().to_seconds() == pytest.approx(after["seconds"])


async def test_another_take_takes_its_place_in_the_montage(desk: Desk) -> None:
    await to_final(desk)
    first = await table(desk)
    edit = first["edit"]
    second = edit["pieces"][1]
    edit["pieces"][1] = second | {"volume": 0.5}
    edit["titles"] = [{"id": "t", "text": "Fin", "at": 10, "frames": 24}]
    await desk.ok("POST", "/episodes/{id}/film-edit/use", revision=await save(desk, edit, 0))
    await desk.play()
    await desk.gate("final", decision="changes", note="Plus près", shots=[second["shot_id"]])
    r = await desk.call("GET", "/episodes/{id}/film-edit")
    assert r.status_code == 409  # a clip is being filmed again
    await desk.play()
    clips = (await desk.ok("GET", "/episodes/{id}/clips"))["clips"]
    [take] = [t for t in clips[1]["takes"] if t["status"] == "needs_review"]
    await desk.ok("POST", "/reviews", item_type="take", item_id=take["id"], verdict="accept")
    await desk.play()
    now = await table(desk)
    piece = now["edit"]["pieces"][1]
    assert (piece["take_id"], piece["volume"]) == (take["id"], 0.5)
    assert now["edit"]["titles"][0]["text"] == "Fin" and not now["changed"]
    assert [(t["number"], t["kept"]) for t in now["takes"]] == [(1, True), (1, False), (2, True)]

    # The one that was not kept can be shown all the same, and what cannot be is refused.
    edit = now["edit"]
    other = next(t for t in now["takes"] if t["number"] == 1 and not t["kept"])
    edit["pieces"][1] |= {
        "take_id": other["take_id"],
        "asset_id": other["asset"]["id"],
        "follow": False,
    }
    revision = await save(desk, edit, 0)
    assert (await table(desk))["edit"]["pieces"][1]["take_id"] == other["take_id"]
    gone = edit | {"pieces": [edit["pieces"][0] | {"asset_id": str(uuid.uuid4()), "follow": False}]}
    long = edit | {"pieces": [edit["pieces"][0] | {"frames": 24 * 3600}]}
    wrong = edit | {"pieces": [edit["pieces"][0] | {"kind": "image", "follow": False}]}
    for refused in (gone, long, wrong):
        r = await desk.call("PUT", "/episodes/{id}/film-edit", edit=refused, revision=revision)
        assert r.status_code == 422, r.text
    # Thrown away: the film of the episode is on the table again.
    left = await desk.ok("POST", "/episodes/{id}/film-edit/clear", revision=revision)
    assert (left["revision"], left["changed"]) == (0, False)
    assert left["edit"]["pieces"][1]["take_id"] == take["id"]
