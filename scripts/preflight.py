"""Check a production configuration before the first real test (M8-07a, docs/deploy.md).

    fly ssh console -C "python scripts/preflight.py"            # inside the deployed image
    uv run python scripts/preflight.py --env-file .env.prod     # from a laptop

Reads the settings the API and the worker read, then checks, without any paid call:
the database (pgvector, migrations at head, LISTEN/NOTIFY, which a transaction pooler
breaks), the object store (write, presigned read, CORS for the console's origins), Temporal
(and a worker polling the task queue), FFmpeg, and the providers (the real models the Lab
will offer with the keys that are set). One line per check; exit status 1 when a check
fails, warnings do not fail.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import uuid
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from fnmatch import fnmatch
from pathlib import Path
from typing import Any, Literal

import httpx

from studio_core import health
from studio_core.config import load_assets_config
from studio_core.errors import ConfigError
from studio_core.settings import Settings, load_settings

Level = Literal["ok", "warn", "fail"]
ROOT = Path(__file__).resolve().parent.parent

# Headers the console sends with a presigned PUT (studio_core/assets: presign_put).
UPLOAD_HEADERS = frozenset(
    {"content-type", "x-amz-meta-sha256", "x-amz-meta-kind", "x-amz-meta-bytes"}
)


@dataclass(frozen=True, slots=True)
class Check:
    name: str
    level: Level
    detail: str


def ok(name: str, detail: str) -> Check:
    return Check(name, "ok", detail)


def warn(name: str, detail: str) -> Check:
    return Check(name, "warn", detail)


def fail(name: str, detail: str) -> Check:
    return Check(name, "fail", detail)


async def guarded(
    name: str, fn: Callable[[], Awaitable[list[Check]]], timeout_s: float = 15
) -> list[Check]:
    """Runs a group of checks; a timeout or an error becomes one failed check."""
    try:
        return await asyncio.wait_for(fn(), timeout_s)
    except TimeoutError:
        return [fail(name, f"timeout after {timeout_s:.0f}s")]
    except Exception as exc:
        return [fail(name, f"{type(exc).__name__}: {exc}".strip())]


# ---------------------------------------------------------------- settings
def settings_checks(s: Settings) -> list[Check]:
    checks = [
        ok("environment", "STUDIO_ENV=prod: fakes hidden, dev routes and dev login off")
        if s.studio_env == "prod"
        else warn("environment", f"STUDIO_ENV={s.studio_env}: the fakes stay in the model picker")
    ]
    if s.studio_env == "prod":
        checks.append(ok("allowlist", f"{len(s.allowed_emails)} allowed e-mail(s)"))
    if s.s3_endpoint_url is None or s.s3_endpoint_url.startswith("http://"):
        checks.append(warn("storage url", f"S3_ENDPOINT_URL={s.s3_endpoint_url!r} is not HTTPS"))
    return checks


# ---------------------------------------------------------------- database
def migration_head() -> str | None:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    return ScriptDirectory.from_config(Config(str(ROOT / "alembic.ini"))).get_current_head()


async def database_checks(database_url: str) -> list[Check]:
    import psycopg

    dsn = health.libpq_url(database_url)
    checks: list[Check] = []
    async with await psycopg.AsyncConnection.connect(dsn, autocommit=True) as conn:
        row = await (
            await conn.execute("select extversion from pg_extension where extname = 'vector'")
        ).fetchone()
        available = await (
            await conn.execute("select 1 from pg_available_extensions where name = 'vector'")
        ).fetchone()
        if row:
            checks.append(ok("pgvector", f"vector {row[0]} installed"))
        elif available:
            checks.append(ok("pgvector", "available; the first migration installs it"))
        else:
            checks.append(fail("pgvector", "the vector extension is not available on this server"))

        head = migration_head()
        exists = await (
            await conn.execute("select to_regclass('public.alembic_version')")
        ).fetchone()
        current = None
        if exists and exists[0]:
            version = await (
                await conn.execute("select version_num from alembic_version")
            ).fetchone()
            current = version[0] if version else None
        if current == head:
            checks.append(ok("migrations", f"at head {head}"))
        else:
            checks.append(
                fail(
                    "migrations",
                    f"database at {current or 'none'}, code at {head}: run alembic upgrade head",
                )
            )
    checks.append(await listen_notify_check(dsn))
    return checks


async def listen_notify_check(dsn: str, timeout_s: float = 5.0) -> Check:
    """Live updates need a session connection: a transaction pooler drops LISTEN."""
    import psycopg

    channel = f"preflight_{uuid.uuid4().hex[:12]}"
    async with await psycopg.AsyncConnection.connect(dsn, autocommit=True) as listener:
        await listener.execute(f"listen {channel}")
        async with await psycopg.AsyncConnection.connect(dsn, autocommit=True) as sender:
            await sender.execute("select pg_notify(%s, 'ping')", (channel,))

        async def first() -> str:
            async for note in listener.notifies():
                return note.payload
            return ""

        try:
            payload = await asyncio.wait_for(first(), timeout_s)
        except TimeoutError:
            return fail(
                "listen/notify",
                "no notification came back: use a direct (session) connection, not a "
                "transaction pooler, in DATABASE_URL",
            )
    return (
        ok("listen/notify", "live updates can be delivered")
        if payload == "ping"
        else fail("listen/notify", f"unexpected payload {payload!r}")
    )


# ---------------------------------------------------------------- object storage
def cors_allows(
    rules: Sequence[Mapping[str, Any]], origin: str, method: str, headers: Iterable[str] = ()
) -> bool:
    """Whether a bucket's CORS rules let `origin` send `method` with `headers`."""
    wanted = {h.lower() for h in headers}
    for rule in rules:
        origins = rule.get("AllowedOrigins", [])
        if not any(o == "*" or fnmatch(origin, o) for o in origins):
            continue
        if method.upper() not in {m.upper() for m in rule.get("AllowedMethods", [])}:
            continue
        allowed = {h.lower() for h in rule.get("AllowedHeaders", [])}
        if "*" in allowed or wanted <= allowed:
            return True
    return False


