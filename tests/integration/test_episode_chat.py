"""M5-06: the showrunner in Claude's panel beside an episode, with FakeLLM. A proposal changes
nothing until a person decides, and their word goes through the steps and gates of the episode."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any

import pytest
from sqlalchemy import select

from studio_core.db import models
from studio_core.providers.llm import LLMCall
from tests.integration.test_chat_api import events, text
from tests.integration.test_episode_compiler import studio as studio
from tests.integration.test_episodes_api import AGENT, Desk, key
from tests.integration.test_episodes_api import desk as desk
from tests.integration.test_scripts import LEARNS, answer, beat, line, script

pytestmark = pytest.mark.integration
Answer = Callable[[LLMCall], dict[str, Any]]


def told(**changes: Any) -> dict[str, Any]:
    return {**answer(), "redo": None, **changes}


async def talk(desk: Desk, message: str, *picked: dict[str, str], **more: Any) -> dict[str, Any]:
    """Sends a message in the panel of the episode and gives Claude's answer back."""
    r = await desk.api.post("/chat", json=body(desk, message, *picked, **more))
    assert r.status_code == 200, r.text
    said = events(r.text)
    assert [name for name, _ in said] == ["message", "status", "message", "done"], said
    found: dict[str, Any] = said[2][1]
    return found


def body(desk: Desk, message: str, *picked: dict[str, str], **more: Any) -> dict[str, Any]:
    return {
        "universe_id": str(desk.studio.universe_id),
        "workspace": "production",
        "episode_id": desk.id,
        "message": text(message),
        "selection": list(picked),
        **more,
    }


async def decide(desk: Desk, message: dict[str, Any], said: str, card: int = 0) -> Any:
    price = message["cards"][card].get("estimate") or {}
    return await desk.api.post(
        f"/chat/messages/{message['id']}/cards/{card}/decision",
        json={"decision": said, "confirm_usd": price.get("estimated_usd")},
        headers=key(),
    )


def says(desk: Desk, respond: Answer) -> list[LLMCall]:
    """The showrunner answers this way in the panel; the calls it received."""
    calls: list[LLMCall] = []

    def respond_and_keep(call: LLMCall) -> dict[str, Any] | None:
        if call.purpose != "production.talk":
            return None
        calls.append(call)
        return respond(call)

    desk.llm.responders.insert(0, respond_and_keep)
    return calls


ANOTHER = script(
    beat("Gus roule vers le bac.", "gus"),
    beat("Mira rit.", "gus", dialogue=[line("Encore toi, Gus !")], changes=LEARNS),
    title="Encore toi",
)


async def test_a_change_set_is_approved_from_the_chat(desk: Desk) -> None:
    await desk.open()
    calls = says(desk, lambda call: told(script=ANOTHER, reply="Mira le prend avec humour."))
    price = await desk.ok("POST", "/chat/estimate", **body(desk, "Écris-le, plus drôle"))
    assert price["estimated_usd"] > 0 and price["model"]
    assert any(c["scope"] == "episode" for c in price["caps"])

    said = await talk(desk, "Écris-le, plus drôle")
    [card] = said["cards"]
    assert (said["text"], card["kind"]) == ("Mira le prend avec humour.", "script")
    assert (card["decision"], card["stale"], card["before"]) == (None, False, None)
    assert [c["sign"] for c in card["changes"]] == ["added", "added"]
    assert [c["event"]["type"] for c in card["changes"]] == ["FactDeclared", "KnowledgeGained"]
    assert card["estimate"]["estimated_usd"] > 0  # approving draws the shot list
    assert "Écris-le, plus drôle" in calls[0].prompt and "Hand in a script only" in calls[0].prompt
    now = await desk.ok("GET", "/episodes/{id}")
    assert (now["status"], now["story"], now["change_set_id"]) == ("draft", None, None)
    assert now["budget"]["spent_usd"] > 0  # the conversation is on the episode's budget

    refused = await desk.api.post(
        f"/chat/messages/{said['id']}/cards/0/decision",
        json={"decision": "approve"},
        headers={**key(), **AGENT},
    )
    assert refused.status_code == 403

    r = await decide(desk, said, "approve")
    assert r.status_code == 202, r.text
    [card] = r.json()["cards"]
    assert (card["decision"], card["estimate"], card["stale"]) == ("approved", None, False)
    now = await desk.ok("GET", "/episodes/{id}")
    assert (now["status"], now["doing"], now["title"]) == ("blocking", "shots", "Encore toi")
    proposed = await desk.ok("GET", f"/change-sets/{now['change_set_id']}")
    assert (proposed["status"], proposed["branch"]) == ("applied", "ep-13")
    assert uuid.UUID(desk.id) in desk.studio.lab.launcher.episodes
    now = await desk.play()
    assert now["drawn"] is True and now["waits"] == "storyboard"

    again = await decide(desk, said, "refuse")
    assert again.status_code == 409
    kept = await desk.api.get(
        "/chat/messages",
        params={
            "universe_id": str(desk.studio.universe_id),
            "workspace": "production",
            "episode_id": desk.id,
        },
    )
    assert [m["role"] for m in kept.json()] == ["user", "assistant"]


