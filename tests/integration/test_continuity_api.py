"""ST-44, API side: nothing is drawn before the continuity sheet, and before a person has settled
what it says is missing."""

from __future__ import annotations

import struct
import zlib
from typing import Any

import pytest

from scripts.fake_showrunner import judge_clip, lower_story, write_continuity
from studio_core.production.looking import pictures
from tests.conftest import make_token
from tests.integration.test_episode_compiler import studio as studio
from tests.integration.test_episodes_api import Desk
from tests.integration.test_episodes_api import desk as desk

pytestmark = pytest.mark.integration
SIZES = [(1600, 900), (640, 360)]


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


def picture(width: int, height: int) -> bytes:
    """A PNG as large as the ones the image models make."""
    row = b"\x00" + bytes(i % 251 for i in range(3 * width))

    def chunk(kind: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(kind + data)
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", crc)

    head = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    body = zlib.compress(row * height)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IDAT", body) + chunk(b"IEND", b"")


async def test_claude_sees_every_image_whatever_its_size(desk: Desk) -> None:
    """A large PNG was left out without a word (ST-46)."""
    async with desk.deps.db.session() as s:
        assets = desk.deps.assets(s)
        ids = [(await assets.put(picture(*size), mime="image/png")).asset.id for size in SIZES]
    seen = await pictures(desk.deps, ids, side_px=768)
    assert [seen[i].media_type for i in ids] == ["image/jpeg", "image/png"]
    assert len(seen[ids[0]].data) > 1000 and seen[ids[0]].data[:2] == b"\xff\xd8"


# ------------------------------------------------------------------ the storyboard (ST-46)
def barefoot(call: Any) -> dict[str, Any] | None:
    """The second shot shows bare feet: the fake of the comparison sees it."""
    if call.purpose != "production.lower_story":
        return None
    made = lower_story(call)
    made["shots"][1]["description"] += " Mira est pieds nus."
    return made


async def test_images_that_contradict_each_other_stop_the_clips(desk: Desk) -> None:
    desk.llm.responders.insert(0, barefoot)
    await desk.to_storyboard()
    price = await desk.ok("POST", "/episodes/{id}/steps/storyboard/estimate")
    assert 0 < price["check_usd"] < price["estimated_usd"] <= price["max_usd"]
    assert (await desk.ok("GET", "/episodes/{id}/continuity"))["board"] == "none"
    await desk.launch("storyboard")
    now = await desk.play()
    assert (now["waits"], now["doing"], now["status"]) == (
        "contradictions",
        None,
        "animatic_review",
    )
    [asked] = desk.llm.calls_for("production.check_board")
    assert [i.label for i in asked.images][-2:] == ["shot ep13.sh01", "shot ep13.sh02"]

    found = await desk.ok("GET", "/episodes/{id}/continuity")
    [item] = [n for n in found["notes"] if n["source"] == "board"]
    assert found["board"] == "done" and item["blocking"] and not found["waits"]
    assert item["note"]["redo"] == "ep13.sh02" and "pieds nus" in item["note"]["said"]
    refused = await desk.call("POST", "/episodes/{id}/gates/animatic", decision="approve")
    assert refused.status_code == 409 and "se contredisent" in refused.text
    [waiting] = (await desk.ok("GET", "/review-queue"))["items"]
    assert (waiting["kind"], waiting["gate"]) == ("gate", "animatic")

    # The image that is wrong, again, with what is said of it: the others stay.
    before = await desk.ok("GET", "/episodes/{id}/storyboard")
    price = await desk.ok("POST", "/episodes/{id}/steps/storyboard/estimate", mend=True)
    assert (price["images"], price["lines"]) == (1, 0) and price["check_usd"] > 0
    await desk.launch("storyboard", mend=True)
    now = await desk.play()
    assert now["waits"] == "animatic_gate"
    after = await desk.ok("GET", "/episodes/{id}/storyboard")
    images = [[s["image"]["id"] for s in board["shots"]] for board in (before, after)]
    assert images[0][0] == images[1][0] and images[0][1] != images[1][1]
    [_, again] = desk.llm.calls_for("production.check_board")
    assert "no longer after the same shot: ep13.sh02." in again.prompt
    assert again.max_tokens < asked.max_tokens
    nothing = await desk.call("POST", "/episodes/{id}/steps/storyboard/estimate", mend=True)
    assert nothing.status_code == 409
    await desk.gate("animatic")
    assert (await desk.ok("GET", "/episodes/{id}"))["waits"] == "clips"


async def test_a_person_says_it_is_meant_to_be_so(desk: Desk) -> None:
    desk.llm.responders.insert(0, barefoot)
    await desk.to_storyboard()
    await desk.launch("storyboard")
    await desk.play()
    [item] = [
        n
        for n in (await desk.ok("GET", "/episodes/{id}/continuity"))["notes"]
        if n["source"] == "board"
    ]
    await desk.ok(
        "PUT", f"/episodes/{{id}}/continuity/notes/{item['note']['note_id']}", intended=True
    )
    assert (await desk.ok("GET", "/episodes/{id}"))["waits"] == "animatic_gate"
    # Another image is compared, and Claude is told what is meant to be so.
    shots = (await desk.ok("GET", "/episodes/{id}/storyboard"))["shots"]
    await desk.launch("storyboard", shots=[shots[0]["id"]], note="de plus près")
    assert (await desk.play())["waits"] == "animatic_gate"
    [_, again] = desk.llm.calls_for("production.check_board")
    assert "meant to be so" in again.prompt and "pieds nus" in again.prompt


async def test_a_comparison_that_fails_holds_nobody_but_the_agents(desk: Desk) -> None:
    wrong = [True]
    desk.llm.responders.insert(
        0,
        lambda call: (
            {"shots": [], "problems": []}
            if wrong[0] and call.purpose == "production.check_board"
            else None
        ),
    )
    await desk.to_storyboard()
    await desk.launch("storyboard")
    now = await desk.play()
    assert (now["waits"], now["problem"]["step"]) == ("board_check", "board_check")
    assert (await desk.ok("GET", "/episodes/{id}/continuity"))["board"] == "due"
    assert now["status"] == "animatic_review"  # a person may watch it, and go on without

    wrong[0] = False
    price = await desk.ok("POST", "/episodes/{id}/steps/board_check/estimate")
    assert price["images"] == 0 and price["model"] == "claude-opus-5-5"
    await desk.launch("board_check")
    assert (await desk.ok("GET", "/episodes/{id}"))["doing"] == "board_check"
    now = await desk.play()
    assert (now["waits"], now["problem"]) == ("animatic_gate", None)
    again = await desk.call("POST", "/episodes/{id}/steps/board_check", confirm_usd=9)
    assert again.status_code == 409  # these images were compared already


async def test_an_episode_without_a_sheet_is_as_before(desk: Desk) -> None:
    answers(desk, lambda call: {**write_continuity(call), "shots": []})
    await desk.to_storyboard()
    await desk.ok("DELETE", "/episodes/{id}/continuity")
    price = await desk.ok("POST", "/episodes/{id}/steps/storyboard/estimate")
    assert price["check_usd"] == 0
    await desk.launch("storyboard")
    assert (await desk.play())["waits"] == "animatic_gate"
    assert desk.llm.calls_for("production.check_board") == []


async def test_a_clip_is_checked_against_its_sheet_and_its_neighbours(desk: Desk) -> None:
    """ST-47: the clothes, the hands and the furniture of the sheet, and the shots around it."""

    def seen(depth: int, question: str) -> tuple[str, str, list[int]] | None:
        if question.startswith("Shot 1") and "next to picture" in question:
            return ("Les machines sont passées à droite.", "The machines are on the left.", [1])
        return None

    desk.llm.on(purpose="production.judge_clip", respond=lambda call: judge_clip(call, seen))
    await desk.to_clips()
    await desk.launch("clips")
    await desk.play()
    calls = desk.llm.calls_for("production.judge_clip")
    asked = " ".join(c.prompt for c in calls)
    assert "shoes: white trainers" in asked and "same hair and same jewellery" in asked
    assert "does the gesture go in this order: they turn their head" in asked
    labels = [i.label for c in calls for i in c.images if i.label]
    assert any("just after this clip" in x for x in labels)
    assert any("just before this clip" in x for x in labels)

    clips = (await desk.ok("GET", "/episodes/{id}/clips"))["clips"]
    found = [d for c in clips for t in c["takes"] for d in t["defects"]]
    assert {d["code"] for d in found} == {"CONTINUITY_BREAK"} and len(found) == len(clips)
    assert found[0]["description"] == "Les machines sont passées à droite."
