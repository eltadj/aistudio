"""The image model a person works with, and how it works (ST-35, ADR 0021): one choice for the
whole studio, changed from any screen."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from services.api.deps import HumanDep, SessionDep, require_user
from services.api.schemas import ImageModelIn, ImageModelOut
from studio_core.lab.image_model import ImageModels

router = APIRouter(tags=["capabilities"], dependencies=[Depends(require_user)])


@router.get("/image-model", response_model=ImageModelOut)
async def get_image_model(request: Request, session: SessionDep) -> ImageModelOut:
    """The model that makes images from now on, and the settings each model keeps."""
    chosen, every = await ImageModels(session, request.app.state.backends).choices()
    return ImageModelOut.of(chosen, every)


@router.put("/image-model", response_model=ImageModelOut)
async def choose_image_model(
    body: ImageModelIn, request: Request, session: SessionDep, user: HumanDep
) -> ImageModelOut:
    """Another model, or other settings of it: what is launched next uses them, everywhere.
    What is already made or launched does not change."""
    service = ImageModels(session, request.app.state.backends)
    await service.choose(body.backend_id, body.params, by=user)
    chosen, every = await service.choices()
    return ImageModelOut.of(chosen, every)
