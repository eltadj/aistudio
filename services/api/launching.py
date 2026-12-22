"""Starting generations launched together (a character sheet, spoken lines): their rows are
committed, then CharacterSheetWorkflow runs them one after the other."""

from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from services.api.idempotency import Idempotency
from studio_core.db import models
from studio_core.errors import BudgetExceeded, OrchestratorUnavailable
from studio_core.lab.jobs import announce
from studio_core.lab.launcher import GenerationLauncher
from studio_core.lab.orchestration import GenerationFailure
from studio_core.lab.runner import GenerationRunner
from studio_core.logging import get_logger
from studio_core.providers.budget import Estimate

log = get_logger("api.launching")


def check_launch(estimate: Estimate, confirm_usd: float | None) -> None:
    """409 when the total needs a confirmation it did not get, or goes past a cap."""
    estimate.check_confirmation(confirm_usd)
    if (cap := estimate.blocking) is not None:
        raise BudgetExceeded(
            f"{cap.scope} cap: {estimate.usd} $ asked, {cap.remaining_usd} $ left",
            scope=cap.scope,
            requested_usd=str(estimate.usd),
            remaining_usd=str(cap.remaining_usd),
        )


async def start_together(
    launch_id: UUID,
    generations: Sequence[models.Generation],
    *,
    session: AsyncSession,
    launcher: GenerationLauncher,
    runner: GenerationRunner,
    idem: Idempotency,
) -> None:
    """Announces the jobs, commits, then starts the workflow. If it cannot start, the
    generations fail with that reason and the key is forgotten, so that the same launch can be
    asked again."""
    await announce(session, generations)
    await session.commit()  # the workflow reads the rows: they must exist before the start
    try:
        await launcher.start_sheet(launch_id, [g.id for g in generations])
    except OrchestratorUnavailable as exc:
        await session.execute(
            delete(models.IdempotencyKey).where(
                models.IdempotencyKey.principal == idem.principal,
                models.IdempotencyKey.key == idem.key,
            )
        )
        await session.commit()
        for generation in generations:
            await runner.finish(
                generation.id,
                "failed",
                GenerationFailure(code=exc.code, message=exc.detail, retryable=True),
            )
        log.warning("lab.launch_failed", launch_id=str(launch_id), detail=exc.detail)
        raise
