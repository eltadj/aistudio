"""The editing table of an episode (ADR 0026, TM-01): the film in the hands of a person. Reading is
free for all; changing it is a person's, and costs nothing."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends

from services.api.deps import HumanDep, LauncherDep, SessionDep, require_user
from services.api.production_schemas import (
    ChunkOut,
    EditSettingsOut,
    EditShotOut,
    EditTakeOut,
    EditVersionOut,
    FilmEditIn,
    FilmEditOut,
    RevisionIn,
    SavedEditOut,
    SpokenWordOut,
)
from services.api.schemas import AssetOut
from services.api.studio import StudioDep, wake
from studio_core.deps import StudioDeps
from studio_core.production.editing import FilmEdits, Table

router = APIRouter(
    prefix="/episodes/{episode_id}/film-edit",
    tags=["episodes"],
    dependencies=[Depends(require_user)],
)


def _out(table: Table, deps: StudioDeps) -> FilmEditOut:
    assert deps.production is not None
    post = deps.production.post
    return FilmEditOut(
        status=table.row.episode.status,
        editable=table.editable,
        aspect=table.plan.aspect,
        edit=table.edit,
        automatic=table.automatic,
        film=table.film,
        revision=table.revision,
        changed=table.changed,
        in_use=table.in_use,
        versions=[
            EditVersionOut(number=v.number, by=v.by, at=v.at, seconds=v.seconds)
            for v in table.versions
        ],
        takes=[
            EditTakeOut(
                take_id=t.of.take.id,
                unit_id=t.of.unit.id,
                unit_key=t.of.unit.key,
                number=t.number,
                kept=t.kept,
                asset=AssetOut.of(t.of.clip),
                shot_ids=[i for i, _ in t.of.shots],
                action_end_s=t.of.action_end_s,
                said=[
                    ChunkOut(
                        line_id=c.line_id,
                        rows=[
                            [
                                SpokenWordOut(text=w.text, start_s=w.start_s, end_s=w.end_s)
                                for w in row
                            ]
                            for row in c.rows
                        ],
                    )
                    for c in t.said
                ],
            )
            for t in table.takes
        ],
        media=[AssetOut.of(a) for a in table.media.values()],
        shots=[
            EditShotOut(
                id=i,
                key=shot.shot_id,
                unit_key=k.unit.key,
                place_id=shot.location.entity_id,
                description=shot.description,
                seconds=shot.duration_s,
            )
            for i, shot, k in table.shots
        ],
        settings=EditSettingsOut(
            max_s=post.table.max_s,
            hold_s=post.hold_s,
            fade_s=post.fade_ms / 1000,
            overlap_s=post.table.overlap_s,
            duck_db=post.table.duck_db,
            duck_ramp_s=post.table.duck_ramp_s,
            duck_gap_s=post.table.duck_gap_s,
            match=post.table.match,
            frame_gap=deps.assets_config.media.frame_gap,
            captions=post.captions,
        ),
    )


@router.get("", response_model=FilmEditOut)
async def get_table(episode_id: UUID, session: SessionDep, deps: StudioDep) -> FilmEditOut:
    """What is on the table: the draft, else the film of the episode as it is."""
    return _out(await FilmEdits(session, deps).table(episode_id), deps)


@router.get("/versions/{number}", response_model=FilmEditOut)
async def get_version(
    episode_id: UUID, number: int, session: SessionDep, deps: StudioDep
) -> FilmEditOut:
    """An earlier version laid on the table, to look at it or to start from it again."""
    return _out(await FilmEdits(session, deps).table(episode_id, number=number), deps)


@router.put("", response_model=SavedEditOut)
async def save_draft(
    episode_id: UUID, body: FilmEditIn, session: SessionDep, deps: StudioDep, user: HumanDep
) -> SavedEditOut:
    """Kept as the person works. The film of the episode does not change."""
    edits = FilmEdits(session, deps)
    revision = await edits.save(episode_id, body.edit, revision=body.revision, by=user)
    return SavedEditOut(revision=revision)


@router.post("/clear", response_model=FilmEditOut)
async def clear_draft(
    episode_id: UUID, body: RevisionIn, session: SessionDep, deps: StudioDep, user: HumanDep
) -> FilmEditOut:
    """The draft is thrown away: the film of the episode is on the table again."""
    edits = FilmEdits(session, deps)
    await edits.clear(episode_id, revision=body.revision)
    return _out(await edits.table(episode_id), deps)


@router.post("/use", response_model=FilmEditOut)
async def use_draft(
    episode_id: UUID,
    body: RevisionIn,
    session: SessionDep,
    deps: StudioDep,
    launcher: LauncherDep,
    user: HumanDep,
) -> FilmEditOut:
    """The draft becomes the film of the episode: its previews are made again and, for an episode
    already published, its files."""
    edits = FilmEdits(session, deps)
    await edits.use(episode_id, revision=body.revision, by=user)
    out = _out(await edits.table(episode_id), deps)
    await wake(session, launcher, deps, episode_id)
    return out
