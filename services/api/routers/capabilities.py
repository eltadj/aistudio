"""Model catalog for the Lab's model picker (docs/plan.md, sections 10 and 16; M3-11)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from services.api.deps import SettingsDep, require_user
from services.api.schemas import ModelOut
from studio_core.providers.base import BackendKind
from studio_core.providers.registry import CapabilityRegistry

router = APIRouter(tags=["capabilities"], dependencies=[Depends(require_user)])


@router.get("/capabilities", response_model=list[ModelOut])
async def list_capabilities(
    request: Request, settings: SettingsDep, kind: BackendKind | None = None
) -> list[ModelOut]:
    """Models that can run here, with their adjustable parameters, limits and cost formula.

    A real back end is listed only when its secret is configured; the fakes are listed in
    every environment but production."""
    registry: CapabilityRegistry = request.app.state.capabilities
    models = registry.available(
        settings.configured_secrets(), include_fakes=settings.studio_env != "prod", kind=kind
    )
    return [ModelOut.of(m, registry.prices) for m in models]
