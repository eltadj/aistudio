"""scripts/eval_judge.py with a scripted Claude (M6-03): its path runs in CI, unpaid (rule 1)."""

from __future__ import annotations

from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from types import ModuleType

import pytest
from sqlalchemy import select

from studio_core.db import models
from studio_core.db.session import Database
from studio_core.providers.fake import FakeLLM
from tests.conftest import make_settings

pytestmark = pytest.mark.integration


@pytest.fixture
def script(monkeypatch: pytest.MonkeyPatch) -> Iterator[ModuleType]:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    import eval_judge

    yield eval_judge


async def test_the_set_is_judged_priced_and_marked(
    script: ModuleType, db: Database, migrated_url: str
) -> None:
    from fake_showrunner import judge_clip

    llm = FakeLLM(usd_per_1k_tokens=0.001)
    llm.on(
        purpose="production.judge_clip",
        respond=lambda call: judge_clip(
            call,
            lambda depth, question: (
                ("Un inconnu est là.", "", []) if "nobody on screen" in question else None
            ),
        ),
    )
    evaluation = script.JudgeEval(make_settings(migrated_url), db, llm)
    assert Decimal(0) < evaluation.price() < Decimal(1)
    marks, spent = await evaluation.run()
    calls = llm.calls_for("production.judge_clip")
    assert len(calls) == 21 and spent > 0
    # The picture goes after the official references, as in production.
    both = next(c for c in calls if c.metadata["eval"] == "01-both.png")
    assert [i.label for i in both.images][:2] == ["Mira, character", "Gus, creature"]
    # One stranger is really there; the 20 others are invented.
    assert (marks.found, marks.invented) == (1, 20)
    assert "10-stranger.png" not in {m.image for m in marks.mistakes}

    await evaluation.keep(marks)
    await evaluation.keep(marks)  # the same line again
    async with db.session() as s:
        rows = {r.metric: r for r in await s.scalars(select(models.ModelEval))}
        ledger = (await s.scalars(select(models.CostLedgerEntry))).all()
    assert set(rows) == {"recall", "precision", "accuracy"}
    assert rows["precision"].value == pytest.approx(1 / 21) and rows["precision"].n == marks.asked
    assert {row.scope for row in ledger} == {"system"}
    assert "invented" in script.report(marks, evaluation.model, spent)
