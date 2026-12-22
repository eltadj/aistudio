"""Request and response bodies of the production routes: episodes, shots, clips, takes."""

from __future__ import annotations

from collections.abc import Mapping
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from services.api.schemas import (
    AssetOut,
    EstimateOut,
    PlannedReferenceOut,
    ReferenceLimitsOut,
    ReferenceProblemOut,
)
from studio_core.db import models
from studio_core.ir.generation import Aspect
from studio_core.ir.lab import ReferenceOverride
from studio_core.lab.references import tags_by_asset
from studio_core.production.compile import CompiledUnit


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ReferenceOverridesIn(_In):
    overrides: list[ReferenceOverride] = Field(
        max_length=50, description="All the changes of the person, in order; empty takes them back"
    )


class UnitOut(BaseModel):
    """A clip of an episode: what it holds, and exactly what its model would be asked for."""

    id: UUID
    episode_id: UUID
    key: str
    shots: list[str] = Field(description="Its shots, in order (ep14.sh04)")
    status: str
    duration_s: int
    aspect: Aspect
    backend_id: str
    prompt: str = Field(description="The provider's text, tags placed")
    cache_key: str = Field(description="Changes when, and only when, the request would")
    references: list[PlannedReferenceOut]
    problems: list[ReferenceProblemOut]
    limits: ReferenceLimitsOut
    overrides: list[ReferenceOverride]
    planner_version: str
    estimate: EstimateOut | None = Field(
        description="What making it would cost; none while a reference stands in the way"
    )

    @classmethod
    def of(
        cls,
        compiled: CompiledUnit,
        assets: Mapping[UUID, models.Asset],
        names: Mapping[UUID, str],
        limits: ReferenceLimitsOut,
        estimate: EstimateOut | None,
    ) -> UnitOut:
        row, unit, plan = compiled.row, compiled.unit, compiled.plan
        tags = tags_by_asset(plan.references)
        return cls(
            id=row.id,
            episode_id=row.episode_id,
            key=row.key,
            shots=unit.shot_ids,
            status=row.status,
            duration_s=unit.duration_s,
            aspect=unit.aspect,
            backend_id=row.backend_id,
            prompt=compiled.spec.prompt,
            cache_key=row.cache_key,
            references=[
                PlannedReferenceOut(
                    reference=r,
                    tag=tags[r.item.asset_id],
                    asset=AssetOut.of(assets[r.item.asset_id]),
                    entity_name=names.get(r.item.entity.entity_id) if r.item.entity else None,
                )
                for r in plan.references
            ],
            problems=[
                ReferenceProblemOut(
                    code=p.code, message=p.message, blocking=p.blocking, entity_id=p.entity_id
                )
                for p in plan.problems
            ],
            limits=limits,
            overrides=[ReferenceOverride.model_validate(o) for o in row.reference_overrides],
            planner_version=plan.planner_version,
            estimate=estimate,
        )
