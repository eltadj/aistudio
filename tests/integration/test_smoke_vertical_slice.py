"""scripts/smoke_vertical_slice.py with fakes (L1-13): the paid smoke's code path runs in CI
without a paid call (rule 1). The real run is by hand; its dry run is checked here too: every
real request builds and the whole slice is priced under 3 $."""

from __future__ import annotations

import json
import shutil
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from types import ModuleType

import pytest
from sqlalchemy import select

from studio_core.assets import ObjectStore
from studio_core.config import load_assets_config, load_budget_config
from studio_core.db import models
from studio_core.db.session import Database
from studio_core.providers.budget import BudgetGuard
from studio_core.providers.registry import load_capabilities
from tests.conftest import make_settings

ROOT = Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="the slice probes and encodes media with ffmpeg",
)


@pytest.fixture
def script(monkeypatch: pytest.MonkeyPatch) -> Iterator[ModuleType]:
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import smoke_vertical_slice

    yield smoke_vertical_slice


def make_smoke(
    script: ModuleType, db: Database, store: ObjectStore, url: str, folder: Path, **kw: object
) -> object:
    settings = make_settings(url)
    from _smoke import Smoke

    return Smoke(
        settings=settings,
        registry=load_capabilities(settings.config_dir),
        db=db,
        store=store,  # type: ignore[arg-type]
        assets_config=load_assets_config(settings.config_dir),
        guard=BudgetGuard(db, load_budget_config(settings.config_dir)),
        folder=folder,
        **kw,  # type: ignore[arg-type]
    )


async def test_the_fake_slice_passes_and_reports_every_step(
    script: ModuleType,
    db: Database,
    object_store: ObjectStore,
    migrated_url: str,
    tmp_path: Path,
) -> None:
    smoke = make_smoke(script, db, object_store, migrated_url, tmp_path)
    kit = script.fake_kit(smoke)

    report = await script.run(smoke, kit, max_usd=3.0, yes=True)

    assert report is not None
    assert report.checks.failed == []
    assert [p.label for p in report.concepts] == [f"Concept {i}" for i in range(1, 5)]
    assert len(report.sheet) == 10  # 6 views and 4 expressions
    views = [p for p in report.sheet if p.identity is not None]
    assert len(views) == 6
    assert all(p.identity >= report.threshold for p in views)
    assert all(p.verdict is not None and p.verdict.same_character for p in views)
    assert report.video is not None and report.video_facts["frame"] == "1280x720"
    assert report.anchor_sha == report.concepts[0].asset.sha256
    # The judge saw the anchor and the six views, in order.
    (call,) = kit.llm.calls
    assert call.purpose == "smoke.judge" and len(call.images) == 7
    # Every request is on disk before it was sent, the sheet and the video refer to the anchor.
    for step in ("concepts", "sheet-views-front", "sheet-expressions-joy", "video"):
        head = (tmp_path / f"{step}.request.json").read_text(encoding="utf-8").splitlines()[0]
        assert len(json.loads(head)["request_hash"]) == 64
    sheet_body = (tmp_path / "sheet-views-back.request.json").read_text(encoding="utf-8")
    assert "@Image1" in sheet_body and "back view" in sheet_body and "no grid" in sheet_body
    assert "front view" not in sheet_body  # one cell, one image (ADR 0008)
    # Every paid step went through BudgetGuard, scope system, and is settled.
    async with db.session() as session:
        rows = (
            await session.scalars(
                select(models.CostLedgerEntry).where(models.CostLedgerEntry.kind == "settlement")
            )
        ).all()
    assert {r.scope for r in rows} == {"system"}
    assert len(rows) == 14  # concepts, ten cells, identity, judge, video
    # The report shows the contact sheet, the prompts, the scores and the costs.
    page = script.render_report(report)
    assert page.count("<figure>") == 4 + 10 + 1
    assert "Vertical slice · PASS" in page and "identité 0.8" in page
    assert script.VIDEO_PROMPT.split(",")[0] in page


async def test_the_real_dry_run_prices_the_slice_under_three_dollars(
    script: ModuleType,
    db: Database,
    object_store: ObjectStore,
    migrated_url: str,
    tmp_path: Path,
) -> None:
    smoke = make_smoke(script, db, object_store, migrated_url, tmp_path, dry_run=True)
    kit = script.real_kit(smoke, "meta")  # no key needed: build() is pure, nothing is sent

    assert await script.run(smoke, kit, max_usd=3.0, yes=True) is None

    plan = json.loads((tmp_path / "plan.json").read_text(encoding="utf-8"))
    assert [p["step"] for p in plan] == [
        "concepts",
        "sheet views",
        "sheet expressions",
        "identity",
        "judge",
        "video",
    ]
    total = sum(Decimal(p["usd"]) for p in plan)
    assert Decimal("1") < total < Decimal("3")
    async with db.session() as session:
        assert (await session.scalars(select(models.CostLedgerEntry))).all() == []


async def test_a_plan_above_the_limit_is_refused_before_anything_is_spent(
    script: ModuleType,
    db: Database,
    object_store: ObjectStore,
    migrated_url: str,
    tmp_path: Path,
) -> None:
    smoke = make_smoke(script, db, object_store, migrated_url, tmp_path)
    kit = script.fake_kit(smoke)

    with pytest.raises(SystemExit, match="above --max-usd"):
        await script.run(smoke, kit, max_usd=0.0001, yes=True)
    async with db.session() as session:
        assert (await session.scalars(select(models.CostLedgerEntry))).all() == []
