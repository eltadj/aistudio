"""scripts/compare_dialogue.py with stand-ins (ST-43): the paid comparison's code path runs in CI
without a paid call (rule 1)."""

from __future__ import annotations

import json
import shutil
from collections.abc import Iterator, Mapping
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from sqlalchemy import func, select

from studio_core.assets import ObjectStore
from studio_core.db import models
from studio_core.db.session import Database
from studio_core.errors import ProviderError
from studio_core.media import MediaTools
from studio_core.perception.dialogue_set import load_dialogue_set
from tests.integration.test_smoke_vertical_slice import make_smoke

ROOT = Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="clips are made by FFmpeg")


@pytest.fixture
def script(monkeypatch: pytest.MonkeyPatch) -> Iterator[ModuleType]:
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import compare_dialogue

    yield compare_dialogue


@pytest.fixture
async def bench(
    script: ModuleType, db: Database, object_store: ObjectStore, migrated_url: str, tmp_path: Path
) -> Any:
    smoke: Any = make_smoke(script, db, object_store, migrated_url, tmp_path)
    media = MediaTools(smoke.assets_config.media)
    source = tmp_path / "source.png"
    await media.ffmpeg("-f", "lavfi", "-i", "color=red:size=600x800", "-frames:v", "1", str(source))
    plan = load_dialogue_set(ROOT / "config")

    def make(shot: str, provider: Any = None) -> Any:
        fake = provider or script.FakeQueue(media, tmp_path / "fake", plan, shot)
        return script.Bench(smoke, plan, shot, source, fake, media, tmp_path / shot, fake=True)

    return make


async def paid(db: Database) -> Decimal:
    entry = models.CostLedgerEntry
    async with db.session() as s:
        return await s.scalar(select(func.sum(entry.usd)).where(entry.kind == "settlement")) or 0


async def test_two_people_are_compared_without_saying_which_way_is_which(
    script: ModuleType, db: Database, bench: Any, tmp_path: Path
) -> None:
    one = bench("two")
    page = await one.run(["witness_two", "convert_two"])

    clips = json.loads((tmp_path / "two" / "results.json").read_text("utf-8"))["clips"]
    assert [c["letter"] for c in clips] == ["A", "B"]
    assert {c["label"] for c in clips} == {
        "Aujourd’hui",
        "Image exacte, puis chaque voix convertie",
    }
    for clip in clips:
        assert (await one.media.probe(page.parent / clip["file"])).has_audio
        assert clip["wrong"] < 0.05 and "Vous saviez" in clip["heard"]
    text = page.read_text("utf-8")
    assert "/*DATA*/" not in text and "Dévoiler les méthodes" in text
    # The first picture is drawn once for both, and every call is settled in the ledger.
    assert one.provider.calls.count("google/nano-banana-3/edit") == 1
    listened = 2 * one.listening
    assert (
        await paid(db)
        == one.plan.total("two", one.plan.plan("two", ["witness_two", "convert_two"])) + listened
    )

    # Run again: the letters stay, and nothing is asked twice.
    again = bench("two")
    await again.run(["witness_two", "convert_two"])
    assert again.provider.calls == []
    assert json.loads((tmp_path / "two" / "results.json").read_text("utf-8"))["clips"] == clips


async def test_each_voice_is_heard_only_during_its_line(bench: Any, tmp_path: Path) -> None:
    one = bench("two")
    made = {k: await one.made(k) for k in ("hers", "his", "heard_two")}
    of = {
        "line": made["hers"].path,
        "other_line": made["his"].path,
        "heard": made["heard_two"].path,
    }
    graph = (await one._cast(of))[-1]
    first, second = graph.split(";")[:2]
    end = first.split("between(t,0.000,")[1].split(")")[0]
    assert f"between(t,{end},8.000)" in second  # one begins where the other stops
    assert 1 < float(end) < 5


async def test_a_way_that_fails_does_not_stop_the_others(
    script: ModuleType, bench: Any, tmp_path: Path
) -> None:
    class Refuses:
        def __init__(self, fake: Any) -> None:
            self.fake = fake

        async def call(self, endpoint: str, payload: Mapping[str, Any]) -> dict[str, Any]:
            if endpoint.startswith("bytedance/"):
                raise ProviderError("the provider is down")
            return dict(await self.fake.call(endpoint, payload))

        async def fetch(self, url: str, dest: Path) -> Path:
            return Path(await self.fake.fetch(url, dest))

    one = bench("silent", Refuses(bench("silent").provider))
    await one.run(["start", "start_end"])
    data = json.loads((tmp_path / "silent" / "results.json").read_text("utf-8"))
    told = {c["label"]: c.get("failed") for c in data["clips"]}
    assert told["Image de départ seule"] is None
    assert "the provider is down" in told["Image de départ et image de fin"]
    assert set(data["questions"]) == {"set", "drawing", "life"}  # nobody speaks
