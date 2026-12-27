"""The takes of a clip: what the studio found in them, and what a person makes of them
(docs/plan.md 15 and 16; tickets M5-08, M6-07, M7-03). Keeping, refusing, repairing and adopting
are a person's: an agent gets 403."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from services.api.deps import HumanDep, LauncherDep, SessionDep, UiConfigDep, require_user
from services.api.idempotency import IdempotencyDep
from services.api.launching import check_launch
from services.api.production_schemas import (
    AdoptIn,
    DefectEntityOut,
    DefectOut,
    DefectPatch,
    LabVideoOut,
    LabVideosOut,
    LikenessOut,
    LikenessPointOut,
    LookedAtOut,
    NoteIn,
    RepairIn,
    RepairOptionOut,
    RepairsOut,
    ReviewIn,
    ShotWindowOut,
    TakeOriginOut,
    TakeOut,
    TakeReadingOut,
    TakeRepairOut,
    words_of,
)
from services.api.schemas import AssetOut
from services.api.studio import StudioDep, nudge, wake
from studio_core.db import models
from studio_core.deps import StudioDeps
from studio_core.errors import InvalidInput
from studio_core.perception.verdict import counts
from studio_core.production.readings import reading_of
from studio_core.production.script import episode_row
from studio_core.production.shots import shot_of

router = APIRouter(tags=["episodes"], dependencies=[Depends(require_user)])


async def takes_out(
    session: AsyncSession,
    deps: StudioDeps,
    unit: models.GenerationUnit,
    takes: Sequence[models.Take],
) -> list[TakeOut]:
    """The takes of a clip as the screens show them: their file, their defects, their story."""
    if not takes:
        return []
    ids = [t.id for t in takes]
    g, c, d, r, v = (
        models.Generation,
        models.QcCheck,
        models.Defect,
        models.Repair,
        models.Review,
    )
    of = g.id.in_([t.generation_id for t in takes])
    made = {row.id: row for row in await session.scalars(select(g).where(of))}
    clips = await deps.takes(session).clips(takes)
    checked: set[UUID] = set()
    unseen: dict[UUID, list[str]] = defaultdict(list)
    for take_id, kind, details in await session.execute(
        select(c.take_id, c.check_type, c.details).where(
            c.take_id.in_(ids), c.check_type.in_(("duration", "missing"))
        )
    ):
        if kind == "duration":
            checked.add(take_id)
        else:
            unseen[take_id].append(str(details.get("why", "")))
    found: dict[UUID, list[models.Defect]] = defaultdict(list)
    for row in await session.scalars(
        select(d).where(d.take_id.in_(ids)).order_by(d.t_start_ms, d.confidence.desc())
    ):
        found[row.take_id].append(row)
    sh, e = models.Shot, models.Entity
    shots = dict(
        (await session.execute(select(sh.id, sh.key).where(sh.id.in_(unit.shot_ids)))).all()
    )
    about = {
        UUID(str(i)) for rows in found.values() for x in rows if (i := x.evidence.get("entity_id"))
    }
    names = dict((await session.execute(select(e.id, e.name).where(e.id.in_(about)))).all())
    repairs = {}
    for repair in await session.scalars(select(r).where(r.output_take_id.in_(ids))):
        wrong = await session.scalars(
            select(d.description).where(d.id.in_(repair.defect_ids)).order_by(d.t_start_ms)
        )
        repairs[repair.output_take_id] = TakeRepairOut(
            operator=repair.operator,
            defects=list(wrong),
            succeeded=repair.succeeded,
        )
    kept: dict[UUID, str] = {}
    for item_id, reviewer in await session.execute(
        select(v.item_id, v.reviewer)
        .where(v.item_type == "take", v.item_id.in_(ids), v.verdict == "accept")
        .order_by(v.created_at)
    ):
        kept[item_id] = reviewer
    x = models.Exploration
    from_lab = [t.generation_id for t in takes if t.operator == "adopt"]
    origins: dict[UUID, models.Exploration] = {}
    for generation_id, exploration in await session.execute(
        select(g.id, x).join(x, x.id == g.exploration_id).where(g.id.in_(from_lab))
    ):
        origins[generation_id] = exploration
    config = deps.qc.verdict if deps.qc else None
    registry = deps.backends.registry

    def named(backend_id: str) -> str:
        caps = registry.get(backend_id) if backend_id in registry else None
        return (caps.label if caps else None) or backend_id

    def sure(x: models.Defect) -> bool:
        return config is None or x.origin == "human" or counts(x.code, x.confidence, config)

    return [
        TakeOut.of(
            t,
            made[t.generation_id],
            unit,
            clips.get(t.id),
            checked=t.id in checked,
            unseen=unseen[t.id],
            defects=[DefectOut.of(x, shots, names, sure=sure(x)) for x in found[t.id]],
            repairs=repairs.get(t.id),
            origin=origins.get(t.generation_id),
            kept_by=kept.get(t.id) if t.status == "accepted" else None,
            model=named(made[t.generation_id].backend_id),
        )
        for t in takes
    ]


async def _take_out(session: AsyncSession, deps: StudioDeps, take: models.Take) -> TakeOut:
    unit = await deps.compiler(session).unit(take.unit_id)
    [out] = await takes_out(session, deps, unit, [take])
    return out


async def _defect_out(session: AsyncSession, deps: StudioDeps, defect: models.Defect) -> DefectOut:
    take = await _take_out(session, deps, await deps.takes(session).get(defect.take_id))
    return next(d for d in take.defects if d.id == defect.id)


@router.get("/shots/{shot_id}/takes", response_model=list[TakeOut])
async def shot_takes(shot_id: UUID, session: SessionDep, deps: StudioDep) -> list[TakeOut]:
    """Everything filmed for this shot, the last take first."""
    shot = await shot_of(session, shot_id)
    units = await deps.compiler(session).units(shot.episode_id)
    unit = next((u for u in units if shot_id in u.shot_ids), None)
    if unit is None:
        return []
    known = await deps.takes(session).of_units([unit.id])
    return await takes_out(session, deps, unit, known[unit.id])


@router.get("/takes/{take_id}", response_model=TakeOut)
async def get_take(take_id: UUID, session: SessionDep, deps: StudioDep) -> TakeOut:
    return await _take_out(session, deps, await deps.takes(session).get(take_id))


@router.get("/takes/{take_id}/reading", response_model=TakeReadingOut)
async def get_reading(take_id: UUID, session: SessionDep, deps: StudioDep) -> TakeReadingOut:
    """What the studio looked at in this take, and how everybody holds along the clip."""
    take = await deps.takes(session).get(take_id)
    unit = await deps.compiler(session).unit(take.unit_id)
    found = await reading_of(session, take, unit)
    assert deps.qc is not None
    sh, e = models.Shot, models.Entity
    shots = dict(
        (await session.execute(select(sh.id, sh.key).where(sh.id.in_(unit.shot_ids)))).all()
    )
    about = {r.entity_id for r in found.looked_at if r.entity_id is not None}
    names = dict((await session.execute(select(e.id, e.name).where(e.id.in_(about)))).all())
    return TakeReadingOut(
        take_id=take.id,
        shots=[
            ShotWindowOut(shot=w.shot_id, start_s=w.start_s, end_s=w.end_s, seen=w.cut_seen)
            for w in found.windows
        ],
        likeness=[
            LikenessOut(
                entity=DefectEntityOut(id=k.entity_id, name=names[k.entity_id]),
                mean=k.mean,
                curve=[LikenessPointOut(at_s=at, value=value) for at, value in k.curve],
            )
            for k in found.likeness
        ],
        drift_below=deps.qc.identity.drift_below,
        looked_at=[LookedAtOut.of(r, shots, names) for r in found.looked_at],
    )


@router.get("/generation-units/{unit_id}/lab-videos", response_model=LabVideosOut)
async def lab_videos(
    unit_id: UUID, session: SessionDep, deps: StudioDep, ui: UiConfigDep
) -> LabVideosOut:
    """The videos of the Lab this clip could take, and the price of checking one."""
    found = await deps.adoption(session).videos(unit_id)
    return LabVideosOut(
        unit_id=unit_id,
        aspect=found.unit.aspect,
        duration_s=found.unit.duration_s,
        estimated_usd=float(found.usd),
        confirm_above_usd=float(ui.confirm_above_usd),
        videos=[
            LabVideoOut(
                generation_id=v.generation.id,
                asset=AssetOut.of(v.asset),
                prompt=words_of(v.generation),
                exploration=None
                if v.exploration is None
                else TakeOriginOut(id=v.exploration.id, title=v.exploration.title),
                from_here=v.from_here,
                misfit=v.misfit,
                created_at=v.generation.created_at,
            )
            for v in found.videos
        ],
    )


@router.post("/takes/adopt", status_code=202, response_model=TakeOut)
async def adopt(
    body: AdoptIn,
    session: SessionDep,
    deps: StudioDep,
    ui: UiConfigDep,
    launcher: LauncherDep,
    user: HumanDep,
    idem: IdempotencyDep,
) -> JSONResponse:
    """A video of the Lab becomes a take of a clip: nothing is filmed, it is checked like the
    others, and it keeps its exploration, its request and its references."""
    if (replay := await idem.replay(session)) is not None:
        return replay
    adoption = deps.adoption(session)
    unit = await deps.compiler(session).unit(body.unit_id)
    estimate = await deps.guard.estimate_usd(
        (await adoption.videos(body.unit_id)).usd,
        confirm_above_usd=ui.confirm_above_usd,
        scope="episode",
        episode_id=unit.episode_id,
    )
    check_launch(estimate, body.confirm_usd)
    take = await adoption.adopt(body.unit_id, body.generation_id, by=user)
    done = await idem.respond(session, 202, await _take_out(session, deps, take))
    await wake(session, launcher, deps, unit.episode_id, idem=idem)
    return done


@router.post("/takes/{take_id}/notes", status_code=201, response_model=DefectOut)
async def add_note(
    take_id: UUID,
    body: NoteIn,
    session: SessionDep,
    deps: StudioDep,
    user: HumanDep,
    idem: IdempotencyDep,
) -> JSONResponse:
    """A person's note on a moment and a zone of a take: a defect, which `GET …/repairs` can
    then repair."""
    if (replay := await idem.replay(session)) is not None:
        return replay
    defect = await deps.notes(session).add(
        take_id, text=body.text, region=body.region, about=body.about, by=user
    )
    return await idem.respond(session, 201, await _defect_out(session, deps, defect))


@router.patch("/defects/{defect_id}", response_model=DefectOut)
async def judge_defect(
    defect_id: UUID, body: DefectPatch, session: SessionDep, deps: StudioDep, user: HumanDep
) -> DefectOut:
    """A person says that a defect is none, or that it counts again."""
    defect = await deps.notes(session).set(defect_id, body.status, by=user)
    return await _defect_out(session, deps, defect)


@router.get("/takes/{take_id}/repairs", response_model=RepairsOut)
async def get_repairs(
    take_id: UUID,
    session: SessionDep,
    deps: StudioDep,
    ui: UiConfigDep,
    defects: Annotated[list[UUID] | None, Query(max_length=40)] = None,
) -> RepairsOut:
    """What can repair a take, priced on the exact requests, the best way first: its open
    defects that count, or only `defects`."""
    found = await deps.repairs().options(session, take_id, defects)
    return RepairsOut(
        options=[RepairOptionOut.of(o) for o in found],
        confirm_above_usd=float(ui.confirm_above_usd),
    )


@router.post("/takes/{take_id}/repairs", status_code=202, response_model=TakeOut)
async def repair_take(
    take_id: UUID,
    body: RepairIn,
    session: SessionDep,
    deps: StudioDep,
    ui: UiConfigDep,
    launcher: LauncherDep,
    user: HumanDep,
    idem: IdempotencyDep,
) -> JSONResponse:
    """Launches one of the ways `GET` gives: another take, checked as any clip. The one it
    repairs does not change, and can still be kept."""
    if (replay := await idem.replay(session)) is not None:
        return replay
    repairs = deps.repairs()
    options = await repairs.options(session, take_id, body.defects)
    wanted = (body.operator, body.shot, body.line)
    option = next(
        (o for o in options if (o.step.operator, o.step.shot_id, o.step.line_id) == wanted), None
    )
    if option is None:
        raise InvalidInput("Ce clip ne peut plus être réparé ainsi", field="operator")
    unit = await deps.compiler(session).unit((await deps.takes(session).get(take_id)).unit_id)
    estimate = await deps.guard.estimate_usd(
        option.usd,
        confirm_above_usd=ui.confirm_above_usd,
        scope="episode",
        episode_id=unit.episode_id,
    )
    check_launch(estimate, body.confirm_usd)
    episode_id = unit.episode_id
    await session.commit()  # the repair is prepared, then opened, in sessions of its own
    made = await repairs.launch(take_id, option.step, by=user, said=body.note)
    session.expire_all()
    take = await deps.takes(session).get(made)
    done = await idem.respond(session, 202, await _take_out(session, deps, take))
    await wake(session, launcher, deps, episode_id, idem=idem)
    return done


@router.post("/reviews", response_model=TakeOut)
async def review(
    body: ReviewIn, session: SessionDep, deps: StudioDep, launcher: LauncherDep, user: HumanDep
) -> TakeOut:
    """Keep a take (it becomes the clip of its shots) or set it aside. The last clip kept takes
    the episode to its final gate."""
    takes = deps.takes(session)
    if body.verdict == "accept":
        take = await takes.choose(body.item_id, reviewer=user, note=body.note)
    else:
        take = await takes.refuse(body.item_id, reviewer=user, reasons=body.reasons, note=body.note)
    unit = await deps.compiler(session).unit(take.unit_id)
    episode = (await episode_row(session, unit.episode_id)).episode
    await nudge(session, launcher, episode)
    return await _take_out(session, deps, take)


__all__ = ["router", "takes_out"]
