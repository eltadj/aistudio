"""L1-09: the voice of a new character (docs/plan.md 17.7, step 11).

A voice design in the Lab gives three previews (fake audio back end): audio outputs that
name the voice they propose. Choosing one is the person's decision: it becomes an approved
reference of role voice, the voice chosen before is retired, the capsule checklist counts
it and the manifest names it. An agent may not choose (403).
"""

from __future__ import annotations

from typing import Any

import pytest

from studio_core.assets import ObjectStore
from studio_core.db.session import Database
from tests.conftest import make_token
from tests.integration.conftest import Lab
from tests.integration.test_lab_api import exploration, key, launch, run, universe
from tests.integration.test_lab_capsule import build, capsule
from tests.integration.test_lab_journey import outputs_of

pytestmark = pytest.mark.integration

AGENT = {"Authorization": f"Bearer {make_token(act={'sub': 'agent:art-director'})}"}
DESCRIPTION = "A warm, slightly husky baritone, calm and amused, mid-forties."
LINE = "Bonjour, je m'appelle Arthur."


def voice_spec(**changes: Any) -> dict[str, Any]:
    return {
        "media": "audio",
        "operator": "voice_design",
        "backend_id": "fake.audio",
        "prompt": DESCRIPTION,
        "params": {"text": LINE},
        "n_outputs": 3,
        **changes,
    }


async def previews(lab: Lab, db: Database, store: ObjectStore, eid: str) -> list[dict[str, Any]]:
    r = await launch(lab.api, eid, voice_spec())
    assert r.status_code == 202, r.text
    await run(lab, db, store, r.json()["id"])
    detail = (await lab.api.get(f"/generations/{r.json()['id']}")).json()
    assert detail["status"] == "completed", detail
    found: list[dict[str, Any]] = sorted(detail["outputs"], key=lambda o: o["index"])
    return found


async def choose(lab: Lab, xid: str, output_id: str, **headers: str) -> Any:
    return await lab.api.post(
        f"/explorations/{xid}/voice", json={"output_id": output_id}, headers={**key(), **headers}
    )


async def test_a_voice_design_gives_three_previews_that_name_their_voice(
    lab: Lab, db: Database, object_store: ObjectStore
) -> None:
    uid = await universe(lab.api)
    arthur = await exploration(lab.api, uid, title="Arthur")
    outputs = await previews(lab, db, object_store, arthur["id"])
    assert len(outputs) == 3
    for output in outputs:
        asset = output["asset"]
        assert (asset["kind"], asset["mime"]) == ("audio", "audio/wav")
        # The fake speaks 15 characters a second.
        assert asset["duration_ms"] == pytest.approx(len(LINE) / 15 * 1000, abs=50)
        assert asset["meta"]["voice"]["generated_voice_id"].startswith("fake")
    assert len({o["asset"]["meta"]["voice"]["generated_voice_id"] for o in outputs}) == 3


async def test_the_chosen_voice_enters_the_capsule_and_replaces_the_previous_one(
    lab: Lab, db: Database, object_store: ObjectStore
) -> None:
    uid = await universe(lab.api)
    arthur = await exploration(lab.api, uid, title="Arthur")
    eid = arthur["entity_id"]
    outputs = await previews(lab, db, object_store, arthur["id"])

    r = await choose(lab, arthur["id"], outputs[1]["id"])
    assert r.status_code == 200, r.text
    item = r.json()["capsule_item"]
    assert (item["role"], item["status"], item["is_anchor"]) == ("voice", "approved", False)
    assert item["source_output_id"] == outputs[1]["id"]
    assert item["asset"]["id"] == outputs[1]["asset"]["id"]
    assert r.json()["output"]["state"] == "kept"

    report = await build(lab, eid)
    voice = next(c for c in report["checks"] if c["key"] == "voice")
    assert (voice["covered"], voice["ok"]) == (1, True)
    assert report["manifest"]["voice_asset_id"] == outputs[1]["asset"]["id"]

    # Another preview: the first voice leaves the capsule; choosing it again changes nothing.
    r = await choose(lab, arthur["id"], outputs[2]["id"])
    assert r.status_code == 200, r.text
    third = r.json()["capsule_item"]
    again = await choose(lab, arthur["id"], outputs[2]["id"])
    assert again.status_code == 200, again.text
    assert again.json()["capsule_item"]["id"] == third["id"]
    voices = await capsule(lab, eid, role="voice", status=["approved", "retired"])
    assert sorted((v["source_output_id"], v["status"]) for v in voices) == sorted(
        [(outputs[1]["id"], "retired"), (outputs[2]["id"], "approved")]
    )


async def test_only_a_person_chooses_a_voice_and_only_an_audio_output_of_this_exploration(
    lab: Lab, db: Database, object_store: ObjectStore
) -> None:
    uid = await universe(lab.api)
    arthur = await exploration(lab.api, uid, title="Arthur")
    outputs = await previews(lab, db, object_store, arthur["id"])

    r = await choose(lab, arthur["id"], outputs[0]["id"], **AGENT)
    assert r.status_code == 403, r.text
    assert await capsule(lab, arthur["entity_id"], role="voice") == []

    [image] = await outputs_of(lab, db, object_store, arthur["id"], 1)
    r = await choose(lab, arthur["id"], image["id"])
    assert r.status_code == 422, r.text

    zoe = await exploration(lab.api, uid, title="Zoé")
    r = await choose(lab, zoe["id"], outputs[0]["id"])
    assert r.status_code == 404, r.text

    await lab.api.patch(f"/generation-outputs/{outputs[0]['id']}", json={"state": "rejected"})
    r = await choose(lab, arthur["id"], outputs[0]["id"])
    assert r.status_code == 422, r.text