async def test_a_proposal_shows_what_it_changes_and_is_put_under_review(desk: Desk) -> None:
    await desk.open()
    await desk.launch("script")
    now = await desk.play()
    before = now["story"]
    beats = [b for s in before["scenes"] for b in s["beats"]]

    def funnier(call: LLMCall) -> dict[str, Any]:
        assert beats[0]["beat_id"] in call.prompt  # it reads the script as it is
        kept = beat(beats[0]["summary"], "gus", id=beats[0]["beat_id"])
        return told(script=script(kept, title="Sans la chaussette"), reply="Plus court.")

    says(desk, funnier)
    said = await talk(desk, "Coupe la fin")
    [card] = said["cards"]
    assert card["before"] == before and card["story"]["title"] == "Sans la chaussette"
    assert {c["sign"] for c in card["changes"]} == {"removed"}
    r = await decide(desk, said, "use")
    assert r.status_code == 202, r.text
    now = await desk.ok("GET", "/episodes/{id}")
    assert (now["status"], now["title"]) == ("script_review", "Sans la chaussette")
    assert now["reply"] == "Plus court."

    # A proposal written from a script a person changed since would lose their words.
    late = await talk(desk, "Et le titre ?")
    story = {**now["story"], "title": "Mon titre"}
    await desk.ok("PUT", "/episodes/{id}/script", story=story)
    assert (await decide(desk, late, "use")).status_code == 409
    r = await decide(desk, late, "refuse")
    assert r.json()["cards"][0]["decision"] == "refused"
    assert (await desk.ok("GET", "/episodes/{id}"))["title"] == "Mon titre"


async def test_what_contradicts_the_canon_is_answered_with_two_ways_out(desk: Desk) -> None:
    await desk.open()
    ways = [
        {"label": "Un rêve", "intent": "Gus rêve qu’il vole."},
        {"label": "Au sol", "intent": "Gus regarde passer un oiseau."},
    ]
    says(
        desk,
        lambda call: told(
            conflict={"explanation": "Gus ne vole pas.", "options": ways}, reply="Impossible."
        ),
    )
    said = await talk(desk, "Fais voler Gus")
    [card] = said["cards"]
    assert (card["kind"], card["options"]) == ("conflict", ways)
    assert (await decide(desk, said, "approve")).status_code == 422


async def test_a_shot_on_screen_is_made_again_from_the_chat(desk: Desk) -> None:
    await desk.to_storyboard()
    await desk.launch("storyboard")
    await desk.play()
    shots = (await desk.ok("GET", "/episodes/{id}/storyboard"))["shots"]
    calls = says(
        desk,
        lambda call: told(
            redo={"step": "storyboard", "shots": [2], "note": "de nuit, lumière froide"},
            reply="Je propose de refaire le plan 2 de nuit.",
        ),
    )
    said = await talk(desk, "Celui-ci de nuit", {"kind": "shot", "id": shots[1]["id"]})
    [call] = calls
    assert "On the creator's screen now: shot 2, its image attached" in call.prompt
    assert len(call.images) == 1 and "step is one of shots, storyboard" in call.system
    [card] = said["cards"]
    assert (card["kind"], card["step"], card["note"]) == (
        "redo",
        "storyboard",
        "de nuit, lumière froide",
    )
    assert card["shots"] == [{"id": shots[1]["id"], "number": 2}]
    async with desk.studio.db.session() as s:
        g = models.Generation
        made = select(g.id).where(g.shot_id == uuid.UUID(shots[1]["id"]), g.media == "image")
        assert len(list(await s.scalars(made))) == 1
    r = await decide(desk, said, "approve")
    assert r.status_code == 202, r.text
    now = await desk.ok("GET", "/episodes/{id}")
    assert now["doing"] == "storyboard"
    await desk.play()
    after = (await desk.ok("GET", "/episodes/{id}/storyboard"))["shots"]
    assert [len(x["versions"]) for x in after] == [1, 2]
    async with desk.studio.db.session() as s:
        last = await s.scalar(
            select(g).where(g.shot_id == uuid.UUID(shots[1]["id"])).order_by(g.created_at.desc())
        )
    assert last is not None and "de nuit, lumière froide" in last.spec["prompt"]


async def test_claude_corrects_what_cannot_be_made_again(desk: Desk) -> None:
    await desk.open()
    replies = iter(
        [
            told(redo={"step": "clips", "shots": [1], "note": "plus lent"}),
            told(reply="Il n’y a pas encore de plan à refaire."),
        ]
    )
    calls = says(desk, lambda call: next(replies))
    said = await talk(desk, "Refais le clip")
    assert said["cards"] == [] and "what can be made again now: nothing" in calls[1].prompt
    nowhere = await desk.api.post("/chat", json={**body(desk, "Bonjour"), "episode_id": None})
    assert nowhere.status_code == 422
