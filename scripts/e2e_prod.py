"""The studio as it runs in production, on this machine and without a paid call (ST-05).

    uv run python scripts/e2e_prod.py [--port 8223]

Same entry points and settings as the deployed image (`infra/deploy/Dockerfile`, `fly.toml`):
`STUDIO_ENV=prod` (no fake back end, no dev route), migrations first, then the API and the
worker in two processes. The keys are those of the live studio, Claude and fal (neither
ElevenLabs nor Modal), and those of the distribution, Buffer and Zernio. The real adapters build
and read the real requests; only the HTTP transport is replaced by recorded answers
(`scripts/recorded_providers.py`, `scripts/recorded_networks.py`): nothing is ever published.

The database (`studio_e2e_prod` on the compose Postgres) is dropped and created at each start:
a creator's first evening begins with an empty studio. Playwright starts this script and a
compiled console (`pnpm --filter web e2e:prod`).
"""

from __future__ import annotations

import argparse
import asyncio
import dataclasses
import os
import signal
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import psycopg
from psycopg import sql
from sqlalchemy.engine import make_url

if TYPE_CHECKING:
    import httpx

    from studio_core.distribution.publishers import Publishers
    from studio_core.lab.backends import BackendPool
    from studio_core.perception.speech import FalTranscriber
    from studio_core.settings import Settings

ROOT = Path(__file__).resolve().parents[1]
DATABASE = "studio_e2e_prod"
DEFAULT_DB = f"postgresql+psycopg://studio:studio@localhost:5432/{DATABASE}"
CREATOR = "creator@example.com"
JOURNAL = "RECORDED_FAL_JOURNAL"
ENV = {
    "STUDIO_ENV": "prod",
    "S3_ENDPOINT_URL": "http://localhost:9000",
    "S3_ACCESS_KEY_ID": "studio",
    "S3_SECRET_ACCESS_KEY": "studio-secret",
    "S3_BUCKET": "studio",
    "TEMPORAL_ADDRESS": "localhost:7233",
    "API_JWT_SECRET": "e2e-api-jwt-secret-not-for-production-0123456789",
    "ALLOWED_EMAILS": CREATOR,
    # Present so that the models are offered, as with the live keys; never sent anywhere.
    "ANTHROPIC_API_KEY": "recorded",
    "FAL_KEY": "recorded",
    # Those the recorded networks take (`BufferWorld.key`, `ZernioWorld.key`).
    "BUFFER_API_KEY": "bk-test",
    "ZERNIO_API_KEY": "zk-test",
    "ZERNIO_WEBHOOK_SECRET": "whsec_cmVjb3JkZWQ=",
}
# Never read from the machine this runs on: a real key must not reach this process.
UNSET = (
    "META_MODEL_API_KEY",
    "ELEVENLABS_API_KEY",
    "MODAL_TOKEN_ID",
    "MODAL_TOKEN_SECRET",
    "ANTHROPIC_BASE_URL",
)


def fresh_database(url: str) -> None:
    target = make_url(url)
    if target.database != DATABASE:
        raise SystemExit(f"refused: this script only drops {DATABASE}, not {target.database}")
    admin = target.set(drivername="postgresql", database="postgres")
    with psycopg.connect(admin.render_as_string(hide_password=False), autocommit=True) as conn:
        name = sql.Identifier(DATABASE)
        conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(name))
        conn.execute(sql.SQL("CREATE DATABASE {}").format(name))


def journal() -> Path:
    """Where the recorded fal of the worker writes what it billed, for the API to read."""
    return Path(os.environ[JOURNAL])


def recorded_pool(settings: Settings, transport: httpx.AsyncBaseTransport) -> BackendPool:
    """The production pool (services/worker/main.py), its adapters on the recorded transport."""
    import httpx

    from studio_core.config import load_assets_config
    from studio_core.lab.backends import BackendPool
    from studio_core.media import MediaTools
    from studio_core.providers.registry import load_capabilities

    return BackendPool(
        load_capabilities(settings.config_dir),
        include_fakes=False,
        secret=lambda name: getattr(settings, name.lower(), None),
        media=MediaTools(load_assets_config(settings.config_dir).media),
        client=httpx.AsyncClient(transport=transport, timeout=60),
    )


def recorded_ear(settings: Settings, transport: httpx.AsyncBaseTransport) -> FalTranscriber:
    """Who writes down the lines of the clips, on the recorded transport."""
    import httpx

    from studio_core.config import load_qc_config
    from studio_core.perception.speech import FalTranscriber
    from studio_core.providers.pricing import load_prices

    return FalTranscriber(
        load_qc_config(settings.config_dir).speech,
        load_prices(settings.config_dir),
        api_key=settings.fal_key,
        client=httpx.AsyncClient(transport=transport, timeout=60),
    )


