"""ST-48: the finished film watched as a whole before it is published."""

from __future__ import annotations

from typing import Any

import pytest

from scripts.fake_showrunner import check_film, lower_story, write_continuity
from tests.integration.conftest import lab as lab
from tests.integration.test_episode_compiler import studio as studio
from tests.integration.test_episodes_api import Desk
from tests.integration.test_episodes_api import desk as desk
from tests.integration.test_montage import to_final

pytestmark = pytest.mark.integration


def reversed_room(call: Any) -> dict[str, Any] | None:
    """In the second shot the door has changed side: the fake of the film check sees it."""
    if call.purpose != "production.lower_story":
        return None
    made = lower_story(call)
    made["shots"][1]["description"] += " La porte est du mauvais côté."
    return made


async def keep(desk: Desk) -> dict[str, Any]:
    """Every take to look at is kept."""
    for clip in (await desk.ok("GET", "/episodes/{id}/clips"))["clips"]:
        for take in clip["takes"]:
            if take["status"] == "needs_review":
                await desk.ok(
                    "POST", "/reviews", item_type="take", item_id=take["id"], verdict="accept"
                )
    return await desk.play()


async def film_notes(desk: Desk) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    found = await desk.ok("GET", "/episodes/{id}/continuity")
    return found, [n for n in found["notes"] if n["source"] == "film"]


async def test_a_film_that_contradicts_itself_is_not_published(desk: Desk) -> None:
    desk.llm.responders.insert(0, reversed_room)
    await desk.to_clips()
    price = await desk.launch("clips")
    assert 0 < price["check_usd"] < price["estimated_usd"]
    await desk.play()
    assert (await desk.ok("GET", "/episodes/{id}/continuity"))["film"] == "none"
    now = await keep(desk)
    assert (now["status"], now["waits"], now["doing"]) == ("final_review", "film_notes", None)

    # Every shot is looked at, from its first image to its last, in the order of the film.
    [asked] = desk.llm.calls_for("production.check_film")
    labels = [i.label for i in asked.images if i.label.startswith("image ")]
    assert [x.split(":")[0] for x in labels] == [f"image {n + 1}" for n in range(len(labels))]
    shots = [x.split("shot ")[1].split(",")[0] for x in labels]
    assert sorted(shots) == shots and all(shots.count(s) >= 3 for s in ("ep13.sh01", "ep13.sh02"))
    assert "What was measured of its sound" in asked.prompt
    assert 'mira says: "Ma chaussette !"' in asked.prompt

    found, notes = await film_notes(desk)
    [item] = [n for n in notes if n["blocking"]]
    assert found["film"] == "done" and "Mira" in found["viewer"]
    cuts = (await desk.ok("GET", "/episodes/{id}/montage"))["cuts"]
    assert item["note"]["redo"] == "ep13.sh02"
    assert item["note"]["at_s"] == pytest.approx(cuts[1]["start_s"], abs=0.2)
    refused = await desk.call("POST", "/episodes/{id}/gates/final", decision="approve")
    assert refused.status_code == 409 and "se contredit" in refused.text
    [waiting] = (await desk.ok("GET", "/review-queue"))["items"]
    assert (waiting["kind"], waiting["gate"]) == ("gate", "final")

    # The shot that is wrong is filmed again with what is said of it, then watched again.
    await desk.gate(
        "final", decision="changes", note=item["note"]["fix"], shots=[cuts[1]["shot_id"]]
    )
    assert (await desk.play())["waits"] == "takes"
    now = await keep(desk)
    assert now["waits"] == "final_gate"
    [_, again] = desk.llm.calls_for("production.check_film")
    assert "no longer after the same shot: ep13.sh02." in again.prompt
    assert again.max_tokens < asked.max_tokens
    await desk.gate("final")
    assert (await desk.play())["status"] == "published"


async def test_what_is_meant_to_be_so_lets_the_film_go(desk: Desk) -> None:
    desk.llm.responders.insert(0, reversed_room)
    now = await to_final(desk)
    assert now["waits"] == "film_notes"
    _, notes = await film_notes(desk)
    [item] = [n for n in notes if n["blocking"]]
    await desk.ok(
        "PUT", f"/episodes/{{id}}/continuity/notes/{item['note']['note_id']}", intended=True
    )
    assert (await desk.ok("GET", "/episodes/{id}"))["waits"] == "final_gate"
    await desk.gate("final")


