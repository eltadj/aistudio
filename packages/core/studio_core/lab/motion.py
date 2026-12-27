"""Motion references: short clips of how a character moves (docs/plan.md, L2-08).

A clip is only useful if a video model takes it as an input: long enough, of the shape of one of
the frames it makes, at its frame rate. That is checked when it becomes a reference, not when
someone wants to use it (`motion` in config/lab_presets.yaml).
"""

from __future__ import annotations

from studio_core.config import MotionConfig
from studio_core.db import models
from studio_core.errors import InvalidInput
from studio_core.providers.base import OUTPUT_SIZES


def motion_problem(asset: models.Asset, config: MotionConfig) -> str | None:
    """Why this clip cannot be a motion reference, in the person's words; None when it can."""
    if asset.kind != "video":
        return "Une référence de mouvement est une vidéo."
    seconds = (asset.duration_ms or 0) / 1000
    # A container rounds a clip to its frames: one frame short is still that long.
    if seconds < config.min_s - 1 / config.fps:
        return f"La vidéo dure {seconds:.1f} s : il en faut au moins {config.min_s:g}."
    if seconds > config.max_s + 1 / config.fps:
        return f"La vidéo dure {seconds:.1f} s : {config.max_s:g} au plus."
    width, height = asset.width or 0, asset.height or 1
    shapes = {w / h for sizes in OUTPUT_SIZES.values() for w, h in sizes.values()}
    known = any(abs(width / height / s - 1) <= config.max_ratio_gap for s in shapes)
    if not known or min(width, height) < config.min_side:
        return (
            f"La vidéo fait {asset.width} × {asset.height} : ce n’est pas un format que les "
            "modèles de vidéo acceptent."
        )
    if asset.fps is not None and abs(float(asset.fps) - config.fps) > 0.01:
        return f"La vidéo a {float(asset.fps):g} images par seconde : il en faut {config.fps:g}."
    return None


def check_motion(asset: models.Asset, config: MotionConfig) -> None:
    problem = motion_problem(asset, config)
    if problem is not None:
        raise InvalidInput(problem, field="asset_id", code_hint="motion_format")
