"""L1-07: character sheet sets from config/lab_presets.yaml (pure)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from studio_core.config import LabPresetsConfig, load_lab_presets
from studio_core.errors import InvalidInput
from studio_core.ir.lab import ReferenceAttrs
from studio_core.lab.generations import merge_attrs, split_attrs
from studio_core.lab.sheets import SheetSetRequest, cell_prompt, expand_set

PRESETS = load_lab_presets(Path(__file__).resolve().parents[2] / "config")


def test_views_take_the_angles_of_the_camera_presets() -> None:
    views = expand_set(PRESETS, "character", SheetSetRequest(set="views"))
    assert views.label == "Vues"
    assert [(c.key, c.attrs.view_yaw) for c in views.cells] == [
        ("front", 0),
        ("three_quarter_left", -45),
        ("three_quarter_right", 45),
        ("profile_left", -90),
        ("profile_right", 90),
        ("back", 180),
    ]
    assert views.cells[1].label == "trois-quarts gauche"
    assert views.cells[1].prompt == "three-quarter left view"
    assert {c.attrs.framing for c in views.cells} == {"wide"}
    assert views.cells[0].to_json()["attrs"] == {
        "view_yaw": 0,
        "framing": "wide",
        "preset": "views.front",
    }


def test_a_person_adds_expressions_once_each() -> None:
    expressions = expand_set(
        PRESETS,
        "character",
        SheetSetRequest(set="expressions", extra=[" malicieux ", "Malicieux", "joie", ""]),
    )
    assert [c.label for c in expressions.cells][-2:] == ["peur", "malicieux"]  # joie is there
    added = expressions.cells[-1]
    assert (added.key, added.prompt, added.attrs.expression, added.attrs.preset) == (
        "free_7",
        "malicieux expression",
        "malicieux",
        "expressions.free",
    )
    with pytest.raises(InvalidInput):
        expand_set(PRESETS, "character", SheetSetRequest(set="views", extra=["de dos"]))
    with pytest.raises(InvalidInput):
        expand_set(PRESETS, "location", SheetSetRequest(set="views"))


def test_a_cell_prompt_names_the_identity_reference_and_that_cell_only() -> None:
    views = expand_set(PRESETS, "character", SheetSetRequest(set="views"))
    text = cell_prompt(
        "an old night watchman", "Arthur", "one portrait", views.cells[1], "One image only."
    )
    assert text == (
        "an old night watchman Arthur as in @Image1. one portrait. three-quarter left view. "
        "One image only."
    )
    # The configured prompts never ask for a sheet or several images (ADR 0008).
    for kind_sets in PRESETS.sheets.values():
        for preset in kind_sets.values():
            assert "sheet" not in preset.prompt and "every image" not in preset.prompt
    assert "no grid" in PRESETS.sheet_single_image


@pytest.mark.parametrize(
    "sheets",
    [
        {"character": {"views": {"label": "Vues", "prompt": "p", "cells": [{"camera": "top"}]}}},
        {"character": {"views": {"label": "Vues", "prompt": "p", "cells": [{"key": "a"}]}}},
        {"character": {"Bad-Key": {"label": "V", "prompt": "p", "cells": [{"camera": "front"}]}}},
    ],
)
def test_a_sheet_preset_is_checked_when_the_config_loads(sheets: dict[str, Any]) -> None:
    data = PRESETS.model_dump()
    data["sheets"] = sheets
    with pytest.raises(ValueError):
        LabPresetsConfig.model_validate(data)


def test_metadata_edits_keep_what_was_detected() -> None:
    stored = {"view_yaw": 45, "preset": "views.three_quarter_right", "detected": {"view_yaw": 30}}
    known, detected = split_attrs(stored)
    assert (known.view_yaw, detected.view_yaw if detected else None) == (45, 30)
    merged = merge_attrs(stored, ReferenceAttrs(expression="joy", preset=None))
    assert merged == {"view_yaw": 45, "expression": "joy", "detected": {"view_yaw": 30}}
    assert merge_attrs({}, ReferenceAttrs()) == {}
