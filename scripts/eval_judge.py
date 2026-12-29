"""How good the eyes of the quality control are (docs/plan.md 15; ticket M6-03). Paid, by hand.

    uv run python scripts/eval_judge.py --dry-run     # the price, nothing sent
    uv run python scripts/eval_judge.py               # asks once, then judges the 20 pictures

Shows Claude the labelled pictures of config/evals/judge.yaml with the questions, the prompt and
the model of production, through BudgetGuard. Prints what it missed and what it invented, writes
`<out>/judge-<date>.json` and keeps the marks in `model_evals` (one line per model and measure).
Run it again after a change of prompt, of model or of threshold. Needs ANTHROPIC_API_KEY and the
local stack.
"""

from __future__ import annotations

import argparse
import asyncio
import dataclasses
import json
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from sqlalchemy.dialects.postgresql import insert

from studio_core.agents.production import ClipBrief, PreparedCall, ProductionAgents
from studio_core.agents.prompts import PromptLibrary
from studio_core.agents.structured import run_structured
from studio_core.clients import claude_client
from studio_core.config import (
    load_budget_config,
    load_llm_config,
    load_production_config,
    load_qc_config,
)
from studio_core.db import models
from studio_core.db.session import Database
from studio_core.perception.judge import Answer, JudgeAnswer, Judgement
from studio_core.perception.judge_set import Case, Marks, case, entity_id, load_judge_set, score
from studio_core.perception.verdict import counts
from studio_core.providers.budget import BudgetGuard
from studio_core.providers.llm import LLMClient, LLMImage
from studio_core.settings import Settings, load_settings

AT_ONCE = 4
SHOT_CLASS = "judge"  # of `model_evals`: how a model judges, not how it films


class JudgeEval:
    """The labelled pictures, ready to be judged by `llm`."""

    def __init__(self, settings: Settings, db: Database, llm: LLMClient | None) -> None:
        folder = settings.config_dir
        self.db = db
        self.llm = llm
        self.config = load_llm_config(folder)
        self.qc = load_qc_config(folder)
        self.pictures = folder / "evals" / "judge"
        self.set = load_judge_set(folder)
        self.guard = BudgetGuard(db, load_budget_config(folder))
        self.agents = ProductionAgents(
            llm=llm,
            budget=self.guard,
            config=self.config,
            models=settings.agent_models,
            prompts=PromptLibrary(settings.prompts_dir),
            production=load_production_config(folder),
        )
        self.cases = [
            case(self.set, p, at_most=self.qc.judge.max_questions) for p in self.set.pictures
        ]

    def _image(self, name: str, label: str) -> LLMImage:
        data = (self.pictures / name).read_bytes()
        return LLMImage(media_type="image/png", data=data, label=label)

    def call(self, one: Case) -> PreparedCall[JudgeAnswer, Judgement]:
        shot = one.shot
        return self.agents.judge(
            ClipBrief(
                shots=[shot],
                names={entity_id(slug): who.name for slug, who in self.set.known.items()},
                questions=one.questions,
                references=[self._image(file, label) for label, file in one.references],
                frames=[(shot.shot_id, 2.5, self._image(one.picture.image, "image 1"))],
            ),
            about={"eval": one.picture.image},
        )

    def price(self) -> Decimal:
        """What the whole set costs at most, when every answer is the right shape at once."""
        return sum((self.agents.estimate(self.call(c)).usd for c in self.cases), Decimal(0))

    async def run(self) -> tuple[Marks, Decimal]:
        assert self.llm is not None
        llm, gate, spent = self.llm, asyncio.Semaphore(AT_ONCE), Decimal(0)

        async def judge(one: Case) -> tuple[Case, Sequence[Answer]]:
            nonlocal spent
            prepared = self.call(one)
            async with gate:
                run = await run_structured(
                    llm, self.guard, self.config, prepared.call, prepared.schema,
                    check=prepared.check, what=prepared.what,
                    max_attempts=self.config.production.max_attempts, scope="system",
                )  # fmt: skip
            spent += run.cost_usd
            return one, run.output.answers

        judged = await asyncio.gather(*(judge(c) for c in self.cases))
        verdict = self.qc.verdict
        return score(judged, sure=lambda code, sure: counts(code, sure, verdict)), spent

    @property
    def model(self) -> str:
        action = self.config.production.actions["judge_clip"]
        return self.agents.models.for_agent(action.agent)

    async def keep(self, marks: Marks) -> None:
        """In `model_evals`, over the marks of the last run of this model."""
        e = models.ModelEval
        async with self.db.session() as s:
            for metric, value in marks.metrics().items():
                row = {"value": value, "n": marks.asked, "updated_at": datetime.now(UTC)}
                key = {"backend_id": self.model, "shot_class": SHOT_CLASS, "metric": metric}
                await s.execute(
                    insert(e)
                    .values(**key, **row)
                    .on_conflict_do_update(
                        index_elements=[e.backend_id, e.shot_class, e.metric], set_=row
                    )
                )


def report(marks: Marks, model: str, spent: Decimal) -> str:
    lines = [
        f"{model}: {marks.pictures} pictures, {marks.asked} questions, {spent:.4f} $",
        f"  faults seen      {marks.found}/{marks.faults} ({marks.recall:.0%})",
        f"  faults invented  {marks.invented} (precision {marks.precision:.0%})",
        f"  could not tell   {marks.unsure}",
        f"  right answers    {marks.accuracy:.0%}",
    ]
    for m in marks.mistakes:
        lines.append(f"  {m.kind:<8} {m.image:<20} {m.code} ({m.confidence:.2f}): {m.said}")
    return "\n".join(lines)


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--max-usd", type=float, default=1.0, help="refuse a larger estimate")
    parser.add_argument("--yes", action="store_true", help="do not ask before spending")
    parser.add_argument("--dry-run", action="store_true", help="price it, send nothing")
    parser.add_argument("--out", type=Path, default=Path(".data/evals"))
    args = parser.parse_args()

    settings = load_settings()
    db = Database(settings.database_url, pool_size=AT_ONCE)
    try:
        evaluation = JudgeEval(
            settings, db, claude_client(settings, load_llm_config(settings.config_dir))
        )
        price = evaluation.price()
        print(f"{len(evaluation.cases)} pictures with {evaluation.model}: at most {price:.3f} $")
        if args.dry_run:
            return 0
        if evaluation.llm is None:
            print("ANTHROPIC_API_KEY is not set", file=sys.stderr)
            return 2
        if price > Decimal(str(args.max_usd)):
            print(f"above --max-usd {args.max_usd} $", file=sys.stderr)
            return 2
        answer = "y" if args.yes else await asyncio.to_thread(input, "Spend it? [y/N] ")
        if answer.strip().lower() not in ("y", "yes"):
            print("cancelled, nothing spent")
            return 1
        marks, spent = await evaluation.run()
        await evaluation.keep(marks)
        print(report(marks, evaluation.model, spent))
        args.out.mkdir(parents=True, exist_ok=True)
        path = args.out / f"judge-{datetime.now(UTC):%Y%m%dT%H%M%SZ}.json"
        written = {"model": evaluation.model, **marks.metrics(), **dataclasses.asdict(marks)}
        path.write_text(json.dumps(written, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"written to {path}")
        return 0
    finally:
        await db.dispose()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
