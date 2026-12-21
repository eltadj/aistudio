"""Health checks of the services the studio depends on.

Used by `scripts/check_env.py` (ticket M0-02) and by `GET /api/v1/health` (ticket M0-05).
Every check is bounded by a timeout and never raises: it returns a `ServiceCheck`.
"""

from __future__ import annotations

import asyncio
import shutil
import tempfile
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

import httpx

from studio_core.config import MediaConfig
from studio_core.errors import MediaError
from studio_core.media import MediaInfo, MediaTools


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
        detail, ok = f"timeout after {timeout_s:g}s", False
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


async def check_ffmpeg(media: MediaConfig | None = None) -> ServiceCheck:
    """A real, tiny run of the media pipeline (ST-03): a one-second H.264/AAC clip, its probe,
    a normalisation and a thumbnail, with the binaries and timeouts of config/assets.yaml.
    A version string alone said nothing about encoding on a small machine; the detail gives
    each step's time, and the first error as ffmpeg printed it."""
    config = media or MediaConfig()

    async def run() -> str:
        missing = [b for b in (config.ffmpeg, config.ffprobe) if shutil.which(b) is None]
        if missing:
            raise RuntimeError(f"not on PATH: {', '.join(missing)}")
        tools = MediaTools(config)
        steps: list[str] = []
        with tempfile.TemporaryDirectory(prefix="studio-ffmpeg-") as tmp:
            root = Path(tmp)

            async def step(label: str, action: Awaitable[object]) -> None:
                started = time.perf_counter()
                try:
                    await action
                except MediaError as exc:
                    raise RuntimeError(f"{label}: {exc}") from None
                steps.append(f"{label} {time.perf_counter() - started:.1f}s")

            clip = root / "clip.mp4"
            await step("clip", tools.color_clip(clip, width=320, height=240, duration_s=1))
            info_box: list[MediaInfo] = []

            async def probe() -> None:
                info_box.append(await tools.probe(clip))

            await step("probe", probe())
            await step(
                "normalise", tools.normalize_video(clip, root / "norm.mp4", width=256, height=144)
            )
            await step("frame", tools.thumbnail(clip, root / "thumb.jpg", info_box[0]))
        return "ffmpeg ok · " + ", ".join(steps)

    return await _timed("ffmpeg", run, config.selfcheck_timeout_s)
