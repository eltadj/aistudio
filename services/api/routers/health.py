"""GET /api/v1/health: database, storage, Temporal and configured providers.
GET /api/v1/version: the release the API runs, without touching any service (ST-04)."""

from __future__ import annotations

import asyncio
from typing import Literal

from fastapi import APIRouter, Response
from pydantic import BaseModel

from services.api.deps import SettingsDep
from studio_core import __version__, health

router = APIRouter(tags=["health"])


class CheckResult(BaseModel):
    ok: bool
    detail: str
    latency_ms: int


class HealthReport(BaseModel):
    status: Literal["ok", "degraded"]
    version: str
    release: str | None
    checks: dict[str, CheckResult]
    providers: list[str]


class VersionOut(BaseModel):
    version: str
    release: str | None = None  # commit deployed (STUDIO_RELEASE), None outside a deploy


@router.get("/version", response_model=VersionOut, summary="Release the API runs")
async def get_version(settings: SettingsDep) -> VersionOut:
    """Cheap and public: the deploy workflow waits for it, the console compares its own."""
    return VersionOut(version=__version__, release=settings.studio_release)


@router.get("/health", response_model=HealthReport, summary="Service health")
async def get_health(settings: SettingsDep, response: Response) -> HealthReport:
    results = await asyncio.gather(
        health.check_database(settings.database_url, timeout_s=3),
        health.check_storage(
            settings.s3_endpoint_url,
            settings.s3_access_key_id,
            settings.s3_secret_access_key.get_secret_value(),
            settings.s3_bucket,
            settings.s3_region,
            timeout_s=3,
        ),
        health.check_temporal(
            settings.temporal_address,
            settings.temporal_namespace,
            settings.temporal_api_key.get_secret_value() if settings.temporal_api_key else None,
            timeout_s=3,
        ),
    )
    checks = {
        r.name: CheckResult(ok=r.ok, detail=r.detail, latency_ms=r.latency_ms) for r in results
    }
    providers = [
        name
        for name, key in (
            ("anthropic", settings.anthropic_api_key),
            ("meta", settings.meta_model_api_key),
            ("fal", settings.fal_key),
            ("elevenlabs", settings.elevenlabs_api_key),
            ("modal", settings.modal_token_id),
        )
        if key is not None
    ]
    ok = all(c.ok for c in checks.values())
    if not ok:
        response.status_code = 503
    return HealthReport(
        status="ok" if ok else "degraded",
        version=__version__,
        release=settings.studio_release,
        checks=checks,
        providers=providers,
    )
