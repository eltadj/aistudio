"""Shared fixtures.

Integration tests need PostgreSQL 16 + pgvector. By default a container is started with
testcontainers (Docker required); set TEST_DATABASE_URL to use an existing database instead
(it is wiped). Without either, integration tests are skipped with an explicit reason.

Storage tests need an S3-compatible server: a MinIO container, or the one at
TEST_S3_ENDPOINT_URL (TEST_S3_ACCESS_KEY_ID / TEST_S3_SECRET_ACCESS_KEY, default to the
docker-compose credentials). Each session works in a bucket of its own, removed at the end.

Workflow tests (tests/workflows) need Temporal: the dev server at TEST_TEMPORAL_ADDRESS (the
docker-compose one is localhost:7233), else one started by the Temporal test environment
(downloaded on first use). Each test runs its own worker on a task queue of its own.
"""

from __future__ import annotations

import os
import shutil
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PG_IMAGE = "pgvector/pgvector:pg16"
MINIO_IMAGE = "pgsty/minio:latest"


def _docker_available() -> bool:
    if shutil.which("docker") is None and not os.environ.get("DOCKER_HOST"):
        return False
    try:
        import docker

        docker.from_env().ping()
        return True
    except Exception:
        return False


@pytest.fixture(scope="session")
def pg_url() -> Iterator[str]:
    """SQLAlchemy URL (postgresql+psycopg://…) of an empty database."""
    if url := os.environ.get("TEST_DATABASE_URL"):
        yield url
        return
    if not _docker_available():
        pytest.skip("integration tests need Docker (testcontainers) or TEST_DATABASE_URL")
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer(PG_IMAGE, driver="psycopg") as container:
        yield container.get_connection_url()


@pytest.fixture(scope="session")
def s3_server() -> Iterator[dict[str, str]]:
    """endpoint_url, access_key_id and secret_access_key of an S3-compatible server."""
    if url := os.environ.get("TEST_S3_ENDPOINT_URL"):
        yield {
            "endpoint_url": url,
            "access_key_id": os.environ.get("TEST_S3_ACCESS_KEY_ID", "studio"),
            "secret_access_key": os.environ.get("TEST_S3_SECRET_ACCESS_KEY", "studio-secret"),
        }
        return
    if not _docker_available():
        pytest.skip("storage tests need Docker (testcontainers) or TEST_S3_ENDPOINT_URL")
    from testcontainers.core.container import DockerContainer
    from testcontainers.core.wait_strategies import HttpWaitStrategy

    user, password = "minio-test", "minio-test-secret"
    container = (
        DockerContainer(MINIO_IMAGE)
        .with_command("server /data")
        .with_env("MINIO_ROOT_USER", user)
        .with_env("MINIO_ROOT_PASSWORD", password)
        .with_exposed_ports(9000)
        .waiting_for(HttpWaitStrategy(9000, "/minio/health/live").with_startup_timeout(60))
    )
    with container:
        host, port = container.get_container_host_ip(), container.get_exposed_port(9000)
        yield {
            "endpoint_url": f"http://{host}:{port}",
            "access_key_id": user,
            "secret_access_key": password,
        }


@pytest.fixture(scope="session")
def s3_bucket(s3_server: dict[str, str]) -> Iterator[str]:
    """A fresh bucket for this test session, emptied and removed afterwards."""
    import uuid

    import boto3

    client = boto3.client(
        "s3",
        endpoint_url=s3_server["endpoint_url"],
        aws_access_key_id=s3_server["access_key_id"],
        aws_secret_access_key=s3_server["secret_access_key"],
        region_name="auto",
    )
    name = f"test-{uuid.uuid4().hex[:12]}"
    client.create_bucket(Bucket=name)
    yield name
    for page in client.get_paginator("list_objects_v2").paginate(Bucket=name):
        for obj in page.get("Contents", []):
            client.delete_object(Bucket=name, Key=obj["Key"])
    client.delete_bucket(Bucket=name)


@pytest.fixture
def object_store(s3_server: dict[str, str], s3_bucket: str):  # type: ignore[no-untyped-def]
    from studio_core.assets import S3ObjectStore

    return S3ObjectStore(bucket=s3_bucket, region="auto", **s3_server)


def alembic_config(url: str):  # type: ignore[no-untyped-def]
    from alembic.config import Config

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", url)
    cfg.attributes["configure_logger"] = False
    return cfg


@pytest.fixture(scope="session")
def migrated_url(pg_url: str) -> str:
    from alembic import command

    cfg = alembic_config(pg_url)
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    return pg_url


@pytest.fixture(scope="session")
async def database(migrated_url: str) -> AsyncIterator[object]:
    from studio_core.db.session import Database

    db = Database(migrated_url, pool_size=5)
    yield db
    await db.dispose()


@pytest.fixture
async def db(database: object) -> AsyncIterator[object]:
    """The session-wide Database, wiped after each test."""
    from studio_core.db.session import Database

    assert isinstance(database, Database)
    yield database
    await database.truncate_all()


# ---------------------------------------------------------------- API helpers
TEST_JWT_SECRET = "test-secret-" + "x" * 40
TEST_USER = "creator@example.com"


def make_settings(database_url: str = "postgresql+psycopg://u:p@127.0.0.1:1/db", **overrides):  # type: ignore[no-untyped-def]
    from studio_core.settings import Settings

    values: dict[str, object] = {
        "_env_file": None,
        "studio_env": "test",
        "database_url": database_url,
        "s3_endpoint_url": "http://127.0.0.1:1",
        "s3_access_key_id": "test",
        "s3_secret_access_key": "test-secret",
        "s3_bucket": "studio-test",
        "temporal_address": "127.0.0.1:1",
        "api_jwt_secret": TEST_JWT_SECRET,
        "allowed_emails": [TEST_USER],
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def make_token(
    email: str = TEST_USER,
    *,
    ttl_s: int = 7200,  # made once per module: it must outlive the whole suite
    audience: str = "studio-api",
    **claims: object,
) -> str:
    import time

    import jwt

    now = int(time.time())
    return jwt.encode(
        {"sub": email, "email": email, "aud": audience, "iat": now, "exp": now + ttl_s, **claims},
        TEST_JWT_SECRET,
        algorithm="HS256",
    )


# ---------------------------------------------------------------- Temporal
@pytest.fixture(scope="session")
async def temporal_client() -> AsyncIterator[object]:
    from temporalio.client import Client
    from temporalio.testing import WorkflowEnvironment

    if address := os.environ.get("TEST_TEMPORAL_ADDRESS"):
        yield await Client.connect(address)
        return
    env = await WorkflowEnvironment.start_local()
    try:
        yield env.client
    finally:
        await env.shutdown()
