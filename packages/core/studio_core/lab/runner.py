"""The steps of a Lab generation, each one an activity of LabGenerationWorkflow
(docs/plan.md, section 12; hard rules 2, 6 and 7).

    prepare  resolve the references, build, write request + request_hash, reserve
    submit   video: submit on the reservation, record provider_job_id
    poll     video: one status read
    collect  video: download, store as an asset (probe, thumbnail)
    run      image, audio: the synchronous call on the reservation, outputs stored
    settle   actual cost settled, status completed
    finish   failed, cancelled or budget_blocked: the reservation released (or settled
             at what the provider billed), the reason written

Every step can run again after a crash: it reads what is already written (a request, a job
id, outputs, a closed reservation) before acting. Paid calls go through BudgetGuard; every
output is copied to the object store as soon as the provider hands it over. Each change of
state is published on the stream (`generation.updated`, `output.added`).
"""

from __future__ import annotations

import asyncio
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.assets import AssetService, ObjectStore, store_outputs
from studio_core.config import AssetsConfig, SheetChecksConfig
from studio_core.db import models
from studio_core.db.session import Database
from studio_core.errors import InvalidInput, InvalidStateTransition, MediaError, NotFound
from studio_core.ir.lab import GenerationSpec
from studio_core.lab.backends import Backend, BackendPool
from studio_core.lab.generations import billing_units, build_request, stored_request
from studio_core.lab.jobs import (
    failure_reason,
    first_output_thumbnail,
    job_context,
    job_update,
)
from studio_core.lab.orchestration import GenerationFailure, PreparedGeneration
from studio_core.lab.resolve import as_sent, cut_to, resolve_references
from studio_core.lab.sheet_checks import Raster, analyse, duplicates, fit
from studio_core.logging import get_logger
from studio_core.media import MediaTools
from studio_core.production.take_state import follow_job
from studio_core.providers.base import (
    JobHandle,
    JobState,
    ProviderBilling,
    ProviderRequest,
    ReportsBilling,
    ResolvedVideo,
    VideoBackend,
)
from studio_core.providers.budget import Basis, BudgetGuard, Reservation
from studio_core.realtime import JobStatus, StreamEvent, job_event, publish

# Kinds whose sheet images may hold several separate drawings: a place, an object beside a hand.
SEVERAL_AREAS = frozenset({"location", "prop"})
log = get_logger("lab.runner")

FINISHED = ("completed", "failed", "cancelled", "budget_blocked")
Ending = Literal["failed", "cancelled", "budget_blocked"]


def _only_cell(sheet: dict[str, Any] | None) -> tuple[str, str] | None:
    """The cell a sheet generation was made for; None for an old sheet of several cells."""
    cells = (sheet or {}).get("cells", [])
    return (str((sheet or {}).get("set")), str(cells[0].get("key"))) if len(cells) == 1 else None


@dataclass(frozen=True)
class Billed:
    """What a settlement records: the amount, what it rests on, the provider's request id."""

    usd: Decimal
    basis: Basis
    request_id: str | None


@dataclass
class LabDeps:
    db: Database
    store: ObjectStore
    assets_config: AssetsConfig
    guard: BudgetGuard
    backends: BackendPool
    presign_ttl_s: int
    media: MediaTools | None = None  # probes outputs and makes their thumbnails
    sheet_checks: SheetChecksConfig = field(default_factory=SheetChecksConfig)
    in_set_sheets: Sequence[str] = ()  # sheets whose images have a whole set in them (ST-41)


