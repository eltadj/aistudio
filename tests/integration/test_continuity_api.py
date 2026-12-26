"""ST-44, API side: nothing is drawn before the continuity sheet, and before a person has settled
what it says is missing."""

from __future__ import annotations

from typing import Any

import pytest

from scripts.fake_showrunner import write_continuity
from tests.conftest import make_token
from tests.integration.test_episode_compiler import studio as studio
from tests.integration.test_episodes_api import Desk
from tests.integration.test_episodes_api import desk as desk

pytestmark = pytest.mark.integration


def undressed(call: Any) -> dict[str, Any]:
    """Mira is in a nightgown nobody has drawn."""
    made = write_continuity(call)
    for look in made["looks"]:
        if look["who"] == "mira":
            look |= {"outfit": "missing", "name": "Chemise de nuit", "clothes": "a white nightgown"}
    return made


def answers(desk: Desk, respond: Any) -> None:
    desk.llm.responders.insert(
        0, lambda call: respond(call) if call.purpose == "production.write_continuity" else None
    )


async def test_the_sheet_comes_with_the_shots_and_is_in_their_price(desk: Desk) -> None:
    await desk.open()
    await desk.launch("script")
    await desk.play()
    alone = await desk.ok("GET", "/episodes/{id}/continuity")
    assert (alone["sheet"], alone["wanted"], alone["notes"]) == (None, False, [])
    price = await desk.ok("POST", "/episodes/{id}/steps/shots/estimate")
    await desk.gate("script")
    now = await desk.play()
    assert (now["waits"], now["doing"]) == ("storyboard", None)

    found = await desk.ok("GET", "/episodes/{id}/continuity")
    looks = {k["entity"]["slug"]: k for k in found["sheet"]["looks"]}
    assert set(looks) == {"mira", "gus"} and not found["waits"]
    assert [s["shot_id"] for s in found["sheet"]["shots"]] == ["ep13.sh01", "ep13.sh02"]
    assert {p["slug"]: p["outfits"] for p in found["people"]} == {"mira": [], "gus": []}
    [asked] = desk.llm.calls_for("production.write_continuity")
    # The official images were read with it, and its price was in the one of the shots.
    [listed] = desk.llm.calls_for("production.lower_story")
    assert price["estimated_usd"] > 0.3 and asked.model != listed.model


async def test_clothes_without_an_image_stop_the_storyboard(desk: Desk) -> None:
    answers(desk, undressed)
    await desk.to_storyboard()
    now = await desk.ok("GET", "/episodes/{id}")
    assert (now["waits"], now["doing"]) == ("continuity", None)
    refused = await desk.call("POST", "/episodes/{id}/steps/storyboard", confirm_usd=9)
    assert refused.status_code == 409 and "fiche de continuité" in refused.text

    found = await desk.ok("GET", "/episodes/{id}/continuity")
    [item] = found["notes"]
    assert found["waits"] and item["blocking"] and not item["intended"]
    assert item["note"]["shots"] == ["ep13.sh02"] and "Chemise de nuit" in item["note"]["said"]
    path = f"/episodes/{{id}}/continuity/notes/{item['note']['note_id']}"
    agent = {"Authorization": f"Bearer {make_token(act={'sub': 'agent:showrunner'})}"}
    url = path.format(id=desk.id)
    assert (await desk.api.put(url, json={"intended": True}, headers=agent)).status_code == 403
    assert (
        await desk.call("PUT", "/episodes/{id}/continuity/notes/x", intended=True)
    ).status_code == 404

    # « Dessiner d’après les mots » : the answer is kept, and can be taken back.
    done = await desk.ok("PUT", path, intended=True)
    assert not done["waits"] and done["notes"][0]["intended"]
    assert (await desk.ok("GET", "/episodes/{id}"))["waits"] == "storyboard"
    assert (await desk.ok("PUT", path, intended=False))["waits"]

    # Or her usual clothes, after all: nothing is missing any more.
    [mira] = [k for k in found["sheet"]["looks"] if not k["pictured"]]
    wrong = {"looks": [{"look_id": mira["look_id"], "outfit": "ball-gown"}]}
    assert (await desk.call("PATCH", "/episodes/{id}/continuity", **wrong)).status_code == 422
    done = await desk.ok(
        "PATCH",
        "/episodes/{id}/continuity",
        looks=[{"look_id": mira["look_id"], "outfit": "usual", "clothes": "a  yellow raincoat"}],
        shots=[{"shot_id": "ep13.sh02", "light": "dawn, from the window"}],
    )
    [look] = [k for k in done["sheet"]["looks"] if k["look_id"] == mira["look_id"]]
    assert look["pictured"] and look["clothes"] == "a yellow raincoat" and done["notes"] == []
    assert done["sheet"]["shots"][1]["light"] == "dawn, from the window"
    assert (await desk.play())["waits"] == "storyboard"