async def test_a_film_nobody_could_watch_waits_for_a_person(desk: Desk) -> None:
    wrong = [True]
    desk.llm.responders.insert(
        0,
        lambda call: (
            {**check_film(call), "shots": []}
            if wrong[0] and call.purpose == "production.check_film"
            else None
        ),
    )
    now = await to_final(desk)
    assert (now["waits"], now["problem"]["step"]) == ("film_check", "film_check")
    assert (await desk.ok("GET", "/episodes/{id}/continuity"))["film"] == "due"
    wrong[0] = False
    price = await desk.launch("film_check")
    assert price["clips"] == 0 and price["model"] == "claude-opus-5-5"
    assert (await desk.ok("GET", "/episodes/{id}"))["doing"] == "film_check"
    refused = await desk.call("POST", "/episodes/{id}/gates/final", decision="approve")
    assert refused.status_code == 409 and "regarde encore" in refused.text
    now = await desk.play()
    assert (now["waits"], now["problem"]) == ("final_gate", None)
    again = await desk.call("POST", "/episodes/{id}/steps/film_check", confirm_usd=9)
    assert again.status_code == 409  # watched already


async def test_an_older_episode_is_watched_when_a_person_asks(desk: Desk) -> None:
    desk.llm.responders.insert(0, reversed_room)
    desk.llm.responders.insert(
        0,
        lambda call: (
            {**write_continuity(call), "shots": []}
            if call.purpose == "production.write_continuity"
            else None
        ),
    )
    await desk.to_storyboard()
    await desk.ok("DELETE", "/episodes/{id}/continuity")
    await desk.launch("storyboard")
    await desk.play()
    await desk.gate("animatic")
    await desk.play()
    price = await desk.launch("clips")
    assert price["check_usd"] == 0
    await desk.play()
    now = await keep(desk)
    assert now["waits"] == "final_gate" and desk.llm.calls_for("production.check_film") == []
    assert (await film_notes(desk))[0]["film"] == "due"

    await desk.launch("film_check")
    now = await desk.play()
    [asked] = desk.llm.calls_for("production.check_film")
    assert "as the sheet says it" not in asked.prompt
    found, notes = await film_notes(desk)
    assert now["waits"] == "film_notes" and found["film"] == "done"
    assert [n["note"]["topic"] for n in notes if n["blocking"]] == ["room"]


async def test_a_published_film_is_watched_and_stays_as_it_is(desk: Desk) -> None:
    """ST-49: an episode made before these checks is the exam of the studio."""
    desk.llm.responders.insert(0, reversed_room)
    desk.llm.responders.insert(
        0,
        lambda call: (
            {**write_continuity(call), "shots": []}
            if call.purpose == "production.write_continuity"
            else None
        ),
    )
    await desk.to_storyboard()
    await desk.ok("DELETE", "/episodes/{id}/continuity")
    await desk.launch("storyboard")
    await desk.play()
    await desk.gate("animatic")
    await desk.launch("clips")
    await desk.play()
    await keep(desk)
    await desk.gate("final")
    before = await desk.play()
    files = (await desk.ok("GET", "/episodes/{id}/montage"))["files"]
    assert files and (before["status"], before["waits"]) == ("published", None)
    assert (await film_notes(desk))[0]["film"] == "due"
    # Everything else is over.
    refused = await desk.call("POST", "/episodes/{id}/steps/clips/estimate")
    assert refused.status_code == 409 and "terminé" in refused.text

    price = await desk.launch("film_check")
    assert price["estimated_usd"] > 0
    now = await desk.play()
    found, notes = await film_notes(desk)
    assert (now["status"], now["doing"], now["waits"]) == ("published", None, None)
    assert found["film"] == "done" and any(n["blocking"] for n in notes)
    after = (await desk.ok("GET", "/episodes/{id}/montage"))["files"]
    assert [f["key"] for f in after] == [f["key"] for f in files]
    again = await desk.call("POST", "/episodes/{id}/gates/final", decision="approve")
    assert again.status_code == 409
