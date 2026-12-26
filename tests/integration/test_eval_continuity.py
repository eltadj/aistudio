"""scripts/eval_continuity.py with a scripted Claude (ST-49): its path runs in CI, unpaid."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml
from sqlalchemy import select

from scripts.fake_showrunner import check_board, check_film, judge_clip, write_continuity
from studio_core.config import MediaConfig
from studio_core.db import models
from studio_core.db.session import Database
from studio_core.media import MediaTools
from studio_core.providers.fake import FakeLLM
from tests.conftest import make_settings

pytestmark = pytest.mark.integration


@pytest.fixture
def script(monkeypatch: pytest.MonkeyPatch) -> Iterator[ModuleType]:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    import eval_continuity

    yield eval_continuity


def problem(shots: list[str], topic: str, **more: Any) -> dict[str, Any]:
    return {
        "topic": topic,
        "verdict": "contradiction",
        "severity": "high",
        "shots": shots,
        "redo": shots[-1],
        "said": "Ça ne se suit pas.",
        "fix": "Refaire.",
    } | more


def claude() -> FakeLLM:
    """Sees the boots on the storyboard, the other face in the clip and in the film."""
    llm = FakeLLM(usd_per_1k_tokens=0.001)

    def board(call: Any) -> dict[str, Any]:
        shoes = "finds a lantern" in call.prompt
        wrong = [problem(["ep1.sh02", "ep1.sh03"], "shoes")] if shoes else []
        return {**check_board(call), "problems": wrong}

    def film(call: Any) -> dict[str, Any]:
        door = "opens the door to go out" in call.prompt
        wrong = [problem(["ep1.sh03"], "face", image=6)] if door else []
        return {**check_film(call), "problems": wrong}

    llm.on(purpose="production.check_board", respond=board)
    llm.on(purpose="production.check_film", respond=film)
    llm.on(purpose="production.write_continuity", respond=write_continuity)
    llm.on(
        purpose="production.judge_clip",
        respond=lambda call: judge_clip(
            call,
            lambda depth, question: (
                ("La porte a changé de côté.", "", [])
                if "next to picture" in question and "room ep1.sh03" in call.metadata["eval"]
                else None
            ),
        ),
    )
    return llm


async def test_the_films_are_watched_priced_and_marked(
    script: ModuleType, db: Database, migrated_url: str
) -> None:
    llm = claude()
    evaluation = script.ContinuityEval(make_settings(migrated_url), db, llm)
    prices = await evaluation.price()
    assert set(prices) == {"board", "clips", "film"} and all(p > 0 for p in prices.values())
    assert sum(prices.values()) < Decimal(7) and llm.calls == []
    marks = {m.film: m for m in await evaluation.run()}
    # The storyboards that have a sheet, each clip, each film.
    counts = [len(llm.calls_for(f"production.{p}")) for p in ("check_board", "judge_clip")]
    assert counts == [3, 28] and len(llm.calls_for("production.check_film")) == 7

    assert marks["shoes"].found[0].stopped == "board"
    room = marks["room"].found[0]
    assert room.eyes == ["clips"] and room.stopped == "clips"
    door, face = marks["door"].found
    assert face.eyes == ["film"] and face.by[0].at_s is not None and door.eyes == []
    assert not any(m.invented for m in marks.values()) and "lettre" in marks["right"].viewer

    # A clip goes with the official images, then its neighbours, then its own images.
    one = next(c for c in llm.calls_for("production.judge_clip") if "ep1.sh03" in str(c.metadata))
    assert [i.label.split(",")[0] for i in one.images][:2] == ["Mira", "the laundromat"]
    assert "just before this clip, its last image" in one.images[2].label

    await evaluation.keep(list(marks.values()))
    async with db.session() as s:
        rows = {(r.shot_class, r.metric): r for r in await s.scalars(select(models.ModelEval))}
        ledger = (await s.scalars(select(models.CostLedgerEntry))).all()
    assert rows["continuity-board", "recall"].value == pytest.approx(1 / 7)
    assert {row.scope for row in ledger} == {"system"}
    said = script.report(list(marks.values()), evaluation.eyes)
    assert "[board; stopped at board] bare feet, then red boots" in said
    assert "[NOBODY] the door is ajar" in said and "all    saw 3/7" in said


async def test_a_real_film_is_watched_from_its_file(
    script: ModuleType, db: Database, migrated_url: str, tmp_path: Path
) -> None:
    """The exam: the description is outside the repository, next to the film."""
    video = tmp_path / "film.mp4"
    await MediaTools(MediaConfig()).ffmpeg(
        *("-f", "lavfi", "-i", "color=c=red:s=180x320:d=2:r=24", str(video))
    )
    film = {
        "name": "real",
        "story": "Mira goes home.",
        "place": "hall",
        "video": "film.mp4",
        "cuts": [0, 1, 2],
        "sound": ["next to nothing to hear"],
        "shots": [{"says": "Mira walks.", "shows": ["mira"]}, {"says": "Out.", "shows": ["mira"]}],
        "wrong": [{"topics": ["face"], "shots": [2], "what": "another face"}],
    }
    path = tmp_path / "exam.yaml"
    given = {
        "version": 1,
        "series": "s",
        "style": "",
        "people": {"mira": {"name": "Mira"}},
        "places": {"hall": {"name": "the hall"}},
        "films": [film],
    }
    await asyncio.to_thread(path.write_text, yaml.safe_dump(given), encoding="utf-8")
    llm = claude()
    evaluation = script.ContinuityEval(
        make_settings(migrated_url), db, llm, path=path, eyes=("sheet", "board", "clips", "film")
    )
    prices = await evaluation.price()
    assert set(prices) == {"sheet", "board", "clips", "film"}
    [marks] = await evaluation.run()
    assert set(marks.usd) == set(prices)
    # The sheet Claude wrote goes with the storyboard, which is the first image of each shot.
    [board] = llm.calls_for("production.check_board")
    assert [i.label for i in board.images] == ["shot ep1.sh01", "shot ep1.sh02"]
    assert all(i.data[:2] == b"\xff\xd8" for i in board.images)
    [watched] = llm.calls_for("production.check_film")
    assert "next to nothing to hear" in watched.prompt and "as the sheet says it" in watched.prompt