async def test_a_sheet_that_fails_is_asked_again_or_done_without(desk: Desk) -> None:
    wrong = [True]

    def once(call: Any) -> dict[str, Any]:
        made = write_continuity(call)
        if wrong[0]:
            made["shots"] = made["shots"][:1]
        return made

    answers(desk, once)
    await desk.to_storyboard()
    now = await desk.ok("GET", "/episodes/{id}")
    assert now["waits"] == "continuity" and now["problem"]["step"] == "continuity"
    wrong[0] = False
    await desk.ok("POST", "/episodes/{id}/retry")
    now = await desk.play()
    assert (now["waits"], now["problem"]) == ("storyboard", None)
    # There is one: nothing to do without.
    assert (await desk.call("DELETE", "/episodes/{id}/continuity")).status_code == 409


async def test_a_person_goes_on_without_a_sheet(desk: Desk) -> None:
    answers(desk, lambda call: {**write_continuity(call), "shots": []})
    await desk.to_storyboard()
    done = await desk.ok("DELETE", "/episodes/{id}/continuity")
    assert (done["wanted"], done["sheet"], done["waits"]) == (False, None, False)
    now = await desk.ok("GET", "/episodes/{id}")
    assert (now["waits"], now["problem"]) == ("storyboard", None)
    # And may ask for it later.
    await desk.launch("continuity")
    assert (await desk.ok("GET", "/episodes/{id}"))["doing"] == "continuity"


async def test_the_sheet_is_written_again_with_the_words_of_the_creator(desk: Desk) -> None:
    await desk.to_storyboard()
    assert (
        await desk.call("POST", "/episodes/{id}/steps/continuity", confirm_usd=9)
    ).status_code == 422
    await desk.launch("continuity", note="une broche à gauche")
    now = await desk.play()
    assert now["waits"] == "storyboard"
    found = await desk.ok("GET", "/episodes/{id}/continuity")
    assert "une broche à gauche" in found["sheet"]["looks"][0]["clothes"]
    first, second = desk.llm.calls_for("production.write_continuity")
    assert "They ask: une broche à gauche" in second.prompt and "They ask" not in first.prompt


async def test_a_shot_changed_by_hand_leaves_its_line_of_the_sheet(desk: Desk) -> None:
    await desk.to_storyboard()
    board = await desk.ok("GET", "/episodes/{id}/storyboard")
    path = f"/shots/{board['shots'][1]['id']}"
    await desk.ok("PATCH", path, description="Mira sits on the floor.")
    lines = (await desk.ok("GET", "/episodes/{id}/continuity"))["sheet"]["shots"]
    assert lines[0]["action"] and not lines[1]["action"] and lines[1]["behind"]
    await desk.ok("PATCH", path, framing="wide")
    lines = (await desk.ok("GET", "/episodes/{id}/continuity"))["sheet"]["shots"]
    assert lines[0]["behind"] and not lines[1]["behind"] and lines[1]["light"]