def cors_checks(rules: Sequence[Mapping[str, Any]] | None, origins: Sequence[str]) -> list[Check]:
    if rules is None:
        return [
            fail(
                "storage cors",
                "the bucket has no CORS rules: uploads from the console are refused "
                "(infra/deploy/r2-cors.json)",
            )
        ]
    checks = []
    for origin in origins:
        put = cors_allows(rules, origin, "PUT", UPLOAD_HEADERS)
        get = cors_allows(rules, origin, "GET")
        if put and get:
            checks.append(ok("storage cors", f"{origin} may PUT uploads and GET media"))
        else:
            missing = ", ".join(
                m for m, allowed in (("PUT with upload headers", put), ("GET", get)) if not allowed
            )
            checks.append(
                fail("storage cors", f"{origin} may not {missing} (infra/deploy/r2-cors.json)")
            )
    return checks


async def storage_checks(s: Settings) -> list[Check]:
    from botocore.exceptions import ClientError

    from studio_core.assets.storage import S3ObjectStore

    store = S3ObjectStore.from_settings(s)
    key = f"preflight/{uuid.uuid4().hex}.txt"
    body = b"preflight"
    await store.put_bytes(key, body, content_type="text/plain")
    try:
        url = await store.presign_get(key, ttl_s=60)
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.get(url)
        checks = [
            ok("storage", "write, presigned read and delete work")
            if response.status_code == 200 and response.content == body
            else fail("storage", f"presigned GET answered {response.status_code}")
        ]
    finally:
        await store.delete(key)

    def read_cors() -> list[dict[str, Any]] | None:
        try:
            return list(store._client.get_bucket_cors(Bucket=store.bucket)["CORSRules"])  # type: ignore[arg-type]
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") == "NoSuchCORSConfiguration":
                return None
            raise

    try:
        rules = await asyncio.to_thread(read_cors)
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code", "error")
        return [
            *checks,
            warn(
                "storage cors", f"cannot read the bucket's CORS rules ({code}); check them by hand"
            ),
        ]
    return [*checks, *cors_checks(rules, s.cors_origins)]


