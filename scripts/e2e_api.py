"""Start the studio API for the Playwright suite, on a dedicated and freshly seeded database.

    uv run python scripts/e2e_api.py [--port 8123]

Creates the database named by E2E_DATABASE_URL if it is missing (default: studio_e2e on the
compose Postgres), migrates it, seeds the demo universe (idempotent), then runs uvicorn.
The other settings get harmless defaults so only Postgres has to be running; Playwright
passes the same API_JWT_SECRET to Next (apps/web/playwright.config.ts).
"""

from __future__ import annotations

import argparse
import asyncio
import os
import subprocess
import sys
from pathlib import Path

import psycopg
from psycopg import sql
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = "postgresql+psycopg://studio:studio@localhost:5432/studio_e2e"
DEFAULTS = {
    "STUDIO_ENV": "test",
    "LOG_JSON": "false",
    "S3_ENDPOINT_URL": "http://localhost:9000",
    "S3_ACCESS_KEY_ID": "studio",
    "S3_SECRET_ACCESS_KEY": "studio-secret",
    "S3_BUCKET": "studio",
    "TEMPORAL_ADDRESS": "localhost:7233",
    "API_JWT_SECRET": "e2e-api-jwt-secret-not-for-production-0123456789",
    "ALLOWED_EMAILS": "creator@example.com",
}


def ensure_database(url: str) -> None:
    target = make_url(url)
    admin = target.set(drivername="postgresql", database="postgres")
    dsn = admin.render_as_string(hide_password=False)
    with psycopg.connect(dsn, autocommit=True) as conn:
        exists = conn.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s", (target.database,)
        ).fetchone()
        if not exists:
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(target.database)))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8123)
    args = parser.parse_args(argv)

    url = os.environ.get("E2E_DATABASE_URL", DEFAULT_DB)
    env = {**DEFAULTS, **os.environ, "DATABASE_URL": url}
    os.environ.update(env)
    os.chdir(ROOT)

    ensure_database(url)
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], check=True, env=env)

    sys.path.insert(0, str(ROOT / "scripts"))
    from seed_demo_universe import DEFAULT_FILE, run

    if asyncio.run(run(DEFAULT_FILE, url)) != 0:
        return 1
    os.execvpe(
        sys.executable,
        [
            sys.executable,
            "-m",
            "uvicorn",
            "services.api.main:app",
            "--host",
            args.host,
            "--port",
            str(args.port),
        ],
        env,
    )


if __name__ == "__main__":
    sys.exit(main())
