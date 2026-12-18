"""Check that every local service the studio needs is reachable (ticket M0-02).

    cp .env.example .env    # once
    uv run python scripts/check_env.py

Prints one line per service and exits with status 1 if any required check fails.
Langfuse is checked only when LANGFUSE_HOST is set (optional "observability" profile).
"""

from __future__ import annotations

import asyncio
import sys

from studio_core import health
from studio_core.errors import ConfigError
from studio_core.settings import load_settings


async def main() -> int:
    try:
        s = load_settings()
    except ConfigError as exc:
        print(f"FAIL settings  {exc}")
        return 1
    checks = [
        health.check_database(s.database_url),
        health.check_storage(
            s.s3_endpoint_url,
            s.s3_access_key_id,
            s.s3_secret_access_key.get_secret_value(),
            s.s3_bucket,
            s.s3_region,
        ),
        health.check_temporal(
            s.temporal_address,
            s.temporal_namespace,
            s.temporal_api_key.get_secret_value() if s.temporal_api_key else None,
        ),
        health.check_ffmpeg(),
    ]
    if s.langfuse_host:
        checks.append(health.check_langfuse(s.langfuse_host))
    results = await asyncio.gather(*checks)
    width = max(len(r.name) for r in results)
    for r in results:
        status = "OK  " if r.ok else "FAIL"
        print(f"{status} {r.name:<{width}}  {r.latency_ms:>5} ms  {r.detail}")
    return 0 if all(r.ok for r in results) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
