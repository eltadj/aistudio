"""L2-03: part of an image or a video is changed (docs/plan.md 10 and 17.5, S6)."""

from __future__ import annotations

import hashlib
import uuid
from typing import Any

import pytest

from studio_core.assets import ObjectStore
from studio_core.db import models
from studio_core.db.session import Database
from studio_core.media.fingerprint import BAND_CELLS, fingerprint_png
from tests.integration.conftest import Lab
from tests.integration.test_lab_api import exploration, image_spec, launch, run, universe

pytestmark = pytest.mark.integration
CELL = {"key": "front", "label": "Face", "attrs": {"view_yaw": 0}}


async def _mask(db: Database, store: ObjectStore, size: tuple[int, int]) -> str:
    data = fingerprint_png(*size, (255, 255, 255), [0] * BAND_CELLS)
    sha = hashlib.sha256(data).hexdigest()
    key = f"tests/{uuid.uuid4().hex}.png"
    await store.put_bytes(key, data, content_type="image/png", metadata={})
    async with db.session() as s:
        asset = models.Asset(
            sha256=sha,
            kind="image",
            mime="image/png",
            bytes=len(data),
            storage_key=key,
            width=size[0],
            height=size[1],
        )
        s.add(asset)
        await s.flush()
        return str(asset.id)


def _edit(source: str, region: dict[str, Any], **changes: Any) -> dict[str, Any]:
    return image_spec(
        1, operator="edit", prompt="a red hat", source_asset_id=source, region=region, **changes
    )


async def test_the_mask_goes_with_the_edit_and_a_cell_keeps_its_versions(
    lab: Lab, db: Database, object_store: ObjectStore
) -> None:
    uid = await universe(lab.api)
    zoe = await exploration(lab.api, uid, title="Zoé")
    first = (await launch(lab.api, zoe["id"], image_spec(1))).json()
    await run(lab, db, object_store, first["id"])
    async with db.session() as s:  # as one cell of a sheet
        row = await s.get(models.Generation, uuid.UUID(first["id"]))
        assert row is not None
        row.sheet = {
            "set": "views",
            "label": "Vues",
            "sheet_id": str(uuid.uuid4()),
            "cells": [CELL],
        }
        sheet = dict(row.sheet)
    output = (await lab.api.get(f"/generations/{first['id']}")).json()["outputs"][0]
    source = output["asset"]["id"]

    wrong = await _mask(db, object_store, (256, 256))
    box = [0.25, 0.1, 0.5, 0.3]
    refused = await launch(lab.api, zoe["id"], _edit(source, {"box": box, "mask_asset_id": wrong}))
    assert refused.status_code == 422 and "same size" in refused.json()["detail"]

    mask = await _mask(db, object_store, (512, 512))
    # The caller does not say which output it edits: the server finds it from the image.
    made = await launch(lab.api, zoe["id"], _edit(source, {"box": box, "mask_asset_id": mask}))
    assert made.status_code == 202, made.text
    async with db.session() as s:
        row = await s.get(models.Generation, uuid.UUID(made.json()["id"]))
        assert row is not None and row.region is not None
        assert (str(row.source_output_id), str(row.parent_generation_id)) == (
            output["id"],
            first["id"],
        )
        assert row.region["mask_asset_id"] == mask
        assert row.spec["region"]["mask_asset_id"] == mask  # this model takes the mask itself
        assert row.sheet == sheet  # a new version of the same cell
    await run(lab, db, object_store, made.json()["id"])
    detail = (await lab.api.get(f"/generations/{made.json()['id']}")).json()
    assert detail["status"] == "completed" and len(detail["outputs"]) == 1


async def test_a_model_without_masks_gets_the_zone_and_the_moment_as_words(
    lab: Lab, db: Database, object_store: ObjectStore
) -> None:
    uid = await universe(lab.api)
    free = await exploration(lab.api, uid, kind="free")
    async with db.session() as s:
        sha = uuid.uuid4().hex * 2
        clip = models.Asset(
            sha256=sha,
            kind="video",
            mime="video/mp4",
            bytes=1,
            storage_key=sha,
            width=720,
            height=1280,
            duration_ms=6000,
            fps=24,
        )
        s.add(clip)
        await s.flush()
        source = str(clip.id)
    mask = await _mask(db, object_store, (720, 1280))
    region = {
        "box": [0.25, 0.1, 0.5, 0.3],
        "mask_asset_id": mask,
        "t_start_ms": 1000,
        "t_end_ms": 2500,
    }
    spec = {
        "media": "video",
        "operator": "edit",
        "backend_id": "fake.video",
        "prompt": "a red hat",
        "source_asset_id": source,
        "region": region,
    }
    made = await launch(lab.api, free["id"], spec)
    assert made.status_code == 202, made.text
    async with db.session() as s:
        row = await s.get(models.Generation, uuid.UUID(made.json()["id"]))
        assert row is not None and row.region is not None
        assert row.region["mask_asset_id"] == mask  # what was drawn is kept
        assert row.spec["region"] is None  # what is sent says it in words
        assert row.instruction == row.spec["instruction"]
        assert "25% from the left" in row.instruction and "1-2.5s" in row.instruction
