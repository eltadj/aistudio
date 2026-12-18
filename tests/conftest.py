"""Shared fixtures.

Integration tests need PostgreSQL 16 + pgvector. By default a container is started with
testcontainers (Docker required); set TEST_DATABASE_URL to use an existing database instead
(it is wiped). Without either, integration tests are skipped with an explicit reason.
"""

from __future__ import annotations

import os
import shutil
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PG_IMAGE = "pgvector/pgvector:pg16"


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


def make_token(email: str = TEST_USER, *, ttl_s: int = 300, audience: str = "studio-api") -> str:
    import time

    import jwt

    now = int(time.time())
    return jwt.encode(
        {"sub": email, "email": email, "aud": audience, "iat": now, "exp": now + ttl_s},
        TEST_JWT_SECRET,
        algorithm="HS256",
    )
