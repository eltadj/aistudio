"""L2-07: the voice studio (docs/plan.md, screen S10; ADR 0010).

Ready voices and designed ones say the same line to be compared; a dialogue is one generation
per line, in order, any of them said again alone; the voice heard is given to a character from
any exploration. Nothing is paid here: the fake back end speaks tones.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from sqlalchemy import select

from studio_core.assets import ObjectStore
from studio_core.db import models
from studio_core.db.session import Database
from tests.integration.conftest import Lab
from tests.integration.test_lab_api import exploration, key, run, universe
from tests.integration.test_lab_voice import LINE, choose, previews

pytestmark = pytest.mark.integration


def line(voice: dict[str, Any], text: str = LINE, speaker: str = "Voix", **more: Any) -> Any:
    return {"voice": voice, "text": text, "speaker": speaker, **more}


def ready(voice_id: str) -> dict[str, str]:
    return {"backend_id": "fake.audio", "voice_id": voice_id}


async def speak(lab: Lab, xid: str, kind: str, lines: list[Any], **body: Any) -> Any:
    return await lab.api.post(
        f"/explorations/{xid}/lines", json={"set": kind, "lines": lines, **body}, headers=key()
    )


async def heard(lab: Lab, db: Database, store: ObjectStore, launch: Any) -> list[Any]:
    """The lines of a launch once said, in its order."""
    done = []
    for generation in launch["generations"]:
        await run(lab, db, store, generation["id"])
        done.append((await lab.api.get(f"/generations/{generation['id']}")).json())
    assert [g["status"] for g in done] == ["completed"] * len(done)
    return done


async def test_the_ready_voices_can_be_filtered(lab: Lab) -> None:
    voices = (await lab.api.get("/voices")).json()
    assert len(voices) == 22 and {v["library"] for v in voices} == {"ElevenLabs"}
    # A library two models share is listed once, for the first one configured here.
    assert {v["backend_id"] for v in voices} == {"fake.audio"}
    george = next(v for v in voices if v["voice_id"] == "George")
    assert (george["gender"], george["age"]) == ("man", "adult") and george["tones"]


async def test_the_same_line_by_several_voices(
    lab: Lab, db: Database, object_store: ObjectStore
) -> None:
    uid = await universe(lab.api)
    arthur = await exploration(lab.api, uid, title="Arthur")
    outputs = await previews(lab, db, object_store, arthur["id"])
    designed = {"asset_id": outputs[0]["asset"]["id"]}
    lines = [
        line(ready("George"), speaker="George"),
        line(ready("Brian"), speaker="Brian"),
        line(designed, speaker="Voix 1"),
    ]
    estimate = await lab.api.post(
        f"/explorations/{arthur['id']}/lines/estimate", json={"set": "audition", "lines": lines}
    )
    assert estimate.status_code == 200, estimate.text
    assert len(estimate.json()["lines_usd"]) == 3 and estimate.json()["blocking"] is None

    r = await speak(lab, arthur["id"], "audition", lines)
    assert r.status_code == 202, r.text
    launch = r.json()
    sheets = [g["sheet"] for g in launch["generations"]]
    assert [s["cells"][0]["label"] for s in sheets] == ["George", "Brian", "Voix 1"]
    assert {s["set"] for s in sheets} == {"audition"}
    assert [s["voice"]["voice_id"] for s in sheets] == ["George", "Brian", None]
    assert sheets[2]["voice"]["asset_id"] == designed["asset_id"]
    assert {s["group_id"] for s in sheets} == {launch["group_id"]}
    assert lab.launcher.sheets[-1] == (
        uuid.UUID(launch["launch_id"]),
        [uuid.UUID(g["id"]) for g in launch["generations"]],
    )
    said = await heard(lab, db, object_store, launch)
    voices = [g["outputs"][0]["asset"]["meta"]["voice"] for g in said]
    assert [v.get("voice_id") for v in voices] == ["George", "Brian", None]
    # A designed voice speaks from its own clip: nothing depends on the provider's memory.
    assert voices[2]["clip_sha256"] == outputs[0]["asset"]["sha256"]
    assert {v["text"] for v in voices} == {LINE}
    assert len({g["outputs"][0]["asset"]["sha256"] for g in said}) == 3

    # The voice heard becomes theirs, and speaks again as the same ready voice.
    r = await choose(lab, arthur["id"], said[0]["outputs"][0]["id"])
    assert r.status_code == 200, r.text
    [mine] = (await lab.api.get(f"/universes/{uid}/voices")).json()
    assert (mine["name"], mine["speaks"]) == ("Arthur", True)
    r = await speak(
        lab, arthur["id"], "dialogue", [line({"asset_id": mine["asset"]["id"]}, "Bonsoir.")]
    )
    [again] = await heard(lab, db, object_store, r.json())
    assert again["outputs"][0]["asset"]["meta"]["voice"]["voice_id"] == "George"


async def test_a_dialogue_is_one_generation_per_line_and_one_can_be_said_again(
    lab: Lab, db: Database, object_store: ObjectStore
) -> None:
    uid = await universe(lab.api)
    studio = await exploration(lab.api, uid, kind="voice", title="Voix")
    texts = ["Vous fermez à quelle heure ?", "Jamais.", "Et ce soir ?"]
    speakers = ["Aria", "George", "Aria"]
    lines = [line(ready(s), t, s) for s, t in zip(speakers, texts, strict=True)]
    first = (await speak(lab, studio["id"], "dialogue", lines)).json()
    assert [g["sheet"]["rank"] for g in first["generations"]] == [0, 1, 2]
    assert [g["prompt"] for g in first["generations"]] == texts
    await heard(lab, db, object_store, first)

    again = await speak(
        lab,
        studio["id"],
        "dialogue",
        [line(ready("George"), "Jamais, voyons.", "George", index=1)],
        group_id=first["group_id"],
    )
    assert again.status_code == 202, again.text
    [redone] = again.json()["generations"]
    assert redone["sheet"]["group_id"] == first["group_id"]
    assert redone["sheet"]["sheet_id"] != first["launch_id"]
    assert (redone["sheet"]["rank"], redone["sheet"]["cells"][0]["key"]) == (1, "001")
    lost = await speak(lab, studio["id"], "dialogue", lines, group_id=str(uuid.uuid4()))
    assert lost.status_code == 404, lost.text


async def test_a_voice_exploration_gives_its_voice_to_a_character(
    lab: Lab, db: Database, object_store: ObjectStore
) -> None:
    uid = await universe(lab.api)
    arthur = await exploration(lab.api, uid, title="Arthur")
    studio = await exploration(lab.api, uid, kind="voice", title="Voix")
    r = await speak(lab, studio["id"], "audition", [line(ready("Bill"), speaker="Bill")])
    [said] = await heard(lab, db, object_store, r.json())
    output_id = said["outputs"][0]["id"]
    nobody = await choose(lab, studio["id"], output_id)
    assert nobody.status_code == 422 and "whose voice" in nobody.text
    url = f"/explorations/{studio['id']}/voice"
    stranger = {"output_id": output_id, "entity_id": str(uuid.uuid4())}
    assert (await lab.api.post(url, json=stranger, headers=key())).status_code == 404
    theirs = {"output_id": output_id, "entity_id": arthur["entity_id"]}
    r = await lab.api.post(url, json=theirs, headers=key())
    assert r.status_code == 200, r.text
    async with db.session() as s:
        item = await s.scalar(select(models.CapsuleItem).where(models.CapsuleItem.role == "voice"))
        assert item is not None and str(item.entity_id) == arthur["entity_id"]


async def test_lines_are_refused_when_they_cannot_be_said(
    lab: Lab, db: Database, object_store: ObjectStore
) -> None:
    uid = await universe(lab.api)
    studio = await exploration(lab.api, uid, kind="voice", title="Voix")
    george = ready("George")
    cases = [
        ("audition", [line(ready("Nobody"))], "not a voice of"),
        ("audition", [line(george) for _ in range(5)], "between 1 and 4"),
        ("dialogue", [line(george, "   ")], "characters"),
        ("dialogue", [line(george, index=1), line(george, index=1)], "same place"),
        ("dialogue", [line({"voice_id": "George"})], "name a voice"),
    ]
    for kind, lines, why in cases:
        r = await speak(lab, studio["id"], kind, lines)
        assert r.status_code == 422 and why in r.text, r.text
    async with db.session() as s:
        assert await s.scalar(select(models.Generation.id).limit(1)) is None
