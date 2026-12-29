"""Episodes (docs/plan.md 12, 16 and 17; tickets M5-03 and M5-08).

A route writes the decision, then wakes the workflow of the episode, which reads it: a gate, a
step, a pause. Whatever costs is priced by `/steps/{step}/estimate`, on the very objects
`/steps/{step}` launches. Gates, launches and choices are a person's: an agent gets 403.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from services.api.deps import (
    HumanDep,
    LauncherDep,
    SessionDep,
    UiConfigDep,
    require_user,
)
from services.api.idempotency import IdempotencyDep
from services.api.launching import check_launch
from services.api.production_schemas import (
    CaptionOut,
    ClipOut,
    ClipsOut,
    ContinuityNoteOut,
    ContinuityOut,
    CutOut,
    DressedOut,
    EpisodeCardOut,
    EpisodeCostOut,
    EpisodeIn,
    EpisodeOut,
    EpisodePatch,
    EpisodesOut,
    ExportFileOut,
    GateIn,
    MontageOut,
    MontagePatch,
    NextTakeOut,
    NoteAnswerIn,
    OpeningOut,
    ProductionJobOut,
    ProposedReferenceOut,
    ScriptIn,
    ShotEntityOut,
    ShotImageIn,
    ShotLengthsOut,
    ShotLineOut,
    StepEstimateOut,
    StepIn,
    StepLaunchIn,
    StoryboardOut,
    StoryboardShotOut,
    problems_of,
    references_of,
)
from services.api.routers.takes import takes_out
from services.api.routers.units import planned_out, unit_out
from services.api.schemas import AssetOut, ExplorationOut
from services.api.studio import StudioDep, nudge, wake
from studio_core.db import models
from studio_core.deps import StudioDeps
from studio_core.errors import InvalidInput
from studio_core.ir.lab import ReferenceOverride
from studio_core.lab.explorations import ExplorationService
from studio_core.lab.generations import FROM_TAKE
from studio_core.lab.orchestration import CANCEL_SIGNAL, episode_build_workflow_id
from studio_core.lab.video_model import VideoModels
from studio_core.ledger.branches import BranchService
from studio_core.production.build import EpisodeBuild
from studio_core.production.continuity import SheetChanges
from studio_core.production.editing import EDITABLE, summary
from studio_core.production.episodes import EpisodeService
from studio_core.production.montage import OPENINGS
from studio_core.production.pictures import STORYBOARD, key_images, marked, output_files
from studio_core.production.script import EpisodeRow, episode_row, story_of, target_of
from studio_core.production.shotlist import is_drawn
from studio_core.production.shots import ShotChanges, edit_shot, open_in_lab, shot_of
from studio_core.production.situation import situation, waits_of
from studio_core.production.state import CLOSED, BuildState, Gate
from studio_core.production.steps import Launchable, StepPlan, StepService, step_of_refusal
from studio_core.production.takes import continues
from studio_core.providers.budget import Estimate

router = APIRouter(tags=["episodes"], dependencies=[Depends(require_user)])


def get_episodes(session: SessionDep, deps: StudioDep) -> EpisodeService:
    return EpisodeService(session, deps)


EpisodesDep = Annotated[EpisodeService, Depends(get_episodes)]


# ------------------------------------------------------------------ reading
async def _cards(
    session: AsyncSession, universe_id: UUID, episodes: Sequence[models.Episode]
) -> list[EpisodeCardOut]:
    s = models.Shot
    first = {
        row.episode_id: row
        for row in await session.scalars(
            select(s).where(s.episode_id.in_([e.id for e in episodes]), s.ordinal == 1)
        )
    }
    c = models.CostLedgerEntry
    # Whatever is asked for an episode writes its price: the last one says when it was at work.
    asked = await session.execute(
        select(c.episode_id, func.max(c.created_at))
        .where(c.episode_id.in_([e.id for e in episodes]))
        .group_by(c.episode_id)
    )
    active = {row[0]: row[1] for row in asked}
    cards = []
    for e in episodes:
        cover = None
        if (shot := first.get(e.id)) is not None:
            made = (await key_images(session, e, {shot.id: ""})).get(shot.id)
            if made is not None:
                thumbnail = made.asset.meta.get("thumbnail_asset_id")
                cover = UUID(str(thumbnail)) if thumbnail else made.asset.id
        at = max(e.created_at, active.get(e.id, e.created_at))
        cards.append(EpisodeCardOut.of(e, universe_id, waits_of(e), cover, at))
    return cards


async def episode_out(session: AsyncSession, deps: StudioDeps, episode_id: UUID) -> EpisodeOut:
    row = await episode_row(session, episode_id)
    e = row.episode
    [card] = await _cards(session, row.universe.id, [e])
    state = BuildState.read(e)
    story = story_of(e)
    seconds, aspect = target_of(row.series)
    if story is not None:
        seconds, aspect = story.target_seconds, story.aspect
    return EpisodeOut.full(
        card,
        e,
        await situation(deps, session, e),
        target_seconds=seconds if story else state.target_seconds or seconds,
        aspect=aspect,
        drawn=is_drawn(e, state),
        behind=0
        if e.status in CLOSED
        else await BranchService(session).behind(row.universe.id, e.branch),
    )


@router.get("/universes/{universe_id}/episodes", response_model=EpisodesOut)
async def list_episodes(
    universe_id: UUID, session: SessionDep, deps: StudioDep, episodes: EpisodesDep
) -> EpisodesOut:
    """The episodes of a universe (S13), the last one first, and what the next one would be."""
    ep, se = models.Episode, models.Series
    rows = list(
        await session.scalars(
            select(ep)
            .join(se, se.id == ep.series_id)
            .where(se.universe_id == universe_id)
            .order_by(ep.number.desc())
        )
    )
    seconds, aspect = target_of(await episodes.series_or_default(universe_id))
    return EpisodesOut(
        episodes=await _cards(session, universe_id, rows),
        next_number=await episodes.next_number(universe_id),
        target_seconds=seconds,
        aspect=aspect,
        missing=await deps.scripts().missing(session, universe_id),
    )


@router.post("/universes/{universe_id}/episodes", status_code=201, response_model=EpisodeOut)
async def create_episode(
    universe_id: UUID,
    body: EpisodeIn,
    session: SessionDep,
    deps: StudioDep,
    episodes: EpisodesDep,
    user: HumanDep,
    idem: IdempotencyDep,
) -> JSONResponse:
    """A new episode and its branch of the canon. Nothing is written yet, nothing is paid."""
    if (replay := await idem.replay(session)) is not None:
        return replay
    made = await episodes.create(universe_id, **body.model_dump())
    return await idem.respond(session, 201, await episode_out(session, deps, made.id))


@router.get("/episodes/{episode_id}", response_model=EpisodeOut)
async def get_episode(episode_id: UUID, session: SessionDep, deps: StudioDep) -> EpisodeOut:
    """The episode, its script, what the studio is doing and what it waits for."""
    return await episode_out(session, deps, episode_id)


@router.patch("/episodes/{episode_id}", response_model=EpisodeOut)
async def update_episode(
    episode_id: UUID,
    body: EpisodePatch,
    session: SessionDep,
    deps: StudioDep,
    episodes: EpisodesDep,
    launcher: LauncherDep,
    user: HumanDep,
) -> EpisodeOut:
    """Its name, its intent, who leads, its budget, or a pause."""
    row = await episode_row(session, episode_id, lock=True)
    if body.title is not None:
        row.episode.title = body.title.strip()
    if body.intent is not None:
        row.episode.intent = body.intent.strip()
    if body.mode is not None:
        await episodes.set_mode(episode_id, body.mode)
    if body.budget_usd is not None:
        await episodes.set_budget(episode_id, body.budget_usd)
    if body.paused is not None:
        await episodes.pause(episode_id, body.paused)
    await session.flush()
    await nudge(session, launcher, row.episode)
    return await episode_out(session, deps, episode_id)


@router.post("/episodes/{episode_id}/build", status_code=202, response_model=EpisodeOut)
async def build_episode(
    episode_id: UUID, session: SessionDep, deps: StudioDep, launcher: LauncherDep, user: HumanDep
) -> EpisodeOut:
    """Has the workflow read the episode again: when it stopped for a reason of its own."""
    await episode_row(session, episode_id)
    await wake(session, launcher, deps, episode_id)
    return await episode_out(session, deps, episode_id)


@router.post("/episodes/{episode_id}/cancel", status_code=202, response_model=EpisodeOut)
async def cancel_episode(
    episode_id: UUID, session: SessionDep, deps: StudioDep, launcher: LauncherDep, user: HumanDep
) -> EpisodeOut:
    """Stops what waits, which then costs nothing. What a provider was asked for finishes. The
    episode stays where it is."""
    await episode_row(session, episode_id)
    if not await launcher.signal(episode_build_workflow_id(episode_id), CANCEL_SIGNAL):
        await session.commit()
        await EpisodeBuild(deps).stop(episode_id)
    return await episode_out(session, deps, episode_id)


@router.post("/episodes/{episode_id}/retry", status_code=202, response_model=EpisodeOut)
async def retry_episode(
    episode_id: UUID,
    session: SessionDep,
    deps: StudioDep,
    episodes: EpisodesDep,
    launcher: LauncherDep,
    user: HumanDep,
) -> EpisodeOut:
    """The step that failed, again."""
    await episodes.retry(episode_id)
    await wake(session, launcher, deps, episode_id)
    return await episode_out(session, deps, episode_id)


@router.post("/episodes/{episode_id}/catch-up", response_model=EpisodeOut)
async def catch_up(
    episode_id: UUID,
    session: SessionDep,
    deps: StudioDep,
    episodes: EpisodesDep,
    launcher: LauncherDep,
    user: HumanDep,
) -> EpisodeOut:
    """The episode reads the canon as it is now: what changed there changes its images."""
    await nudge(session, launcher, await episodes.catch_up(episode_id))
    return await episode_out(session, deps, episode_id)


@router.post("/episodes/{episode_id}/abandon", response_model=EpisodeOut)
async def abandon_episode(
    episode_id: UUID,
    session: SessionDep,
    deps: StudioDep,
    episodes: EpisodesDep,
    launcher: LauncherDep,
    user: HumanDep,
) -> EpisodeOut:
    """Puts it away. Its facts never reach the canon; its images and clips stay in the
    gallery."""
    await episodes.abandon(episode_id)
    await session.commit()
    await launcher.signal(episode_build_workflow_id(episode_id), CANCEL_SIGNAL)
    return await episode_out(session, deps, episode_id)


# ------------------------------------------------------------------ steps and gates
async def _priced(
    session: AsyncSession,
    deps: StudioDeps,
    ui: UiConfigDep,
    episode_id: UUID,
    step: Launchable,
    body: StepIn,
) -> tuple[StepPlan, Estimate]:
    plan = await StepService(session, deps).plan(
        episode_id, step, note=body.note.strip(), shots=body.shots, mend=body.mend
    )
    estimate = await deps.guard.estimate_usd(
        plan.usd, confirm_above_usd=ui.confirm_above_usd, scope="episode", episode_id=episode_id
    )
    return plan, estimate


@router.post("/episodes/{episode_id}/steps/{step}/estimate", response_model=StepEstimateOut)
async def estimate_step(
    episode_id: UUID,
    step: Launchable,
    body: StepIn,
    session: SessionDep,
    deps: StudioDep,
    ui: UiConfigDep,
) -> StepEstimateOut:
    """What launching this step would make and cost. Nothing is launched."""
    return StepEstimateOut.of(*await _priced(session, deps, ui, episode_id, step, body))


@router.post("/episodes/{episode_id}/steps/{step}", status_code=202, response_model=EpisodeOut)
async def launch_step(
    episode_id: UUID,
    step: Launchable,
    body: StepLaunchIn,
    session: SessionDep,
    deps: StudioDep,
    ui: UiConfigDep,
    launcher: LauncherDep,
    user: HumanDep,
    idem: IdempotencyDep,
) -> JSONResponse:
    """Launches a step: the script, the shot list, the missing images or clips, or those of
    `shots` again with `note`."""
    if (replay := await idem.replay(session)) is not None:
        return replay
    plan, estimate = await _priced(session, deps, ui, episode_id, step, body)
    check_launch(estimate, body.confirm_usd)
    await StepService(session, deps).start(episode_id, plan, by=user)
    done = await idem.respond(session, 202, await episode_out(session, deps, episode_id))
    await wake(session, launcher, deps, episode_id, idem=idem)
    return done


@router.post("/episodes/{episode_id}/gates/{gate}", status_code=202, response_model=EpisodeOut)
async def decide_gate(
    episode_id: UUID,
    gate: Gate,
    body: GateIn,
    session: SessionDep,
    deps: StudioDep,
    ui: UiConfigDep,
    episodes: EpisodesDep,
    launcher: LauncherDep,
    user: HumanDep,
    idem: IdempotencyDep,
) -> JSONResponse:
    """The person's word at a gate. `approve`: the episode goes on (409 when it is not there).
    `changes`: the step before is launched again with their note, for `shots` when they name
    some; its price is the one of that step."""
    if (replay := await idem.replay(session)) is not None:
        return replay
    note = body.note.strip()
    if body.decision == "approve":
        await episodes.approve(episode_id, gate, reviewer=user, note=note or None)
    else:
        if not note:
            raise InvalidInput("Dites ce qu’il faut changer", field="note")
        if gate == "final" and not body.shots:
            raise InvalidInput("Choisissez les plans à refaire", field="shots")
        step = step_of_refusal(gate, body.shots)
        plan, estimate = await _priced(session, deps, ui, episode_id, step, body)
        check_launch(estimate, body.confirm_usd)
        await episodes.refused(episode_id, gate, reviewer=user, note=note, shots=body.shots)
        await StepService(session, deps).start(episode_id, plan, by=user)
    done = await idem.respond(session, 202, await episode_out(session, deps, episode_id))
    await wake(session, launcher, deps, episode_id, idem=idem)
    return done


@router.put("/episodes/{episode_id}/script", response_model=EpisodeOut)
async def edit_script(
    episode_id: UUID, body: ScriptIn, session: SessionDep, deps: StudioDep, user: HumanDep
) -> EpisodeOut:
    """A person's own version of the script: it is under review again, and what it changes in
    the canon with it."""
    await deps.scripts().edit(session, episode_id, body.story, author=user)
    await session.flush()
    return await episode_out(session, deps, episode_id)


@router.get("/episodes/{episode_id}/costs", response_model=EpisodeCostOut)
async def episode_costs(episode_id: UUID, session: SessionDep, deps: StudioDep) -> EpisodeCostOut:
    """The whole episode: what it cost, and what its missing images and clips would."""
    e = (await episode_row(session, episode_id)).episode
    images = lines = clips = 0
    drawing = filming = Decimal(0)
    if e.status not in CLOSED and is_drawn(e, BuildState.read(e)):
        boards = deps.storyboards(session)
        board = await boards.plan(episode_id)
        wanted = await boards.wanted(board, only_ready=True)
        images = sum(w.kind == STORYBOARD for w in wanted)
        lines = len(wanted) - images
        drawing = sum((w.priced.usd for w in wanted), Decimal(0))
        launch = await deps.takes(session).plan(episode_id, only_ready=True)
        clips, filming = len(launch.clips), launch.usd
    return EpisodeCostOut(
        spent_usd=float(e.spent_usd),
        reserved_usd=float(e.reserved_usd),
        images=images,
        lines=lines,
        storyboard_usd=float(drawing),
        clips=clips,
        clips_usd=float(filming),
        total_usd=float(e.spent_usd + e.reserved_usd + drawing + filming),
        budget_usd=float(e.budget_usd),
    )


# ------------------------------------------------------------------ the storyboard
async def _shown(session: AsyncSession, ids: set[UUID]) -> dict[UUID, models.Entity]:
    e = models.Entity
    return {row.id: row for row in await session.scalars(select(e).where(e.id.in_(ids)))}


@router.get("/episodes/{episode_id}/storyboard", response_model=StoryboardOut)
async def get_storyboard(episode_id: UUID, session: SessionDep, deps: StudioDep) -> StoryboardOut:
    """Each shot as it is now, with its image, its lines, its references and its price."""
    row = await episode_row(session, episode_id)
    state = BuildState.read(row.episode)
    boards = deps.storyboards(session)
    board = await boards.plan(episode_id)
    units = await deps.compiler(session).units(episode_id)
    clips = {shot_id: u for u in units for shot_id in u.shot_ids}
    made = [
        g
        for g in await marked(session, episode_id, STORYBOARD, statuses=("completed",))
        if g.shot_id is not None
    ]
    files = await output_files(session, [g.id for g in made])
    a = models.Asset
    references = {r.item.asset_id for c in board.cards for r in c.still.plan.references}
    assets = {x.id: x for x in await session.scalars(select(a).where(a.id.in_(references)))}
    shown = {p.entity.entity_id for c in board.cards for p in c.shot.placements}
    shown |= {c.shot.location.entity_id for c in board.cards}
    shown |= {
        r.item.entity.entity_id
        for c in board.cards
        for r in c.still.plan.references
        if r.item.entity
    }
    entities = await _shown(session, shown)
    names = {i: e.name for i, e in entities.items()}
    cards = []
    for card in board.cards:
        shot, still = card.shot, card.still
        there = list(
            dict.fromkeys([*(p.entity.entity_id for p in shot.placements), shot.location.entity_id])
        )
        price = None
        if not still.plan.blocking:
            price = float((await deps.generations(session).price(still.spec)).usd)
        clip = clips.get(still.row.id)
        cards.append(
            StoryboardShotOut(
                id=still.row.id,
                key=still.row.key,
                ordinal=still.row.ordinal,
                version=still.row.ir_version,
                status=still.row.status,
                shot=shot,
                entities=[
                    ShotEntityOut(
                        entity_id=e.id,
                        kind=e.kind,
                        slug=e.slug,
                        name=e.name,
                        thumbnail_asset_id=e.thumbnail_asset_id,
                    )
                    for i in there
                    if (e := entities.get(i)) is not None
                ],
                image=None if card.made is None else AssetOut.of(card.made.asset),
                fresh=card.fresh,
                chosen=card.made is not None and card.made.chosen,
                versions=[
                    AssetOut.of(files[g.id])
                    for g in made
                    if g.shot_id == still.row.id and g.id in files
                ],
                image_usd=price,
                job=ProductionJobOut.of(card.job),
                lines=[
                    ShotLineOut(
                        line=sound.line,
                        speaker=sound.speaker,
                        temporary=sound.temporary,
                        silent=sound.spec is None,
                        audio=None if sound.made is None else AssetOut.of(sound.made.asset),
                        job=ProductionJobOut.of(sound.job),
                    )
                    for sound in card.sounds
                ],
                references=references_of(still.plan, assets, names),
                problems=problems_of(still.plan),
                findings=[n.finding for n in state.shot_notes if n.shot == still.row.key],
                unit_id=None if clip is None else clip.id,
                unit_key="" if clip is None else clip.key,
                overrides=[]
                if clip is None
                else [ReferenceOverride.model_validate(o) for o in clip.reference_overrides],
            )
        )
    current = await boards.animatic(episode_id, board) if board.cards else None
    film = current or await boards.last_animatic(episode_id)
    model = await deps.compiler(session).drawing_model()
    assert deps.production is not None  # `StudioDep` sees to it
    lengths = deps.production.shots
    return StoryboardOut(
        shots=cards,
        animatic=None if film is None else AssetOut.of(film),
        animatic_current=current is not None,
        findings=[n.finding for n in state.shot_notes if n.shot is None],
        lab_model=model.label,
        lengths=ShotLengthsOut.model_validate(lengths, from_attributes=True),
    )


# ------------------------------------------------------------------ continuity
async def _continuity(session: AsyncSession, deps: StudioDeps, episode_id: UUID) -> ContinuityOut:
    e = (await episode_row(session, episode_id)).episode
    state = BuildState.read(e)
    known, service = state.continuity, deps.continuity()
    people = [] if known.sheet is None else await service.people(session, episode_id)
    said = await service.all_notes(session, episode_id, known)
    return ContinuityOut(
        wanted=known.wanted,
        writing="continuity" in state.asked,
        sheet=known.sheet,
        people=[DressedOut.of(p) for p in people],
        notes=[
            ContinuityNoteOut.of(n, source, known) for source, notes in said.items() for n in notes
        ],
        waits=known.stopped and "continuity" not in state.asked,
        board=await service.board_state(session, episode_id),
        film=await deps.film_check().state(session, episode_id),
        viewer=known.film.viewer if known.film else "",
    )


@router.get("/episodes/{episode_id}/continuity", response_model=ContinuityOut)
async def get_continuity(episode_id: UUID, session: SessionDep, deps: StudioDep) -> ContinuityOut:
    """The continuity sheet: who wears what, how each room is laid out, what each shot opens and
    ends on, and what does not follow."""
    return await _continuity(session, deps, episode_id)


@router.patch("/episodes/{episode_id}/continuity", response_model=ContinuityOut)
async def edit_continuity(
    episode_id: UUID,
    body: SheetChanges,
    session: SessionDep,
    deps: StudioDep,
    launcher: LauncherDep,
    user: HumanDep,
) -> ContinuityOut:
    """A person changes lines of the sheet, for free. Images and clips made from another version
    of those lines are to be made again; nothing is launched."""
    await deps.continuity().edit(session, episode_id, body)
    await nudge(session, launcher, (await episode_row(session, episode_id)).episode)
    return await _continuity(session, deps, episode_id)


@router.put("/episodes/{episode_id}/continuity/notes/{note_id}", response_model=ContinuityOut)
async def answer_note(
    episode_id: UUID,
    note_id: str,
    body: NoteAnswerIn,
    session: SessionDep,
    deps: StudioDep,
    launcher: LauncherDep,
    user: HumanDep,
) -> ContinuityOut:
    """« C’est voulu », or that answer taken back."""
    await deps.continuity().answer(session, episode_id, note_id, intended=body.intended, by=user)
    await nudge(session, launcher, (await episode_row(session, episode_id)).episode)
    return await _continuity(session, deps, episode_id)


@router.delete("/episodes/{episode_id}/continuity", response_model=ContinuityOut)
async def without_continuity(
    episode_id: UUID, session: SessionDep, deps: StudioDep, launcher: LauncherDep, user: HumanDep
) -> ContinuityOut:
    """Goes on without the sheet that could not be written."""
    await deps.continuity().without(session, episode_id)
    await nudge(session, launcher, (await episode_row(session, episode_id)).episode)
    return await _continuity(session, deps, episode_id)


async def _episode_of(session: AsyncSession, shot: models.Shot) -> EpisodeRow:
    return await episode_row(session, shot.episode_id)


@router.patch("/shots/{shot_id}", response_model=EpisodeOut)
async def update_shot(
    shot_id: UUID,
    body: ShotChanges,
    session: SessionDep,
    deps: StudioDep,
    launcher: LauncherDep,
    user: HumanDep,
) -> EpisodeOut:
    """The camera, the length or the words of a shot. Only its image and its clip are to be
    made again."""
    shot = await edit_shot(session, deps, shot_id, body)
    await nudge(session, launcher, (await _episode_of(session, shot)).episode)
    return await episode_out(session, deps, shot.episode_id)


@router.put("/shots/{shot_id}/image", response_model=EpisodeOut)
async def choose_image(
    shot_id: UUID,
    body: ShotImageIn,
    session: SessionDep,
    deps: StudioDep,
    launcher: LauncherDep,
    user: HumanDep,
) -> EpisodeOut:
    """Another key image for the shot: an older one, or any image of the studio."""
    shot = await shot_of(session, shot_id)
    await deps.storyboards(session).choose(shot.episode_id, shot_id, body.asset_id)
    await nudge(session, launcher, (await _episode_of(session, shot)).episode)
    return await episode_out(session, deps, shot.episode_id)


@router.post("/shots/{shot_id}/lab", status_code=201, response_model=ExplorationOut)
async def shot_to_lab(
    shot_id: UUID, session: SessionDep, deps: StudioDep, ui: UiConfigDep, user: HumanDep
) -> ExplorationOut:
    """Opens the shot in the Lab, in an exploration of its own. The episode does not change."""
    made = await open_in_lab(session, deps, shot_id, created_by=user)
    [summary] = await ExplorationService(session, ui).summaries([made])
    return ExplorationOut.of(summary)


# ------------------------------------------------------------------ clips and takes
@router.get("/episodes/{episode_id}/clips", response_model=ClipsOut)
async def get_clips(
    episode_id: UUID, session: SessionDep, deps: StudioDep, ui: UiConfigDep
) -> ClipsOut:
    """The clips as they would be made now, what each costs, and the takes there are."""
    await episode_row(session, episode_id)
    compiler = deps.compiler(session)
    if not await deps.shot_lists().shots(session, episode_id):
        choices = await VideoModels(session, deps.backends).choices()
        first = choices.chosen.model if choices.chosen else compiler.route()
        return ClipsOut(clips=[], models=[first.label or first.backend_id])
    compiled = await compiler.compile(episode_id)
    known = await deps.takes(session).of_units([c.row.id for c in compiled])
    status = {c.row.key: c.row.status for c in compiled}
    names = {m.backend_id: m.label or m.backend_id for m in deps.backends.usable("video")}
    clips = []
    for c, coming in zip(compiled, await compiler.renewed(compiled), strict=True):
        after = continues(c.row)
        launched = c.row.launched_key != "" and c.row.launched_key == c.row.cache_key
        clips.append(
            ClipOut(
                unit=await unit_out(
                    c, session, deps.backends, deps.generations(session), deps.guard, ui
                ),
                next=NextTakeOut(
                    model=coming.by.label,
                    duration_s=coming.unit.duration_s,
                    references=await planned_out(session, coming.plan),
                    problems=problems_of(coming.plan),
                ),
                model=names[c.row.backend_id],
                launched=launched,
                after=after,
                waits_for_previous=launched
                and after is not None
                and status.get(after) != "approved",
                takes=await takes_out(session, deps, c.row, known[c.row.id]),
            )
        )
    return ClipsOut(clips=clips, models=list(dict.fromkeys(c.model for c in clips)))


@router.get("/episodes/{episode_id}/montage", response_model=MontageOut)
async def get_montage(episode_id: UUID, session: SessionDep, deps: StudioDep) -> MontageOut:
    """The film with its three openings, then the files to publish and what the episode gives
    back to the library."""
    service = deps.montage()
    view = await service.view(session, episode_id)
    episode = (await episode_row(session, episode_id)).episode
    state = BuildState.read(episode)
    version, draft = await summary(session, episode_id)
    a = models.Asset
    ids = [*view.previews.values(), *view.files.values()]
    assets = {x.id: x for x in await session.scalars(select(a).where(a.id.in_(ids)))}
    film = view.montage.timeline if view.montage else None
    starts = film.starts() if film else []
    names = {f.key: f.name for f in view.plan.files}
    return MontageOut(
        complete=view.plan.complete,
        fps=service.config.fps,
        aspect=view.plan.aspect,
        seconds=film.seconds if film else 0,
        cuts=[
            CutOut(
                shot_id=cut.shot_id,
                key=cut.key,
                unit_key=cut.unit_key,
                start_s=start / film.fps,
                seconds=cut.frames / film.fps,
                lines=list(cut.lines),
            )
            for cut, start in zip(film.cuts, starts, strict=True)
        ]
        if film
        else [],
        captions=[
            CaptionOut(start_s=c.start_s, end_s=c.end_s, lines=list(c.lines))
            for c in (view.montage.captions if view.montage else ())
        ],
        openings=[
            OpeningOut(
                key=key,
                preview=AssetOut.of(assets[view.previews[key]]) if key in view.previews else None,
            )
            for key in OPENINGS
        ],
        opening_s=service.config.openings.seconds,
        moment_shot_id=view.moment,
        moment_chosen=view.plan.chosen,
        released=view.released,
        files=[
            ExportFileOut(key=key, name=names[key], asset=AssetOut.of(assets[view.files[key]]))
            for key in names
            if key in view.files
        ],
        proposed=await _proposed(session, state.candidates),
        version=version,
        draft=draft,
        editable=view.plan.complete and episode.status in EDITABLE,
    )


async def _proposed(session: AsyncSession, items: Sequence[UUID]) -> list[ProposedReferenceOut]:
    ci, a, e = models.CapsuleItem, models.Asset, models.Entity
    rows = await session.execute(
        select(ci, a, e)
        .join(a, a.id == ci.asset_id)
        .join(e, e.id == ci.entity_id)
        .where(ci.id.in_(items))
        .order_by(e.kind, e.name, ci.created_at, ci.id)
    )
    return [
        ProposedReferenceOut(
            item_id=item.id,
            entity_id=entity.id,
            entity_name=entity.name,
            status=item.status,
            asset=AssetOut.of(asset),
            shot_key=item.attrs[FROM_TAKE]["shot"],
            identity=(item.scores or {}).get("identity"),
        )
        for item, asset, entity in rows
    ]


@router.patch("/episodes/{episode_id}/montage", response_model=EpisodeOut)
async def change_montage(
    episode_id: UUID,
    body: MontagePatch,
    session: SessionDep,
    deps: StudioDep,
    episodes: EpisodesDep,
    launcher: LauncherDep,
    user: HumanDep,
) -> EpisodeOut:
    """The shot the third opening starts on. Free: only that opening is made again."""
    await episodes.set_moment(episode_id, body.moment_shot_id)
    await wake(session, launcher, deps, episode_id)
    return await episode_out(session, deps, episode_id)