class GenerationRunner:
    def __init__(self, deps: LabDeps) -> None:
        self.deps = deps

    # ------------------------------------------------------------------ helpers
    async def _load(
        self, s: AsyncSession, generation_id: UUID, *, lock: bool = False
    ) -> models.Generation:
        stmt = select(models.Generation).where(models.Generation.id == generation_id)
        found = await s.scalar(stmt.with_for_update() if lock else stmt)
        if found is None:
            raise NotFound(f"generation {generation_id} not found")
        return found

    def _assets(self, s: AsyncSession) -> AssetService:
        return AssetService(
            s,
            self.deps.store,
            self.deps.assets_config,
            presign_ttl_s=self.deps.presign_ttl_s,
            media=self.deps.media,
        )

    async def _output_count(self, s: AsyncSession, generation_id: UUID) -> int:
        o = models.GenerationOutput
        return int(
            await s.scalar(select(func.count()).where(o.generation_id == generation_id)) or 0
        )

    async def _publish(
        self,
        s: AsyncSession,
        gen: models.Generation,
        status: JobStatus,
        *,
        reason: str | None = None,
        done: int | None = None,
        thumbnail_asset_id: UUID | None = None,
    ) -> None:
        update = job_update(
            gen,
            status,
            context=await job_context(s, gen),
            reason=reason,
            done=done,
            thumbnail_asset_id=thumbnail_asset_id,
        )
        await publish(s, job_event(gen.universe_id, update))
        await follow_job(s, gen)

    def _handle(self, gen: models.Generation) -> JobHandle:
        if gen.provider_job_id is None or gen.submitted_at is None:
            raise InvalidStateTransition(f"generation {gen.id} was never submitted")
        return JobHandle(
            backend_id=gen.backend_id,
            provider_job_id=gen.provider_job_id,
            submitted_at=gen.submitted_at,
        )

    async def _reservation(self, generation_id: UUID) -> Reservation:
        reservation = await self.deps.guard.outstanding(generation_id=generation_id)
        if reservation is None:
            raise InvalidStateTransition(f"generation {generation_id} has no open reservation")
        return reservation

    def _billed(self, gen: models.Generation, backend: Backend, reservation: Reservation) -> Billed:
        """What a finished call cost: the fake's own count when it keeps one, the amount the
        provider reported (`generations.billing`), else the estimate that was reserved."""
        cost_of = getattr(backend, "cost_of", None)
        if cost_of is not None:
            if isinstance(backend, VideoBackend):
                usd = Decimal(str(cost_of(self._handle(gen))))
            else:
                usd = Decimal(str(cost_of(stored_request(gen, reservation.usd))))
            return Billed(usd, "fake", None)
        billing = ProviderBilling.model_validate(gen.billing or {})
        request_id = billing.request_id or gen.provider_job_id
        if billing.usd is not None:
            return Billed(Decimal(str(billing.usd)), "provider", request_id)
        return Billed(reservation.usd, "estimate", request_id)

    async def _store(
        self, generation_id: UUID, request: ProviderRequest, paths: Sequence[Path]
    ) -> int:
        """Copy the provider's files into the object store (hard rule 6), one output each."""
        async with self.deps.db.session() as s:
            stored = await store_outputs(self._assets(s), request, paths)
            gen = await self._load(s, generation_id, lock=True)
            if existing := await self._output_count(s, generation_id):
                return existing  # an earlier attempt stored them
            # A sheet's cell i gives its metadata to output i (ADR 0005); its composition is
            # read before a person gives it a cell (ADR 0008). In a shot of an episode, several
            # people are no mistake.
            cells = (gen.sheet or {}).get("cells", [])
            rows = [
                models.GenerationOutput(
                    generation_id=gen.id,
                    index=i,
                    asset_id=item.asset.id,
                    attrs=dict(cells[i].get("attrs", {})) if i < len(cells) else {},
                    scores=await self._composition(s, gen, item.asset, path)
                    if gen.sheet and gen.episode_id is None and gen.media == "image"
                    else {},
                )
                for i, (item, path) in enumerate(zip(stored, paths, strict=True))
            ]
            s.add_all(rows)
            await s.flush()
            for row, item in zip(rows, stored, strict=True):
                await publish(
                    s,
                    StreamEvent(
                        type="output.added",
                        universe_id=gen.universe_id,
                        data={
                            "generation_id": str(gen.id),
                            "exploration_id": str(gen.exploration_id)
                            if gen.exploration_id
                            else None,
                            "output_id": str(row.id),
                            "asset_id": str(item.asset.id),
                            "index": row.index,
                            "media": gen.media,
                        },
                    ),
                )
            await self._publish(s, gen, "running", done=len(rows))
        log.info("lab.outputs_stored", generation_id=str(generation_id), outputs=len(rows))
        return len(rows)

    async def _composition(
        self, s: AsyncSession, gen: models.Generation, asset: models.Asset, path: Path
    ) -> dict[str, Any]:
        """`scores["composition"]` of a sheet image: subjects across and down, and the
        earlier image of another cell it nearly copies. Empty when it cannot be read: a
        check never fails a generation."""
        media, config = self.deps.media, self.deps.sheet_checks
        if media is None or not asset.width or not asset.height:
            return {}
        width, height = fit(asset.width, asset.height, config.side_px)
        try:
            raster = Raster(width, height, await media.raster(path, width, height))
        except (MediaError, ValueError) as exc:
            log.warning("lab.composition_unread", generation_id=str(gen.id), error=str(exc))
            return {}
        found = analyse(raster, config).to_json()
        if found.get("suspect") == "several" and gen.exploration_id is not None:
            exploration = await s.get(models.Exploration, gen.exploration_id)
            if exploration is not None and exploration.kind in SEVERAL_AREAS:
                found["suspect"] = None  # several drawn areas are no second figure there
        here = _only_cell(gen.sheet)
        if here and here[0] in self.deps.in_set_sheets:
            found["suspect"] = None  # a window or a lamp is no second figure, nor a panel
        g, o = models.Generation, models.GenerationOutput
        earlier = await s.execute(
            select(o.id, o.scores, g.sheet)
            .join(g, g.id == o.generation_id)
            .where(
                g.exploration_id == gen.exploration_id,
                g.sheet.is_not(None),
                o.scores.has_key("composition"),
            )
            .order_by(o.created_at)
        )
        found["duplicate_of"] = next(
            (
                str(row.id)
                for row in earlier
                # Two versions of one cell are alike by nature (ST-25).
                if not (here and here == _only_cell(row.sheet))
                and duplicates(found, row.scores["composition"], config)
            ),
            None,
        )
        return {"composition": found}

    async def _cut_source(self, generation_id: UUID) -> str | None:
        """The clip to change, cut to the frame of the model that receives it when another one
        made it: where it is stored. None: it goes as it is."""
        async with self.deps.db.session() as s:
            gen = await self._load(s, generation_id)
            if gen.status != "queued" or gen.media != "video" or self.deps.media is None:
                return None
            caps = self.deps.backends.capabilities(gen.backend_id)
            spec = GenerationSpec.model_validate(gen.spec)
            if spec.source_asset_id is None:
                return None
            refs = await resolve_references(s, self.deps.store, spec, ttl_s=self.deps.presign_ttl_s)
            source = refs.source
            if not isinstance(source, ResolvedVideo) or (frame := cut_to(caps, source)) is None:
                return None
            key = (await self._assets(s).get(source.asset_id)).storage_key
        with tempfile.TemporaryDirectory(prefix="cut-") as tmp:
            whole, cut = Path(tmp) / "source.mp4", Path(tmp) / "cut.mp4"
            await self.deps.store.download(key, whole)
            await self.deps.media.normalize_video(
                whole, cut, width=frame[0], height=frame[1], fps=caps.fps or 24
            )
            data = await asyncio.to_thread(cut.read_bytes)
        async with self.deps.db.session() as s:
            meta = {"cut_from": str(source.asset_id)}
            stored = await self._assets(s).put(data, mime="video/mp4", meta=meta)
            log.info(
                "lab.source_cut",
                generation_id=str(generation_id),
                was=f"{source.width}x{source.height}",
                now=f"{frame[0]}x{frame[1]}",
            )
            return stored.asset.storage_key

    # ------------------------------------------------------------------ steps
    async def prepare(self, generation_id: UUID) -> PreparedGeneration:
        """Write the exact request and its hash, then reserve its cost: on the Lab's budget,
        or on its episode's."""
        cut = await self._cut_source(generation_id)
        async with self.deps.db.session() as s:
            gen = await self._load(s, generation_id, lock=True)
            caps = self.deps.backends.capabilities(gen.backend_id)
            plan = PreparedGeneration(
                asynchronous=caps.kind == "video",
                poll_interval_s=caps.poll_interval_s,
                timeout_s=caps.timeout_s,
            )
            if gen.status in ("submitted", "running"):
                return plan  # an earlier attempt went further
            if gen.status != "queued":
                raise InvalidStateTransition(f"generation {generation_id} is {gen.status}")
            spec = GenerationSpec.model_validate(gen.spec)
            backend = self.deps.backends.get(gen.backend_id)
            refs = await resolve_references(s, self.deps.store, spec, ttl_s=self.deps.presign_ttl_s)
            if cut is not None:
                url = await self.deps.store.presign_get(cut, ttl_s=self.deps.presign_ttl_s)
                refs = as_sent(caps, refs, url)
            request = build_request(backend, spec, refs)
            if Decimal(str(request.estimated_cost_usd)) > gen.estimated_usd:
                raise InvalidInput(
                    f"the estimate rose from {gen.estimated_usd} $ to "
                    f"{request.estimated_cost_usd} $ since the launch: launch it again"
                )
            units, unit = billing_units(caps, spec, refs)
            # Committed before the reservation: a refused one leaves the request written.
            gen.request, gen.request_hash = request.body, request.request_hash
            run_id, episode_id = gen.autopilot_run_id, gen.episode_id
            take_id = await s.scalar(
                select(models.Take.id).where(models.Take.generation_id == gen.id)
            )
        if await self.deps.guard.outstanding(generation_id=generation_id) is None:
            await self.deps.guard.reserve(
                provider=request.backend_id,
                usd=request.estimated_cost_usd,
                units=units,
                unit=unit,
                generation_id=generation_id,
                scope="lab" if episode_id is None else "episode",
                episode_id=episode_id,
                take_id=take_id,
                autopilot_run_id=run_id,
            )
        async with self.deps.db.session() as s:
            await self._publish(s, await self._load(s, generation_id), "queued")
        log.info(
            "lab.prepared",
            generation_id=str(generation_id),
            backend_id=request.backend_id,
            request_hash=request.request_hash,
            usd=str(request.estimated_cost_usd),
        )
        return plan

    async def submit(self, generation_id: UUID) -> None:
        """Video: submit the written request on its reservation; record the job id."""
        async with self.deps.db.session() as s:
            gen = await self._load(s, generation_id, lock=True)
            if gen.provider_job_id is not None:
                return  # submitted by an earlier attempt
            if gen.status != "queued":
                raise InvalidStateTransition(f"generation {generation_id} is {gen.status}")
            gen.attempts += 1
        reservation = await self._reservation(generation_id)
        backend = self.deps.backends.get(gen.backend_id)
        if not isinstance(backend, VideoBackend):
            raise InvalidStateTransition(f"{gen.backend_id} runs synchronously")
        request = stored_request(gen, reservation.usd)
        handle = await self.deps.guard.submit_reserved(reservation, backend, request)
        async with self.deps.db.session() as s:
            gen = await self._load(s, generation_id, lock=True)
            gen.provider_job_id = handle.provider_job_id
            gen.submitted_at = handle.submitted_at
            gen.status = "submitted"
            await self._publish(s, gen, "submitted")
        log.info("lab.submitted", generation_id=str(generation_id), job=handle.provider_job_id)

    async def poll(self, generation_id: UUID) -> bool:
        """Video: read the job's status once; True when it is done (a failure raises)."""
        async with self.deps.db.session() as s:
            gen = await self._load(s, generation_id)
        backend = self.deps.backends.get(gen.backend_id)
        if not isinstance(backend, VideoBackend):
            raise InvalidStateTransition(f"{gen.backend_id} runs synchronously")
        status = await backend.poll(self._handle(gen))
        status.raise_for_failure()
        if status.state is JobState.RUNNING and gen.status == "submitted":
            async with self.deps.db.session() as s:
                gen = await self._load(s, generation_id, lock=True)
                gen.status = "running"
                await self._publish(s, gen, "running")
        return status.state is JobState.COMPLETED

    async def collect(self, generation_id: UUID) -> int:
        """Video: download the finished clip and store it; the number of outputs."""
        async with self.deps.db.session() as s:
            gen = await self._load(s, generation_id)
            if existing := await self._output_count(s, generation_id):
                return existing
        backend = self.deps.backends.get(gen.backend_id)
        if not isinstance(backend, VideoBackend):
            raise InvalidStateTransition(f"{gen.backend_id} runs synchronously")
        request = stored_request(gen, gen.estimated_usd)
        with tempfile.TemporaryDirectory(prefix="lab-") as tmp:
            path = await backend.download(self._handle(gen), Path(tmp) / "output.mp4")
            return await self._store(generation_id, request, [path])

    async def run(self, generation_id: UUID) -> int:
        """Image, audio: the synchronous call on the reservation, outputs stored at once."""
        async with self.deps.db.session() as s:
            gen = await self._load(s, generation_id, lock=True)
            if existing := await self._output_count(s, generation_id):
                return existing
            if gen.status not in ("queued", "running"):
                raise InvalidStateTransition(f"generation {generation_id} is {gen.status}")
            gen.status = "running"
            gen.attempts += 1
            gen.submitted_at = gen.submitted_at or func.now()
            await self._publish(s, gen, "running")
        reservation = await self._reservation(generation_id)
        backend = self.deps.backends.get(gen.backend_id)
        if isinstance(backend, VideoBackend):
            raise InvalidStateTransition(f"{gen.backend_id} runs as a job")
        request = stored_request(gen, reservation.usd)
        with tempfile.TemporaryDirectory(prefix="lab-") as tmp:
            paths = await self.deps.guard.run_reserved(reservation, backend, request, Path(tmp))
            if isinstance(backend, ReportsBilling):
                billing = backend.pop_billing(request.request_hash)
                if billing is not None:
                    async with self.deps.db.session() as s:
                        gen = await self._load(s, generation_id, lock=True)
                        gen.billing = billing.model_dump(mode="json", exclude_none=True)
            return await self._store(generation_id, request, paths)

    async def settle(self, generation_id: UUID) -> None:
        """Settle what the call cost and mark the generation completed."""
        async with self.deps.db.session() as s:
            gen = await self._load(s, generation_id)
        backend = self.deps.backends.get(gen.backend_id)
        reservation = await self.deps.guard.outstanding(generation_id=generation_id)
        if reservation is not None:
            billed = self._billed(gen, backend, reservation)
            entry = await self.deps.guard.settle(
                reservation.id,
                billed.usd,
                basis=billed.basis,
                provider_request_id=billed.request_id,
            )
            cost = entry.usd
        else:  # settled by an earlier attempt
            async with self.deps.db.session() as s:
                e = models.CostLedgerEntry
                cost = Decimal(
                    await s.scalar(
                        select(func.coalesce(func.sum(e.usd), 0)).where(
                            e.generation_id == generation_id, e.kind.in_(models.SPENT_KINDS)
                        )
                    )
                    or 0
                )
        async with self.deps.db.session() as s:
            gen = await self._load(s, generation_id, lock=True)
            if gen.status == "completed":
                return
            gen.cost_usd = cost
            gen.status = "completed"
            gen.finished_at = func.now()
            thumb = await first_output_thumbnail(s, generation_id)
            await s.flush()
            await s.refresh(gen)
            await self._publish(
                s,
                gen,
                "completed",
                done=await self._output_count(s, generation_id),
                thumbnail_asset_id=thumb,
            )
        log.info("lab.completed", generation_id=str(generation_id), cost_usd=str(cost))

    async def finish(
        self,
        generation_id: UUID,
        status: Ending,
        failure: GenerationFailure | None = None,
    ) -> None:
        """End a generation that will not complete: failed, cancelled or budget_blocked.

        Its reservation is released, unless a submitted job was billed (the fake says so;
        a real provider bills nothing for a failed job)."""
        if status not in ("failed", "cancelled", "budget_blocked"):
            raise InvalidInput(f"a generation cannot finish as {status}")
        async with self.deps.db.session() as s:
            gen = await self._load(s, generation_id)
        billed = Decimal(0)
        reservation = await self.deps.guard.outstanding(generation_id=generation_id)
        if reservation is not None:
            backend = self.deps.backends.get(gen.backend_id)
            if gen.provider_job_id is not None and getattr(backend, "cost_of", None):
                billed = self._billed(gen, backend, reservation).usd
            if billed > 0:
                await self.deps.guard.settle(reservation.id, billed, basis="fake")
            else:
                await self.deps.guard.release(reservation.id)
        async with self.deps.db.session() as s:
            gen = await self._load(s, generation_id, lock=True)
            if gen.status in FINISHED:
                return
            gen.status = status
            gen.error = None if failure is None else failure.to_json()
            gen.cost_usd = billed
            gen.finished_at = func.now()
            await s.flush()
            await s.refresh(gen)
            await self._publish(s, gen, status, reason=failure_reason(gen.error))
        log.info(
            "lab.finished",
            generation_id=str(generation_id),
            status=status,
            code=None if failure is None else failure.code,
        )