def recorded_networks(settings: Settings) -> Publishers:
    """Buffer and Zernio on recorded answers. Each process has its own: the API reads the
    accounts, the worker publishes. Facebook refuses the first post it gets, and takes the next."""
    from recorded_networks import BufferWorld, ZernioWorld

    from studio_core.clients import open_publishers
    from studio_core.config import load_distribution_config

    config = load_distribution_config(settings.config_dir)
    # A post is followed within seconds: nothing else of the delivery changes.
    delivery = config.delivery.model_copy(
        update={"retry_s": 1, "first_look_s": 1, "slowest_look_s": 2}
    )
    together = config.providers["buffer"].model_copy(update={"together_s": 1})
    providers = {**config.providers, "buffer": together}
    buffer, zernio = BufferWorld(), ZernioWorld()
    zernio.troubles["facebook"] = ["refused"]
    return open_publishers(
        settings,
        config.model_copy(update={"delivery": delivery, "providers": providers}),
        {"buffer": buffer.transport(), "zernio": zernio.transport()},
    )


async def worker() -> None:
    """`services.worker.main` with the recorded transport."""
    from e2e_api import e2e_llm
    from recorded_providers import RecordedFal, recorded_claude

    from services.worker.main import build_worker, studio_deps
    from studio_core.assets import S3ObjectStore
    from studio_core.config import load_llm_config
    from studio_core.db.session import Database
    from studio_core.lab.launcher import connect_temporal
    from studio_core.logging import configure_logging
    from studio_core.settings import load_settings

    settings = load_settings()
    configure_logging(settings.log_level, json=settings.log_json, secrets=settings.secret_values())
    db = Database(settings.database_url, pool_size=settings.database_pool_size)
    stop = asyncio.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        asyncio.get_running_loop().add_signal_handler(sig, stop.set)
    try:
        claude = recorded_claude(e2e_llm(), load_llm_config(settings.config_dir))
        store = S3ObjectStore.from_settings(settings)
        deps = studio_deps(settings, db, store, llm=claude, publishers=recorded_networks(settings))
        assert deps.media is not None
        fal = RecordedFal(deps.backends.registry, deps.media, journal=journal())
        deps = dataclasses.replace(
            deps, backends=recorded_pool(settings, fal), transcriber=recorded_ear(settings, fal)
        )
        client = await connect_temporal(settings)
        async with build_worker(client, settings.temporal_task_queue, deps):
            await stop.wait()
    finally:
        await db.dispose()


def api(host: str, port: int) -> None:
    """`services.api.main` with the recorded answers of Claude, fal, Buffer and Zernio."""
    import httpx
    import uvicorn
    from e2e_api import e2e_llm
    from recorded_providers import RecordedFal, recorded_claude

    from services.api.main import create_app
    from studio_core.config import load_assets_config, load_llm_config
    from studio_core.costs import FalPlatform
    from studio_core.media import MediaTools
    from studio_core.providers.registry import load_capabilities
    from studio_core.settings import load_settings

    settings = load_settings()
    claude = recorded_claude(e2e_llm(), load_llm_config(settings.config_dir))
    media = MediaTools(load_assets_config(settings.config_dir).media)
    fal = RecordedFal(load_capabilities(settings.config_dir), media, journal=journal())
    platform = FalPlatform(settings.fal_key, client=httpx.AsyncClient(transport=fal))
    networks = recorded_networks(settings)
    app = create_app(assist_llm=claude, fal_platform=platform, publishers=networks)
    uvicorn.run(app, host=host, port=port, log_level="info")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8223)
    parser.add_argument("--role", choices=("all", "worker"), default="all")
    args = parser.parse_args(argv)

    os.chdir(ROOT)
    sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
    if args.role == "worker":
        asyncio.run(worker())
        return 0

    for name in UNSET:
        os.environ.pop(name, None)
    url = os.environ.get("E2E_PROD_DATABASE_URL", DEFAULT_DB)
    # A queue of its own: no worker of another run can take its tasks.
    queue = f"studio-e2e-prod-{os.getpid()}"
    os.environ.update(ENV, DATABASE_URL=url, TEMPORAL_TASK_QUEUE=queue)
    # uvicorn raises the signal again once it is done: the worker must still be stopped.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    fresh_database(url)
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], check=True)
    with tempfile.NamedTemporaryFile(prefix="recorded-fal-", suffix=".jsonl") as billed:
        os.environ[JOURNAL] = billed.name
        process = subprocess.Popen([sys.executable, __file__, "--role", "worker"])
        try:
            api(args.host, args.port)
        finally:
            process.terminate()
            process.wait(10)
    return 0


if __name__ == "__main__":
    sys.exit(main())
