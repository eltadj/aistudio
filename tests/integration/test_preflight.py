"""scripts/preflight.py against real services: database, storage, Temporal (M8-07a)."""

from __future__ import annotations

import os
from collections.abc import Iterator
from types import ModuleType

import boto3
import pytest

from tests.conftest import ROOT, make_settings


@pytest.fixture
def preflight(monkeypatch: pytest.MonkeyPatch) -> Iterator[ModuleType]:
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import preflight

    yield preflight


async def test_a_migrated_database_passes(preflight: ModuleType, migrated_url: str) -> None:
    checks = {c.name: c for c in await preflight.database_checks(migrated_url)}
    assert checks["pgvector"].level == "ok"
    assert checks["migrations"].level == "ok"
    assert checks["migrations"].detail == f"at head {preflight.migration_head()}"
    assert checks["listen/notify"].level == "ok"


async def test_storage_round_trip_then_the_bucket_cors(
    preflight: ModuleType, s3_server: dict[str, str], s3_bucket: str
) -> None:
    settings = make_settings(
        s3_endpoint_url=s3_server["endpoint_url"],
        s3_access_key_id=s3_server["access_key_id"],
        s3_secret_access_key=s3_server["secret_access_key"],
        s3_bucket=s3_bucket,
        cors_origins=["https://studio.example.app"],
    )
    checks = await preflight.storage_checks(settings)
    assert checks[0] == preflight.ok("storage", "write, presigned read and delete work")
    # MinIO keeps no CORS rules: reported as missing (R2 needs them for uploads).
    assert checks[1].name == "storage cors" and checks[1].level in {"fail", "warn"}
    client = boto3.client(
        "s3",
        region_name="auto",
        **{
            "endpoint_url": s3_server["endpoint_url"],
            "aws_access_key_id": s3_server["access_key_id"],
            "aws_secret_access_key": s3_server["secret_access_key"],
        },
    )
    assert client.list_objects_v2(Bucket=s3_bucket, Prefix="preflight/").get("KeyCount") == 0


@pytest.mark.skipif(
    not os.environ.get("TEST_TEMPORAL_ADDRESS"),
    reason="needs a Temporal server (TEST_TEMPORAL_ADDRESS)",
)
async def test_temporal_is_reached_and_an_idle_queue_is_a_warning(preflight: ModuleType) -> None:
    settings = make_settings(
        temporal_address=os.environ["TEST_TEMPORAL_ADDRESS"],
        temporal_task_queue="preflight-nobody-polls",
    )
    temporal, worker = await preflight.temporal_checks(settings)
    assert temporal.level == "ok"
    assert worker.level == "warn" and "preflight-nobody-polls" in worker.detail
