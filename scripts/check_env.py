"""Check that every local service the studio needs is reachable (ticket M0-02).

    uv run python scripts/check_env.py

Prints one line per service and exits with status 1 if any required check fails.
Langfuse is checked only when LANGFUSE_HOST is set (optional "observability" profile).
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

from studio_core import health

DEFAULTS = {
    "DATABASE_URL": "postgresql+psycopg://studio:studio@localhost:5432/studio",
    "S3_ENDPOINT_URL": "http://localhost:9000",
    "S3_ACCESS_KEY_ID": "studio",
    "S3_SECRET_ACCESS_KEY": "studio-secret",
    "S3_BUCKET": "studio",
    "S3_REGION": "auto",
    "TEMPORAL_ADDRESS": "localhost:7233",
    "TEMPORAL_NAMESPACE": "default",
}


def load_dotenv(path: Path) -> None:
    """Minimal .env reader: KEY=VALUE lines, existing environment wins."""
    if not path.exists():
        return
    for raw in path.read_text().splitlines():
        line = raw.split(" #", 1)[0].strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


def env(key: str) -> str:
    return os.environ.get(key) or DEFAULTS.get(key, "")


async def main() -> int:
    load_dotenv(Path(".env"))
    checks = [
        health.check_database(env("DATABASE_URL")),
        health.check_storage(
            env("S3_ENDPOINT_URL"),
            env("S3_ACCESS_KEY_ID"),
            env("S3_SECRET_ACCESS_KEY"),
            env("S3_BUCKET"),
            env("S3_REGION"),
        ),
        health.check_temporal(
            env("TEMPORAL_ADDRESS"), env("TEMPORAL_NAMESPACE"), env("TEMPORAL_API_KEY")
        ),
        health.check_ffmpeg(),
    ]
    if env("LANGFUSE_HOST"):
        checks.append(health.check_langfuse(env("LANGFUSE_HOST")))
    results = await asyncio.gather(*checks)
    width = max(len(r.name) for r in results)
    for r in results:
        status = "OK  " if r.ok else "FAIL"
        print(f"{status} {r.name:<{width}}  {r.latency_ms:>5} ms  {r.detail}")
    return 0 if all(r.ok for r in results) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
