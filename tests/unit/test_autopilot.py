"""L2-09: the words of the Autopilot's stops and of an instruction."""

from __future__ import annotations

import uuid
from typing import get_args

import pytest

from studio_core.ir import GenerationSpec
from studio_core.lab.autopilot import StopReason, amended, stop_words
from studio_core.lab.orchestration import (
    WORKFLOW_SIGNALS,
    character_sheet_workflow_id,
    lab_autopilot_workflow_id,
    lab_generation_workflow_id,
    workflow_parts,
)
from studio_core.text_search import slugify

INTERNAL = ("workflow", "job", "stop", "envelope", "run", "_")


@pytest.mark.parametrize("reason", get_args(StopReason))
@pytest.mark.parametrize("step", ["profile", "concepts", "sheet", "voices", ""])
def test_every_stop_says_what_happened_and_what_to_do(reason: StopReason, step: str) -> None:
    title, detail = stop_words(reason, step, images=2)
    assert title and detail and not title[0].islower() and title.endswith(".")
    assert not any(w in f" {title} {detail} ".lower().split() for w in INTERNAL)


def test_an_instruction_joins_the_words_of_a_request() -> None:
    spec = GenerationSpec(
        media="image", operator="generate", backend_id="fake.image", prompt="Arthur, front view."
    )
    said = amended(spec, "  a  red cap ", "Also: {instruction}.")
    assert said.prompt == "Arthur, front view. Also: a red cap."
    assert amended(spec, "   ", "Also: {instruction}.") == spec


def test_a_workflow_id_names_its_kind_and_its_object() -> None:
    object_id = uuid.uuid4()
    for name in (
        lab_autopilot_workflow_id,
        lab_generation_workflow_id,
        character_sheet_workflow_id,
    ):
        parts = workflow_parts(name(object_id))
        assert parts is not None and parts[1] == object_id and parts[0] in WORKFLOW_SIGNALS
    assert workflow_parts("elsewhere-1") is None


def test_a_name_becomes_a_slug() -> None:
    assert slugify("Élise d’Arc, 2ᵉ du nom") == "elise-d-arc-2e-du-nom"
    assert slugify("Arthur Penn") == "arthur-penn"
