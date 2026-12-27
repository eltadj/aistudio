"""A long step says that it goes on, so that a lost worker is noticed at once (ST-30)."""

from __future__ import annotations

import asyncio
import dataclasses
from datetime import timedelta
from pathlib import Path

import pytest
from temporalio.testing import ActivityEnvironment

from services.worker.activities.lab import guarded
from services.worker.workflows.common import heard_within
from studio_core.config import load_assets_config, load_workflows_config
from studio_core.lab.orchestration import EpisodeBuildInput, LabGenerationInput

CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"


def environment(within: timedelta | None) -> tuple[ActivityEnvironment, list[int]]:
    env, heard = ActivityEnvironment(), []
    env.info = dataclasses.replace(env.info, heartbeat_timeout=within)
    env.on_heartbeat = lambda *_: heard.append(1)
    return env, heard


async def film() -> str:
    await asyncio.sleep(0.25)
    return "filmed"


async def test_a_long_step_says_that_it_goes_on() -> None:
    env, heard = environment(timedelta(seconds=0.2))
    assert await env.run(guarded, film) == "filmed"
    assert len(heard) >= 3
    said = len(heard)
    await asyncio.sleep(0.1)
    assert len(heard) == said  # and stops with the step


async def test_a_step_nobody_waits_to_hear_says_nothing() -> None:
    env, heard = environment(None)
    assert await env.run(guarded, film) == "filmed"
    assert heard == []


async def test_a_step_that_fails_is_silent_after() -> None:
    env, heard = environment(timedelta(seconds=0.2))

    async def broken() -> None:
        raise RuntimeError("no more disk")

    with pytest.raises(RuntimeError, match="no more disk"):
        await env.run(guarded, broken)
    said = len(heard)
    await asyncio.sleep(0.1)
    assert len(heard) == said


def test_an_episode_has_the_time_a_small_machine_needs() -> None:
    config = load_workflows_config(CONFIG_DIR)
    asked = EpisodeBuildInput.of("0193", config)
    unit = asked.unit("0194")
    assert heard_within(asked.heartbeat_s) == heard_within(unit.heartbeat_s)
    assert (heard_within(asked.heartbeat_s) or timedelta(hours=9)) <= timedelta(minutes=5)
    assert heard_within(0) is None  # an episode started by the version before
    # Five minutes of processor at a sixteenth of one, and no command outlives its step.
    assert asked.make_timeout_s >= 5 * 60 * 16
    assert load_assets_config(CONFIG_DIR).media.render_timeout_s < asked.make_timeout_s


def test_preparing_a_clip_has_the_time_to_cut_the_one_it_changes() -> None:
    """A clip of another model is cut to the frame of this one before it is sent (ST-50)."""
    config = load_workflows_config(CONFIG_DIR)
    alone = LabGenerationInput.of("0193", config)
    in_an_episode = EpisodeBuildInput.of("0193", config).unit("0194").child("0195")
    assert alone.heartbeat_s == in_an_episode.heartbeat_s == config.heartbeat_s > 0
    assert alone.collect_timeout_s > alone.step_timeout_s
    sent = {f.name: getattr(alone, f.name) for f in dataclasses.fields(alone)}
    del sent["heartbeat_s"]  # a generation started by the version before
    assert LabGenerationInput(**sent).heartbeat_s == 0
