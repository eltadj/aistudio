"""The video model a person works with, and how it works (ST-51, ADR 0024): one choice for the
whole studio, changed from any screen."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from services.api.deps import HumanDep, SessionDep, require_user
from services.api.schemas import VideoModelIn, VideoModelOut
from studio_core.lab.video_model import VideoModels

router = APIRouter(tags=["capabilities"], dependencies=[Depends(require_user)])


@router.get("/video-model", response_model=VideoModelOut)
async def get_video_model(request: Request, session: SessionDep) -> VideoModelOut:
    """The model that films from now on, and the settings each model keeps."""
    return VideoModelOut.of(await VideoModels(session, request.app.state.backends).choices())


@router.put("/video-model", response_model=VideoModelOut)
async def choose_video_model(
    body: VideoModelIn, request: Request, session: SessionDep, user: HumanDep
) -> VideoModelOut:
    """Another model, or other settings of it, or the studio's own choice again: what is launched
    next uses it, everywhere. A clip already filmed keeps its model until it is made again."""
    service = VideoModels(session, request.app.state.backends)
    return VideoModelOut.of(await service.choose(body.backend_id, body.params, by=user))