# ---------------------------------------------------------------- Temporal
async def temporal_checks(s: Settings) -> list[Check]:
    from temporalio.api.enums.v1 import TaskQueueType
    from temporalio.api.taskqueue.v1 import TaskQueue
    from temporalio.api.workflowservice.v1 import DescribeTaskQueueRequest

    from studio_core.lab.launcher import connect_temporal

    client = await connect_temporal(s)
    checks = [ok("temporal", f"{s.temporal_address}, namespace {s.temporal_namespace}")]
    response = await client.workflow_service.describe_task_queue(
        DescribeTaskQueueRequest(
            namespace=s.temporal_namespace,
            task_queue=TaskQueue(name=s.temporal_task_queue),
            task_queue_type=TaskQueueType.TASK_QUEUE_TYPE_WORKFLOW,
        )
    )
    if response.pollers:
        checks.append(ok("worker", f"{len(response.pollers)} poller(s) on {s.temporal_task_queue}"))
    else:
        checks.append(
            warn("worker", f"no worker polls {s.temporal_task_queue} yet: generations would wait")
        )
    return checks


# ---------------------------------------------------------------- providers
def provider_checks(s: Settings) -> list[Check]:
    from studio_core.providers.registry import load_capabilities

    registry = load_capabilities(s.config_dir)
    configured = s.configured_secrets()
    include_fakes = s.studio_env != "prod"
    checks: list[Check] = []
    for kind, label, required in (
        ("image", "image models", True),
        ("video", "video models", True),
        ("voice", "voice models", False),
    ):
        models = [
            m.backend_id for m in registry.available(configured, include_fakes=False, kind=kind)
        ]
        if models:
            checks.append(ok(label, f"{', '.join(models)} (the first is the default)"))
        elif required:
            fakes = " — fakes only" if include_fakes else ""
            checks.append(
                fail(label, f"no real {kind} model: set META_MODEL_API_KEY or FAL_KEY{fakes}")
            )
        else:
            checks.append(
                warn(
                    label,
                    "no voice model: characters stay silent; set FAL_KEY (or ELEVENLABS_API_KEY)",
                )
            )
    checks.append(
        ok("claude", f"ANTHROPIC_API_KEY set; art director {s.agent_models.art_director}")
        if s.anthropic_api_key
        else fail(
            "claude", "ANTHROPIC_API_KEY missing: profiles, Claude's panel and the judge answer 503"
        )
    )
    checks.append(
        ok("identity embedder", "Modal tokens set (deploy infra/modal/embed.py once)")
        if s.modal_token_id and s.modal_token_secret
        else warn("identity embedder", "no Modal tokens: capsules report coverage, not identity")
    )
    return checks


# ---------------------------------------------------------------- report
def media_check(result: health.ServiceCheck, slow_s: float) -> Check:
    """The pipeline run of health.check_ffmpeg: a failure fails, a slow success warns."""
    if not result.ok:
        return fail(result.name, result.detail)
    if result.latency_ms > slow_s * 1000:
        return warn(
            result.name,
            f"{result.detail} — slow: {result.latency_ms / 1000:.1f}s (above {slow_s:.0f}s)",
        )
    return ok(result.name, f"{result.detail} — {result.latency_ms / 1000:.1f}s")


async def run(s: Settings) -> list[Check]:
    media = load_assets_config(s.config_dir).media
    basics = await asyncio.gather(health.check_ffmpeg(media))
    groups = await asyncio.gather(
        guarded("database", lambda: database_checks(s.database_url)),
        guarded("storage", lambda: storage_checks(s)),
        guarded("temporal", lambda: temporal_checks(s)),
    )
    checks = settings_checks(s)
    for group in groups:
        checks.extend(group)
    checks.extend(media_check(b, media.selfcheck_slow_s) for b in basics)
    checks.extend(provider_checks(s))
    return checks


def report(checks: Sequence[Check]) -> int:
    width = max(len(c.name) for c in checks)
    for c in checks:
        print(f"{c.level.upper():<4} {c.name:<{width}}  {c.detail}")
    failed = sum(c.level == "fail" for c in checks)
    warned = sum(c.level == "warn" for c in checks)
    print(f"\n{len(checks) - failed - warned} ok, {warned} warning(s), {failed} failure(s)")
    return 1 if failed else 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--env-file", type=Path, help="read the settings from this file too")
    args = parser.parse_args(argv)
    try:
        settings = load_settings(_env_file=args.env_file) if args.env_file else load_settings()
    except ConfigError as exc:
        print(f"FAIL settings  {exc}")
        return 1
    return report(asyncio.run(run(settings)))


if __name__ == "__main__":
    sys.exit(main())
