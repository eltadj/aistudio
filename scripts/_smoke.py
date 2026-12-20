"""Shared plumbing of the real smoke scripts (M3-08): one paid call per provider, by hand.

Each call follows the production path: the request is built from a GenerationSpec, shown with
its estimate before anything is spent, written to disk with its sha256 before it is sent
(hard rule 7), reserved through BudgetGuard in the `system` scope (rule 2), and every output
is copied to the object store at once (rule 6). Needs the local stack (docker compose, `uv run
alembic upgrade head`) and the provider's key in the environment or `.env`.

Never imported by tests: tests use fakes and cassettes (rule 1).
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import sys
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from studio_core.assets import AssetService, S3ObjectStore, StoredAsset, store_outputs
from studio_core.config import AssetsConfig, load_assets_config, load_budget_config
from studio_core.db import models
from studio_core.db.session import Database
from studio_core.errors import ConfigError
from studio_core.ir.generation import ReferenceItem, RefRole
from studio_core.ir.lab import SpecReference
from studio_core.media import MediaTools
from studio_core.providers.base import (
    ModelCapabilities,
    ProviderRequest,
    ResolvedImage,
    ResolvedReference,
)
from studio_core.providers.budget import BudgetGuard, Estimate
from studio_core.providers.registry import CapabilityRegistry, load_capabilities
from studio_core.settings import Settings, load_settings

MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}


def arguments(description: str, default_backend: str, max_usd: float) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--backend", default=default_backend, help="capabilities.yaml entry")
    parser.add_argument(
        "--max-usd", type=float, default=max_usd, help="refuse a larger estimate (%(default)s $)"
    )
    parser.add_argument("--yes", action="store_true", help="do not ask before spending")
    parser.add_argument(
        "--dry-run", action="store_true", help="build and show the request, send nothing"
    )
    parser.add_argument("--out", type=Path, default=Path(".data/smoke"), help="output folder")
    return parser


@dataclass
class Checks:
    """PASS/FAIL lines; the script exits 1 if any check failed."""

    failed: list[str] = field(default_factory=list)
    lines: list[str] = field(default_factory=list)  # every check, in order

    def check(self, ok: bool, what: str) -> None:
        print(f"  {'PASS' if ok else 'FAIL'}  {what}")
        self.lines.append(what)
        if not ok:
            self.failed.append(what)

    @property
    def exit_code(self) -> int:
        return 1 if self.failed else 0


@dataclass
class Smoke:
    settings: Settings
    registry: CapabilityRegistry
    db: Database
    store: S3ObjectStore
    assets_config: AssetsConfig
    guard: BudgetGuard
    folder: Path
    dry_run: bool = False

    @classmethod
    @asynccontextmanager
    async def open(cls, name: str, out: Path, *, dry_run: bool = False) -> AsyncIterator[Smoke]:
        settings = load_settings()
        db = Database(settings.database_url, pool_size=2)
        folder = out / f"{name}-{datetime.now(UTC):%Y%m%dT%H%M%SZ}"
        folder.mkdir(parents=True, exist_ok=True)
        try:
            yield cls(
                settings=settings,
                registry=load_capabilities(settings.config_dir),
                db=db,
                store=S3ObjectStore.from_settings(settings),
                assets_config=load_assets_config(settings.config_dir),
                guard=BudgetGuard(db, load_budget_config(settings.config_dir)),
                folder=folder,
                dry_run=dry_run,
            )
        finally:
            await db.dispose()

    def backend(self, backend_id: str, kind: str) -> tuple[Any, ModelCapabilities]:
        """The real adapter, built with its key from the settings."""
        caps = self.registry.get(backend_id)
        if caps.kind != kind or caps.is_fake or caps.secret is None:
            raise ConfigError(f"{backend_id} is not a real {kind} back end")
        key = getattr(self.settings, caps.secret.lower())
        if key is None and self.dry_run:
            key = "dry-run-no-key"  # build() is pure: nothing is sent in a dry run
        if key is None:
            raise ConfigError(f"{caps.secret} is not set (environment or .env)")
        return self.registry.build(backend_id, api_key=key), caps

    @asynccontextmanager
    async def assets(self) -> AsyncIterator[AssetService]:
        async with self.db.session() as session:
            yield AssetService(
                session,
                self.store,
                self.assets_config,
                presign_ttl_s=self.settings.s3_presign_ttl_s,
                media=MediaTools(self.assets_config.media),
            )

    async def _picture(self, path: Path) -> tuple[models.Asset, str]:
        """A local picture stored as an asset, and the data URL the provider receives (the
        local object store is not reachable from the provider)."""
        mime = MIME.get(path.suffix.lower())
        if mime is None:
            raise ConfigError(f"{path}: expected a PNG, JPEG or WebP picture")
        data = await asyncio.to_thread(path.read_bytes)
        async with self.assets() as assets:
            stored = (await assets.put(data, mime=mime, meta={"smoke_input": path.name})).asset
        return stored, f"data:{mime};base64,{base64.b64encode(data).decode()}"

    async def source(self, path: Path) -> ResolvedImage:
        """The source picture of an edit."""
        stored, url = await self._picture(path)
        if stored.width is None or stored.height is None:
            raise ConfigError(f"{path}: size unknown (ffprobe failed)")
        return ResolvedImage(
            asset_id=stored.id, sha256=stored.sha256, url=url,
            width=stored.width, height=stored.height,
        )  # fmt: skip

    async def reference(self, path: Path, label: str) -> tuple[SpecReference, ResolvedReference]:
        """An identity reference (@Image1) from a local picture."""
        stored, url = await self._picture(path)
        item = ReferenceItem(
            asset_id=stored.id,
            sha256=stored.sha256,
            media="image",
            role=RefRole.IDENTITY,
            label=label,
            reason="smoke reference",
        )
        return SpecReference(item=item, source="manual", scope="temporary"), ResolvedReference(
            item=item, url=url
        )

    async def estimate_and_confirm(
        self, request: ProviderRequest, max_usd: float, yes: bool
    ) -> Estimate:
        """Show the exact request and its estimate, write it to disk, then ask."""
        estimate = await self.guard.estimate(
            request, scope="system", confirm_above_usd=Decimal(str(max_usd))
        )
        shown = _redacted(request.body)
        print(json.dumps(shown, indent=2, ensure_ascii=False)[:4000])
        print(f"request sha256 {request.request_hash}")
        print(f"estimate {estimate.usd} $ (limit {max_usd} $); daily cap left "
              f"{estimate.caps[-1].remaining_usd} $")  # fmt: skip
        (self.folder / "request.json").write_text(
            json.dumps(
                {
                    "backend_id": request.backend_id,
                    "request_hash": request.request_hash,
                    "estimated_cost_usd": request.estimated_cost_usd,
                    "body": shown,
                },
                indent=2,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        if self.dry_run:
            raise SystemExit(f"dry run: {self.folder / 'request.json'} written, nothing sent")
        if estimate.usd > Decimal(str(max_usd)):
            raise SystemExit(f"estimate {estimate.usd} $ is above --max-usd {max_usd} $")
        if estimate.blocking is not None:
            raise SystemExit(f"the {estimate.blocking.scope} cap would be exceeded")
        answer = "y" if yes else await asyncio.to_thread(input, "Spend it? [y/N] ")
        if answer.strip().lower() not in ("y", "yes"):
            raise SystemExit("cancelled, nothing spent")
        return estimate

    async def store_outputs(
        self, request: ProviderRequest, paths: Sequence[Path]
    ) -> list[StoredAsset]:
        async with self.assets() as assets:
            stored = await store_outputs(assets, request, paths)
        for s in stored:
            a = s.asset
            print(f"  stored {a.kind} {a.sha256[:12]} {a.mime} {a.bytes} B "
                  f"{a.width}x{a.height} {a.duration_ms} ms")  # fmt: skip
        return stored


def _redacted(value: Any) -> Any:
    """The body with data URLs shortened, for the console and request.json (the sha256 is
    computed on the full body)."""
    if isinstance(value, dict):
        return {k: _redacted(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_redacted(v) for v in value]
    if isinstance(value, str) and value.startswith("data:") and len(value) > 80:
        return f"{value[:40]}…({len(value)} chars)"
    return value


def fail(message: str) -> int:
    print(message, file=sys.stderr)
    return 2
