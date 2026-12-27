"""L2-08: what a clip must be to serve as a motion reference (pure)."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from studio_core.config import MotionConfig, SheetSetPreset, load_lab_presets
from studio_core.db import models
from studio_core.errors import InvalidInput
from studio_core.lab.motion import check_motion, motion_problem
from studio_core.providers.registry import load_capabilities

CONFIG = Path(__file__).resolve().parents[2] / "config"
MOTION = load_lab_presets(CONFIG).motion


def clip(**changes: Any) -> models.Asset:
    values: dict[str, Any] = {
        "kind": "video",
        "width": 720,
        "height": 1280,
        "duration_ms": 4000,
        "fps": Decimal("24.000"),
        **changes,
    }
    return models.Asset(**values)


def test_a_clip_a_video_model_accepts_is_a_motion_reference() -> None:
    assert MotionConfig(min_s=4, max_s=30, fps=24) == MOTION
    others = (clip(width=768, height=1344), clip(width=1080, height=1890))  # of another model
    for good in (
        clip(),
        clip(duration_ms=3959),
        clip(width=1280, height=720),
        clip(fps=None),
        *others,
    ):
        assert motion_problem(good, MOTION) is None


@pytest.mark.parametrize(
    ("changes", "said"),
    [
        ({"duration_ms": 3000}, "3.0 s : il en faut au moins 4"),
        ({"duration_ms": None}, "0.0 s"),
        ({"duration_ms": 31_000}, "30 au plus"),
        ({"width": 640, "height": 360}, "640 × 360"),
        ({"width": 1000, "height": 1280}, "1000 × 1280"),
        ({"fps": Decimal(30)}, "30 images par seconde"),
        ({"kind": "image", "duration_ms": None}, "est une vidéo"),
    ],
)
def test_the_others_are_refused_with_their_reason(changes: dict[str, Any], said: str) -> None:
    with pytest.raises(InvalidInput, match=said):
        check_motion(clip(**changes), MOTION)


def test_a_set_of_clips_says_how_long_they_last() -> None:
    cells = [{"key": "walk", "label": "marche", "prompt": "walks"}]
    base = {"label": "Mouvements", "prompt": "full body", "cells": cells}
    SheetSetPreset.model_validate({**base, "media": "video", "role": "motion", "duration_s": 4})
    for bad in (
        {"media": "video", "role": "motion"},
        {"media": "image", "duration_s": 4},
        {"media": "video", "role": "view", "duration_s": 4},
        {"role": "motion"},
    ):
        with pytest.raises(ValueError, match="Mouvements"):
            SheetSetPreset.model_validate({**base, **bad})


def test_fal_takes_a_reference_video_only_to_change_a_clip() -> None:
    caps = load_capabilities(CONFIG)
    assert caps.get("meta.muse-video-2").supports.reference_videos
    fal = caps.get("fal.muse-video-2")
    assert fal.max_ref_videos == 5 and not fal.supports.reference_videos
