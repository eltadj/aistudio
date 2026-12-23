"""M5-04: a script written by the showrunner is under review, with what it changes in the canon
proposed on the branch of its episode. Acceptance: a scripted conversation (FakeLLM) gives a
valid StoryIR and a change set."""

from __future__ import annotations

import copy
import uuid
from typing import Any

import pytest
from sqlalchemy import select

from services.worker.main import studio_deps
from studio_core.db import models
from studio_core.deps import StudioDeps
from studio_core.errors import InvalidInput, InvalidStateTransition
from studio_core.ir.story import StoryIR
from studio_core.ledger.events import EntityCreated, EventOp, KnowledgeGained, ThreadOpened
from studio_core.ledger.projections import Projector, WorldState
from studio_core.ledger.store import MAIN, EventStore
from studio_core.production.script import ScriptService, episode_row, story_of
from studio_core.production.state import BuildState
from studio_core.providers.fake import FakeLLM
from tests.conftest import make_settings
from tests.integration.test_episode_compiler import Studio
from tests.integration.test_episode_compiler import studio as studio

pytestmark = pytest.mark.integration
RULE = {
    "id": "gus-cannot-climb",
    "kind": "forbidden_action",
    "subject": "creature:gus",
    "actions": ["climb"],
    "severity": "blocker",
}


def line(text: str, speaker: str = "mira", **more: Any) -> dict[str, Any]:
    return {"id": None, "speaker": speaker, "delivery": "", "text": text, **more}


def beat(summary: str, *cast: str, **more: Any) -> dict[str, Any]:
    base = {
        "id": None,
        "purpose": "hook",
        "summary": summary,
        "cast": list(cast),
        "dialogue": [],
        "changes": [],
    }
    return {**base, **more}


def script(*beats: dict[str, Any], title: str = "L’écharpe") -> dict[str, Any]:
    return {
        "title": title,
        "logline": "Gus retrouve la chaussette.",
        "scenes": [
            {
                "location": "laundromat",
                "time_of_day": "night",
                "weather": "",
                "beats": list(beats),
            }
        ],
    }


LEARNS = [
    {"type": "fact", "fact_id": "sock-found", "statement": "La chaussette est retrouvée."},
    {"type": "learns", "who": "mira", "fact_id": "sock-found"},
]
FIRST = script(
    beat("Gus roule vers le bac.", "gus"),
    beat(
        "Mira reconnaît sa chaussette.", "gus", dialogue=[line("Ma chaussette !")], changes=LEARNS
    ),
)


def answer(**changes: Any) -> dict[str, Any]:
    return {"look_ups": [], "conflict": None, "script": None, "reply": "Voilà.", **changes}


def deps_for(studio: Studio, url: str, *said: dict[str, Any]) -> tuple[StudioDeps, FakeLLM]:
    waiting = iter(said)
    llm = FakeLLM(usd_per_1k_tokens=0.01)
    llm.on(purpose="production.write_story", respond=lambda call: next(waiting))
    llm.on(
        purpose="lint.forbidden_action",
        respond=lambda call: {
            "violated": "grimpe" in call.prompt,
            "evidence": "grimpe" if "grimpe" in call.prompt else "",
            "confidence": 0.95,
        },
    )
    return studio_deps(make_settings(url), studio.db, studio.store, llm=llm), llm


async def with_rule(studio: Studio) -> None:
    async with studio.db.session() as s:
        universe = await s.get_one(models.Universe, studio.universe_id)
        universe.config = {**universe.config, "rules": [RULE]}


async def write(scripts: ScriptService, episode_id: uuid.UUID, **asked: Any) -> uuid.UUID | None:
    written = await scripts.write(episode_id, **asked)
    assert written.story is not None
    async with scripts.deps.db.session() as s:
        proposed = await scripts.record(
            s, episode_id, written.story, author="agent:showrunner", findings=written.findings
        )
        return None if proposed is None else proposed.id


async def approve(scripts: ScriptService, episode_id: uuid.UUID) -> None:
    async with scripts.deps.db.session() as s:
        row = await episode_row(s, episode_id, lock=True)
        await scripts.approve(s, row, reviewer="creator@example.com")
        row.episode.status = "blocking"


async def world(studio: Studio, branch: str = "ep-14") -> WorldState:
    async with studio.db.session() as s:
        return await Projector(s).world(studio.universe_id, branch=branch)


async def changes_of(studio: Studio, change_set_id: uuid.UUID | None) -> models.ChangeSet:
    assert change_set_id is not None
    async with studio.db.session() as s:
        return await s.get_one(models.ChangeSet, change_set_id)


