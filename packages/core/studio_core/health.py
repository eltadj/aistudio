"""Health checks of the services the studio depends on.

Used by `scripts/check_env.py` (ticket M0-02) and by `GET /api/v1/health` (ticket M0-05).
Every check is bounded by a timeout and never raises: it returns a `ServiceCheck`.
"""

from __future__ import annotations

import asyncio
import shutil
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import httpx


@dataclass(frozen=True, slots=True)
class ServiceCheck:
    name: str
    ok: bool
    detail: str
    latency_ms: int


async def _timed(name: str, fn: Callable[[], Awaitable[str]], timeout_s: float) -> ServiceCheck:
    start = time.perf_counter()
    try:
        detail = await asyncio.wait_for(fn(), timeout=timeout_s)
        ok = True
    except TimeoutError:
        detail, ok = f"timeout after {timeout_s:.0f}s", False
    except Exception as exc:
        detail, ok = f"{type(exc).__name__}: {exc}".strip(), False
    latency = int((time.perf_counter() - start) * 1000)
    return ServiceCheck(name=name, ok=ok, detail=detail, latency_ms=latency)


def libpq_url(sqlalchemy_url: str) -> str:
    """`postgresql+psycopg://…` → `postgresql://…` for a raw psycopg connection."""
    scheme, sep, rest = sqlalchemy_url.partition("://")
    return f"{scheme.split('+', 1)[0]}{sep}{rest}"


async def check_database(database_url: str, timeout_s: float = 5.0) -> ServiceCheck:
    async def run() -> str:
        import psycopg

        async with await psycopg.AsyncConnection.connect(
            libpq_url(database_url), connect_timeout=int(timeout_s)
        ) as conn:
            cur = await conn.execute("select current_setting('server_version')")
            row = await cur.fetchone()
            version = row[0] if row else "?"
            cur = await conn.execute(
                "select exists(select 1 from pg_available_extensions where name = 'vector')"
            )
            row = await cur.fetchone()
            if not (row and row[0]):
                raise RuntimeError(f"PostgreSQL {version} without the pgvector extension")
            return f"PostgreSQL {version}, pgvector available"

    return await _timed("database", run, timeout_s)


async def check_storage(
    endpoint_url: str | None,
    access_key_id: str,
    secret_access_key: str,
    bucket: str,
    region: str = "auto",
    timeout_s: float = 5.0,
) -> ServiceCheck:
    def head_bucket() -> str:
        import boto3
        from botocore.config import Config

        client = boto3.client(
            "s3",
            endpoint_url=endpoint_url or None,
            aws_access_key_id=access_key_id,
            aws_secret_access_key=secret_access_key,
            region_name=region,
            config=Config(
                connect_timeout=timeout_s, read_timeout=timeout_s, retries={"max_attempts": 1}
            ),
        )
        client.head_bucket(Bucket=bucket)
        return f"bucket '{bucket}' reachable"

    async def run() -> str:
        return await asyncio.to_thread(head_bucket)

    return await _timed("storage", run, timeout_s + 1)


async def check_temporal(
    address: str, namespace: str, api_key: str | None = None, timeout_s: float = 5.0
) -> ServiceCheck:
    async def run() -> str:
        from temporalio.client import Client

        client = await Client.connect(
            address, namespace=namespace, api_key=api_key or None, tls=bool(api_key)
        )
        await client.service_client.check_health()
        return f"{address}, namespace '{namespace}'"

    return await _timed("temporal", run, timeout_s)


async def check_langfuse(host: str, timeout_s: float = 5.0) -> ServiceCheck:
    async def run() -> str:
        async with httpx.AsyncClient(timeout=timeout_s) as client:
            resp = await client.get(f"{host.rstrip('/')}/api/public/health")
            resp.raise_for_status()
            return f"{host} {resp.json().get('status', 'OK')}"

    return await _timed("langfuse", run, timeout_s + 1)


async def check_ffmpeg() -> ServiceCheck:
    async def run() -> str:
        missing = [b for b in ("ffmpeg", "ffprobe") if shutil.which(b) is None]
        if missing:
            raise RuntimeError(f"not on PATH: {', '.join(missing)}")
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg", "-version", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL
        )
        out, _ = await proc.communicate()
        return out.decode(errors="replace").splitlines()[0] if out else "ffmpeg"

    return await _timed("ffmpeg", run, 5.0)
