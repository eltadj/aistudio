"""L1-07: character sheet sets from config/lab_presets.yaml (pure)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from studio_core.config import LabPresetsConfig, load_lab_presets
from studio_core.errors import InvalidInput
from studio_core.ir.lab import ReferenceAttrs
from studio_core.lab.generations import merge_attrs, split_attrs
from studio_core.lab.sheets import SheetSetRequest, cell_prompt, expand_set, framing_params
from studio_core.providers.params import ParamSpec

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


def test_a_place_is_framed_as_wide_as_the_model_allows() -> None:
    """ST-20, ST-23: as a ratio or as a size; a character's sheet keeps the model's default."""
    ratio = ParamSpec(type="enum", values=["3:4", "16:9"], default="3:4", label="Format")
    portrait = ratio.model_copy(update={"values": ["3:4", "1:1"]})
    perspectives = PRESETS.sheets["location"]["perspectives"]
    assert framing_params(perspectives, {"ratio": ratio}) == {"ratio": "16:9"}
    assert framing_params(perspectives, {"ratio": portrait}) == {"ratio": "1:1"}
    size = ParamSpec(
        type="enum",
        values=["832x1216", "1024x1024", "1280x720"],
        default="832x1216",
        label="Taille",
    )
    assert framing_params(perspectives, {"size": size}) == {"size": "1280x720"}
    assert framing_params(PRESETS.sheets["character"]["views"], {"size": size}) == {}
    assert framing_params(perspectives, {}) == {}
    assert framing_params(PRESETS.sheets["character"]["views"], {"ratio": ratio}) == {}


def test_a_named_fixed_element_of_a_place_is_its_own_close_up() -> None:
    request = SheetSetRequest(set="elements", extra=["comptoir en zinc", "Porte"])
    cells = expand_set(PRESETS, "location", request).cells
    assert [c.label for c in cells] == ["porte", "fenêtre", "mobilier", "comptoir en zinc"]
    assert cells[-1].prompt == "close-up of the comptoir en zinc"
    assert cells[-1].attrs.preset == "elements.free"
    assert "without any character" in PRESETS.single_image("location")
    assert PRESETS.single_image("character") == PRESETS.sheet_single_image


def test_the_lights_of_a_place_are_its_plates() -> None:
    """L2-01: one wide view per time of day, each an approved `plate` reference."""
    lights = PRESETS.sheets["location"]["lights"]
    cells = expand_set(PRESETS, "location", SheetSetRequest(set="lights")).cells
    assert (lights.role, lights.ratio, lights.tag_cells) == ("plate", "16:9", True)
    assert [(c.label, c.attrs.lighting) for c in cells] == [
        ("jour", "day"),
        ("crépuscule", "dusk"),
        ("nuit", "night"),
    ]


def test_a_prop_has_its_sides_its_details_and_its_scale() -> None:
    sets = {k: expand_set(PRESETS, "prop", SheetSetRequest(set=k)) for k in PRESETS.sheets["prop"]}
    assert list(sets) == ["views", "details", "scale"]
    assert [c.attrs.view_yaw for c in sets["views"].cells] == [0, 45, 90, 180, None]
    named = SheetSetRequest(set="details", extra=["anse gravée"])
    assert expand_set(PRESETS, "prop", named).cells[-1].prompt == "close-up of the anse gravée"
    # The one image that shows a hand is the one that gives the size.
    assert "hand" in sets["scale"].cells[0].prompt
    assert "one object only" in PRESETS.single_image("prop")