async def test_a_conversation_gives_a_script_and_its_change_set(
    studio: Studio, migrated_url: str
) -> None:
    await with_rule(studio)
    episode_id = await studio.episode(14, [])
    climbing = copy.deepcopy(FIRST)
    climbing["scenes"][0]["beats"][0]["summary"] = "Gus grimpe sur le séchoir."
    deps, llm = deps_for(
        studio,
        migrated_url,
        answer(look_ups=[{"tool": "get_entity_state", "argument": "mira"}], reply=""),
        answer(script=climbing),
        answer(script=FIRST),
    )
    async with studio.db.session() as s:  # a new episode: no script yet
        (await s.get_one(models.Episode, episode_id)).story_ir = None
    scripts = deps.scripts()
    async with studio.db.session() as s:
        assert await scripts.missing(s, studio.universe_id) == []
        assert (await scripts.estimate(s, episode_id)).usd > 0
    proposed = await changes_of(studio, await write(scripts, episode_id))

    assert "bandage on the left hand" in llm.calls_for("production.write_story")[1].prompt
    third = llm.calls_for("production.write_story")[2].prompt
    assert "gus-cannot-climb (blocker)" in third
    assert (proposed.status, proposed.branch, proposed.author) == (
        "approved",
        "ep-14",
        "agent:showrunner",
    )
    assert [op["event"]["type"] for op in proposed.ops] == ["FactDeclared", "KnowledgeGained"]
    async with studio.db.session() as s:
        episode = await s.get_one(models.Episode, episode_id)
        story = story_of(episode)
        rows = list(
            await s.scalars(
                select(models.CostLedgerEntry).where(
                    models.CostLedgerEntry.episode_id == episode_id
                )
            )
        )
    assert story is not None and story.title == episode.title == "L’écharpe"
    assert (episode.status, BuildState.read(episode).findings) == ("script_review", [])
    # the showrunner three times, the rule read twice: all on the episode's budget
    assert len([r for r in rows if r.kind == "reservation"]) == len(llm.calls) == 5
    assert episode.spent_usd > 0
    assert "sock-found" not in (await world(studio)).facts  # nobody said yes yet

    await approve(scripts, episode_id)
    assert "sock-found" in (await world(studio)).facts
    assert "sock-found" not in (await world(studio, MAIN)).facts


async def test_a_new_version_replaces_what_was_proposed(studio: Studio, migrated_url: str) -> None:
    episode_id = await studio.episode(14, [])
    quiet = script(beat("Mira attend.", "mira"), title="L’attente")
    deps, llm = deps_for(studio, migrated_url, answer(script=FIRST), answer(script=quiet))
    scripts = deps.scripts()
    first = await write(scripts, episode_id)
    assert await write(scripts, episode_id, message="Plus calme") is None  # changes nothing
    assert "Plus calme" in llm.calls[-1].prompt
    assert "Mira reconnaît sa chaussette." in llm.calls[-1].prompt
    assert (await changes_of(studio, first)).status == "rejected"


async def test_an_approved_script_opened_again_changes_only_the_difference(
    studio: Studio, migrated_url: str
) -> None:
    episode_id = await studio.episode(14, [])
    deps, _ = deps_for(studio, migrated_url, answer(script=FIRST))
    scripts = deps.scripts()
    await write(scripts, episode_id)
    await approve(scripts, episode_id)

    async with studio.db.session() as s:
        story = story_of(await s.get_one(models.Episode, episode_id))
    assert story is not None
    data = story.model_dump(mode="json")
    data["scenes"][0]["beats"][1]["dialogue"][0]["text"] = "Ma chaussette, enfin !"
    async with studio.db.session() as s:
        same = await scripts.edit(
            s, episode_id, StoryIR.model_validate(data), author="creator@example.com"
        )
    assert same is None  # a word changed, not the canon

    learnt = data["scenes"][0]["beats"][1]["proposed_events"].pop()
    assert learnt["type"] == "KnowledgeGained"
    data["scenes"][0]["beats"][0]["proposed_events"] = [
        ThreadOpened(thread_id="who-knitted", setup="Qui l’a tricotée ?").model_dump(mode="json")
    ]
    async with studio.db.session() as s:
        proposed = await scripts.edit(
            s, episode_id, StoryIR.model_validate(data), author="creator@example.com"
        )
        assert proposed is not None
        assert [op["event"]["type"] for op in proposed.ops] == ["Retcon", "ThreadOpened"]
    await approve(scripts, episode_id)
    after = await world(studio)
    assert "who-knitted" in after.threads and "sock-found" in after.facts
    assert not after.beliefs
    async with studio.db.session() as s:
        own = await EventStore(s).read(studio.universe_id, "ep-14", own_only=True)
    assert any(isinstance(ev.event, KnowledgeGained) for ev in own)  # nothing is erased


async def test_the_script_only_plays_who_is_in_the_canon(studio: Studio, migrated_url: str) -> None:
    episode_id = await studio.episode(14, [])
    with_noa = copy.deepcopy(FIRST)
    with_noa["scenes"][0]["beats"][0]["cast"] = ["noa"]
    deps, llm = deps_for(studio, migrated_url, answer(script=with_noa), answer(script=with_noa))
    scripts = deps.scripts()
    await studio.apply(  # made in the Lab after the episode was opened
        EventOp(
            subject_id=uuid.uuid4(),
            story_pos=0,
            event=EntityCreated(kind="character", slug="noa", name="Noa"),
        )
    )
    await write(scripts, episode_id)
    assert len(llm.calls) == 1  # the branch caught up with main: Noa is there at once

    async with studio.db.session() as s:
        story = story_of(await s.get_one(models.Episode, episode_id))
    assert story is not None
    data = story.model_dump(mode="json")
    data["scenes"][0]["beats"][0]["cast"][0]["entity_id"] = str(uuid.uuid4())
    async with studio.db.session() as s:
        with pytest.raises(InvalidInput, match="noa n’est pas dans le canon"):
            await scripts.edit(s, episode_id, StoryIR.model_validate(data), author="c")
        (await s.get_one(models.Episode, episode_id)).status = "published"
        await s.flush()
        with pytest.raises(InvalidStateTransition):
            await scripts.record(s, episode_id, story, author="c")
