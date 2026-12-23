"""M7-04, API side: the map of a universe's story, and what a proposal changes in the canon."""

from __future__ import annotations

from typing import Any

import pytest

from studio_core.db import models
from studio_core.ir import story_pos
from studio_core.ledger.changesets import ChangeSetService
from studio_core.ledger.events import (
    CapsuleVersionPublished,
    EventOp,
    FactDeclared,
    KnowledgeGained,
    OutfitChanged,
    ThreadOpened,
    ThreadPaidOff,
)
from studio_core.ledger.store import MAIN
from tests.integration.test_episode_compiler import Studio
from tests.integration.test_episode_compiler import studio as studio

pytestmark = pytest.mark.integration

LETTER = ThreadOpened(thread_id="letter", setup="Who wrote the letter?")


async def read(studio: Studio, path: str) -> dict[str, Any]:
    r = await studio.lab.api.get(path)
    assert r.status_code == 200, r.text
    found: dict[str, Any] = r.json()
    return found


async def test_the_map_shows_open_threads_who_is_there_and_the_capsule_versions(
    studio: Studio,
) -> None:
    await studio.apply(EventOp(story_pos=story_pos(12), event=LETTER))
    await studio.publish("mira", 2, 12, "new_front")
    episode = await studio.episode(14, [])
    async with studio.db.session() as s:  # what its script brings waits on its own branch
        closing = await ChangeSetService(s).propose(
            studio.universe_id,
            "ep-14",
            [
                EventOp(
                    story_pos=story_pos(14, 1),
                    event=ThreadPaidOff(thread_id="letter", payoff="Gus did."),
                )
            ],
            author_kind="human",
            author="t",
            summary="t",
        )
        assert closing.status == "applied", closing.validation

    story = await read(studio, f"/universes/{studio.universe_id}/story")
    columns = {e["number"]: e for e in story["episodes"]}
    assert list(columns) == [0, 1, 12, 14]
    assert (columns[14]["id"], columns[14]["published"]) == (str(episode), False)
    assert (columns[14]["events"], columns[14]["planned"]) == (0, 1)
    assert (columns[12]["id"], columns[12]["published"]) == (None, True)

    path = f"/universes/{studio.universe_id}/events?episode=14"
    assert columns[14]["branch"] == "ep-14"
    assert (await read(studio, path))["items"] == []  # nothing in the canon yet
    [event] = (await read(studio, f"{path}&branch=ep-14"))["items"]
    assert (event["type"], event["branch"]) == ("ThreadPaidOff", "ep-14")

    [thread] = story["threads"]
    assert (thread["setup"], thread["open"]) == ("Who wrote the letter?", True)
    assert (thread["opened"]["at"]["episode"], thread["opened"]["planned"]) == (12, False)
    assert (thread["closed"]["at"]["episode"], thread["closed"]["planned"]) == (14, True)

    rows = {r["entity"]["slug"]: r for r in story["rows"]}
    assert list(rows) == ["mira", "gus", "laundromat"]  # characters, creatures, places
    assert rows["mira"]["changes"] == {"12": 1}  # the bandage: a version is not a change
    assert [(v["version"], v["at"]["episode"]) for v in rows["mira"]["versions"]] == [
        (1, 0),
        (2, 12),
    ]
    assert rows["mira"]["entity"]["thumbnail_asset_id"]
    assert rows["gus"]["episodes"] == [1]


async def test_an_abandoned_episode_leaves_the_map(studio: Studio) -> None:
    episode = await studio.episode(14, [])
    async with studio.db.session() as s:
        row = await s.get_one(models.Episode, episode)
        row.status = "abandoned"
    story = await read(studio, f"/universes/{studio.universe_id}/story")
    assert [e["number"] for e in story["episodes"]] == [0, 1, 12]


async def test_a_proposal_is_read_beside_what_was_true_then_approved(studio: Studio) -> None:
    gus, mira = studio.refs["gus"].entity_id, studio.refs["mira"].entity_id
    await studio.apply(
        EventOp(
            story_pos=story_pos(2),
            event=FactDeclared(fact_id="dryer-7", statement="Dryer 7 is a door."),
        )
    )
    async with studio.db.session() as s:
        proposal = await ChangeSetService(s).propose(
            studio.universe_id,
            MAIN,
            [
                EventOp(
                    subject_id=gus,
                    story_pos=story_pos(5),
                    event=OutfitChanged(outfit_slug="uniform"),
                ),
                EventOp(
                    story_pos=story_pos(5),
                    event=KnowledgeGained(character_id=mira, fact_id="dryer-7"),
                ),
                EventOp(
                    subject_id=mira,
                    story_pos=story_pos(5),
                    event=CapsuleVersionPublished(
                        entity_id=mira, version=2, manifest_sha256="0" * 64
                    ),
                ),
            ],
            author_kind="agent",
            author="agent:showrunner",
            summary="t",
        )
        assert proposal.status == "awaiting_approval", proposal.validation

    async def shown() -> Any:
        found = await read(studio, f"/change-sets/{proposal.id}/diff")
        outfit, knows, capsule = found["changes"]
        assert (outfit["before"]["outfit_slug"], outfit["since"]["episode"]) == ("apron", 1)
        assert outfit["event"]["outfit_slug"] == "uniform"
        assert (knows["before"], knows["since"]) == (None, None)
        assert (capsule["before"]["version"], capsule["event"]["version"]) == (1, 2)
        assert found["facts"] == {"dryer-7": "Dryer 7 is a door."}
        assert {e["slug"] for e in found["entities"]} == {"mira", "gus"}
        return found["changes"]

    before = await shown()
    r = await studio.lab.api.post(f"/change-sets/{proposal.id}/approve", json={})
    assert (r.status_code, r.json()["status"]) == (200, "applied"), r.text
    assert await shown() == before  # an applied change keeps telling what it replaced

    story = await read(studio, f"/universes/{studio.universe_id}/story")
    mira_row = next(r for r in story["rows"] if r["entity"]["slug"] == "mira")
    assert [v["version"] for v in mira_row["versions"]] == [1, 2]
