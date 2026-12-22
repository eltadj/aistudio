"""L2-04: how close two results are to the official images of a character (ADR 0009)."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import select

from studio_core.assets import FingerprintEmbedder, ObjectStore
from studio_core.db import models
from studio_core.db.session import Database
from tests.integration.conftest import Lab
from tests.integration.test_lab_api import key
from tests.integration.test_lab_capsule import with_views

pytestmark = pytest.mark.integration


async def test_two_results_are_measured_once_against_the_official_image(
    lab: Lab, db: Database, object_store: ObjectStore
) -> None:
    _, arthur, concepts, views = await with_views(lab, db, object_store)
    entity = arthur["entity_id"]
    asked = [views[1]["asset"]["id"], concepts[1]["asset"]["id"]]

    async def measure(**body: Any) -> dict[str, Any]:
        r = await lab.api.post(f"/entities/{entity}/identity", json={"asset_ids": asked, **body})
        assert r.status_code == 200, r.text
        found: dict[str, Any] = r.json()
        return found

    # No embedder, then no reference: no score, and the answer says why.
    assert (await measure())["model"] is None
    lab.app.state.embedder = FingerprintEmbedder(usd_per_image=0.001)
    nothing = await measure()
    assert (nothing["reference"], nothing["scores"], nothing["cost_usd"]) == (None, [], 0)

    added = await lab.api.post(
        f"/generation-outputs/{views[0]['id']}/promote",
        json={"role": "view", "approve": True},
        headers=key(),
    )
    assert added.status_code == 201, added.text
    item = added.json()
    assert (await measure())["reference"] == "approved"
    anchored = await lab.api.post(
        f"/capsule-items/{item['id']}/approve", json={"anchor": True}, headers=key()
    )
    assert anchored.status_code == 200, anchored.text

    result = await measure()
    assert (result["reference"], result["compared_with"]) == ("anchors", [item["asset"]["id"]])
    assert [s["asset_id"] for s in result["scores"]] == asked
    view, other = (s["identity"] for s in result["scores"])
    assert view > other  # made from the same concept as the official image

    # Each image was paid once: three in all (the reference and the two results).
    assert result["cost_usd"] == 0
    estimate = await lab.api.post(
        f"/entities/{entity}/identity/estimate", json={"asset_ids": asked}
    )
    assert estimate.json()["estimated_usd"] == 0
    async with db.session() as s:
        ledger = list(
            await s.scalars(
                select(models.CostLedgerEntry).where(
                    models.CostLedgerEntry.provider == FingerprintEmbedder().model,
                    models.CostLedgerEntry.kind == "settlement",
                )
            )
        )
    assert sum(float(row.units) for row in ledger) == 3
