"""M1-08: the demo universe seed and the state queries it must answer."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from scripts.seed_demo_universe import main as seed_main
from services.api.main import create_app
from studio_core.db.session import Database
from studio_core.ir import end_of_episode
from studio_core.ledger.lint.rules import parse_rules
from studio_core.ledger.projections import Projector
from studio_core.ledger.seed import load_spec, seed_universe
from studio_core.ledger.store import EventStore
from tests.conftest import make_settings, make_token
from tests.factories import GUS, LAUNDROMAT, MIRA, RED_SOCK

pytestmark = pytest.mark.integration
SPEC = load_spec(Path("config/demo/moon_laundromat.yaml"))


async def test_seed_answers_the_expected_state_queries(db: Database, migrated_url: str) -> None:
    async with db.session() as s:
        result = await seed_universe(s, SPEC)
    assert result.created and (result.entities, result.rules) == (4, 4)
    assert SPEC.ids() == {
        "character:mira": MIRA.entity_id,
        "character:gus": GUS.entity_id,
        "location:laundromat": LAUNDROMAT.entity_id,
        "prop:red-sock": RED_SOCK.entity_id,
    }
    uid = result.universe_id

    async with db.session() as s:
        p = Projector(s)
        ep11 = await p.entity_state(uid, MIRA.entity_id, at=end_of_episode(11))
        ep12 = await p.entity_state(uid, MIRA.entity_id, at=end_of_episode(12))
        latest = await p.entity_state(uid, MIRA.entity_id)
        assert ep11.visible_conditions == []
        assert [(c.condition, c.body_part, c.side) for c in ep12.visible_conditions] == [
            ("bandage", "hand", "left")
        ]
        assert latest.visible_conditions == ep12.visible_conditions
        assert latest.outfit == "yellow-raincoat" and latest.location_id == LAUNDROMAT.entity_id
        bandage = ep12.visible_conditions[0]
        assert ep12.provenance[f"condition.{bandage.key}"].story_pos == bandage.since_pos

        world = await p.world(uid)
        assert world.prop_locations()[RED_SOCK.entity_id] is None  # lost in episode 3
        assert [t.thread_id for t in world.open_threads()] == ["lost-red-sock"]
        trust = world.relationships_among([MIRA.entity_id, GUS.entity_id])
        assert [(r.kind, r.value) for r in trust] == [("trust", 0.8)]
        sock_ep3 = await p.world(uid, at=end_of_episode(2))
        assert sock_ep3.entity(RED_SOCK.entity_id).holder_id is None
        assert world.entity(GUS.entity_id).core["locomotion"] == "wheels"

    async with db.session() as s:
        again = await seed_universe(s, SPEC)
        assert not again.created and again.universe_id == uid
        assert len(await EventStore(s).read(uid)) == 4 + len(SPEC.events)

    # the same answers through the API
    app = create_app(settings=make_settings(migrated_url), db=db)
    headers = {"Authorization": f"Bearer {make_token()}"}
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test/api/v1", headers=headers
    ) as api:
        before = (await api.get(f"/entities/{MIRA.entity_id}/state", params={"episode": 11})).json()
        since = (await api.get(f"/entities/{MIRA.entity_id}/state", params={"episode": 12})).json()
        rules = (await api.get(f"/universes/{uid}/rules")).json()
    assert before["conditions"] == []
    assert [(c["condition"], c["side"]) for c in since["conditions"]] == [("bandage", "left")]
    assert [r["id"] for r in rules["rules"]] == [r.id for r in parse_rules({"rules": SPEC.rules})]


async def test_seed_script(
    db: Database, migrated_url: str, capsys: pytest.CaptureFixture[str]
) -> None:
    await asyncio_run_in_thread(seed_main, ["--database-url", migrated_url])
    out = capsys.readouterr().out
    assert "moon-laundromat" in out and "created" in out
    assert "Mira at the end of ep. 11: no condition" in out
    assert "Mira at the end of ep. 12: bandage (left hand)" in out
    await asyncio_run_in_thread(seed_main, ["--database-url", migrated_url])
    assert "already present" in capsys.readouterr().out


async def asyncio_run_in_thread(fn, argv):  # type: ignore[no-untyped-def]
    """The script calls asyncio.run(); run it outside the test's event loop."""
    import asyncio

    assert await asyncio.to_thread(fn, argv) == 0
