"""ST-44: the continuity sheet. Acceptance: everybody on screen is dressed by one look, nobody's
look changes by itself, clothes no approved image shows are said before anything is drawn."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from studio_core.agents.continuity import ContinuityAgent, SheetBrief
from studio_core.agents.production import ProductionAgents
from studio_core.agents.prompts import PromptLibrary
from studio_core.compiler.continuity import (
    SheetDraft,
    SheetInvalid,
    Wardrobe,
    lower_sheet,
    missing_outfits,
    same_moves,
)
from studio_core.compiler.lowering import CastEntry
from studio_core.config import load_llm_config, load_production_config
from studio_core.ir import CameraSpec, Placement, ShotContract, ShotIR, StoryTime
from studio_core.production.state import Continuity
from studio_core.providers.fake import FakeLLM
from studio_core.settings import AgentModels
from tests.factories import GUS, LAUNDROMAT, MIRA, story

ROOT = Path(__file__).resolve().parents[2]
CONFIG = load_production_config(ROOT / "config")
PEOPLE: Mapping[str, Wardrobe] = {
    "mira": Wardrobe(CastEntry(MIRA, "character", "Mira"), {"raincoat": "Ciré jaune"}),
    "gus": Wardrobe(CastEntry(GUS, "creature", "Gus")),
}
PLACES = {"laundromat": CastEntry(LAUNDROMAT, "location", "Moon Laundromat")}


def shot(number: int, *who: str, scene: int = 1, move: str = "static") -> ShotIR:
    refs = {"mira": MIRA, "gus": GUS}
    return ShotIR(
        shot_id=f"ep14.sh{number:02d}",
        time=StoryTime(episode=14, scene=scene, beat=1),
        location=LAUNDROMAT,
        duration_s=3,
        camera=CameraSpec(framing="medium", move=move),
        placements=[Placement(entity=refs[w]) for w in who],
        contract=ShotContract(),
        description="They look.",
    )


def look(who: str, name: str = "", **changes: Any) -> dict[str, Any]:
    return {
        "id": name or who,
        "who": who,
        "name": name or who,
        "outfit": "usual",
        "clothes": "a navy skirt, slit at the back.",
        "shoes": "bare feet",
        "hair": "loose",
        "jewellery": "none",
        **changes,
    }


def line(number: int, *looks: str, **changes: Any) -> dict[str, Any]:
    return {
        "shot": f"ep14.sh{number:02d}",
        "looks": list(looks),
        "hands": [],
        "things": "",
        "light": "morning sun from the left",
        "behind": "the machines, the door on the right",
        "action": "she turns her head",
        "change": "none",
        "why": "",
        **changes,
    }


def sheet(
    shots: list[ShotIR],
    looks: list[dict[str, Any]],
    lines: list[dict[str, Any]],
    *,
    canon: Mapping[tuple[str, str], str] | None = None,
    **more: Any,
) -> Any:
    draft = {
        "looks": looks,
        "rooms": [{"place": "laundromat", "layout": "the machines along the back wall"}],
        "shots": lines,
        "problems": [],
        **more,
    }
    return lower_sheet(SheetDraft.model_validate(draft), shots, PEOPLE, PLACES, canon or {})


def errors(*args: Any, **more: Any) -> str:
    with pytest.raises(SheetInvalid) as caught:
        sheet(*args, **more)
    return "\n".join(caught.value.errors)


def test_a_sheet_dresses_everybody_in_every_shot() -> None:
    shots = [shot(1, "mira"), shot(2, "mira", "gus")]
    made = sheet(shots, [look("mira"), look("gus")], [line(1, "mira"), line(2, "mira", "gus")])
    assert [k.look_id for k in made.sheet.looks] == ["mira", "gus"]
    assert made.sheet.looks[0].entity == MIRA
    assert made.sheet.looks[0].clothes == "a navy skirt, slit at the back"
    assert [k.entity.slug for k in made.sheet.worn("ep14.sh02")] == ["mira", "gus"]
    assert made.sheet.room(LAUNDROMAT).layout == "the machines along the back wall"

    said = errors(shots, [look("mira"), look("gus")], [line(1, "mira"), line(2, "mira")])
    assert "shot ep14.sh02: give exactly one look to gus" in said
    said = errors(shots, [look("mira")], [line(1, "mira")])
    assert "shots: one line per shot, in this order: ep14.sh01, ep14.sh02" in said


def test_shoes_do_not_appear_by_themselves() -> None:
    """T01: bare feet at the end of a shot, heels at the start of the next."""
    shots = [shot(1, "mira"), shot(2, "mira")]
    looks = [look("mira", "bare"), look("mira", "heels", shoes="black pumps")]
    assert "mira changed look since they were last seen" in errors(
        shots, looks, [line(1, "bare"), line(2, "heels")]
    )
    # No time passes inside a scene: an ellipsis explains nothing there.
    cut = line(2, "heels", change="ellipsis", why="Elle a mis ses chaussures.")
    assert "no time passes inside a scene" in errors(shots, looks, [line(1, "bare"), cut])
    # We see her put them on, or another scene opens: that is a change.
    seen = line(2, "heels", change="shown", why="Elle enfile ses escarpins.")
    assert sheet(shots, looks, [line(1, "bare"), seen]).sheet.shot("ep14.sh02").change == "shown"
    later = [shot(1, "mira"), shot(2, "mira", scene=2)]
    assert sheet(later, looks, [line(1, "bare"), cut]).sheet.shot("ep14.sh02").why


def test_somebody_out_of_the_shot_keeps_what_they_wore() -> None:
    """The whole scene is remembered, not only the shot before."""
    shots = [shot(1, "mira"), shot(2, "gus"), shot(3, "mira")]
    looks = [look("mira", "bare"), look("mira", "heels", shoes="black pumps"), look("gus")]
    said = errors(shots, looks, [line(1, "bare"), line(2, "gus"), line(3, "heels")])
    assert "shot ep14.sh03: mira changed look" in said


def test_an_outfit_nobody_has_an_image_of_stops_the_episode() -> None:
    shots = [shot(1, "mira"), shot(2, "mira")]
    gown = look("mira", "Chemise de nuit", outfit="missing", clothes="a white nightgown")
    made = sheet(shots, [gown], [line(1, "Chemise de nuit"), line(2, "Chemise de nuit")])
    assert not made.sheet.looks[0].pictured and made.sheet.looks[0].outfit is None
    [note] = missing_outfits(made.sheet)
    assert note.severity == "high" and note.shots == ["ep14.sh01", "ep14.sh02"]
    assert "Chemise de nuit" in note.said and note.entity == MIRA

    known = Continuity(wanted=True, sheet=made.sheet)
    assert known.stopped
    known.intended[note.note_id] = "creator@example.com"  # « dessiner d'après les mots »
    assert not known.stopped
    assert Continuity(wanted=True).stopped and not Continuity().stopped


def test_only_approved_outfits_are_worn() -> None:
    shots, lines = [shot(1, "mira")], [line(1, "mira")]
    assert "approved images in usual, raincoat" in errors(
        shots, [look("mira", outfit="ball-gown")], lines
    )
    worn = {("ep14.sh01", "mira"): "raincoat"}
    assert "the canon says mira wears raincoat here" in errors(
        shots, [look("mira")], lines, canon=worn
    )
    made = sheet(shots, [look("mira", outfit="raincoat")], lines, canon=worn)
    assert made.sheet.looks[0].outfit == "raincoat" and missing_outfits(made.sheet) == []
    # Worn in the canon, without an image of its own: their usual image may show it.
    apron = {("ep14.sh01", "gus"): "apron"}
    assert sheet([shot(1, "gus")], [look("gus")], [line(1, "gus")], canon=apron).sheet


def test_what_the_script_contradicts_by_itself_is_said() -> None:
    concern = {
        "topic": "clothes",
        "verdict": "contradiction",
        "severity": "high",
        "shots": ["ep14.sh02", "ep14.sh01"],
        "said": "Elle remet une jupe  qu’elle porte déjà.",
        "fix": "She only fastens the last button.",
    }
    shots = [shot(1, "mira"), shot(2, "mira")]
    lines = [line(1, "mira"), line(2, "mira")]
    [note] = sheet(shots, [look("mira")], lines, problems=[concern]).notes
    assert note.shots == ["ep14.sh01", "ep14.sh02"]
    assert note.said == "Elle remet une jupe qu’elle porte déjà."
    unknown = {**concern, "shots": ["ep14.sh09"]}
    assert "problem 1: unknown shot(s) ep14.sh09" in errors(
        shots, [look("mira")], lines, problems=[unknown]
    )


def test_the_same_camera_move_again_and_again_is_said() -> None:
    rules = CONFIG.continuity
    pushes = [shot(n, "mira", move="push_in" if n > 2 else "static") for n in range(1, 12)]
    [note] = same_moves(pushes, rules)
    assert (note.topic, note.severity, len(note.shots)) == ("rhythm", "medium", 9)
    assert same_moves(pushes[:3], rules) == []  # too few to say
    assert same_moves([shot(n, "mira") for n in range(1, 12)], rules) == []  # a still camera


async def test_claude_reads_the_whole_episode_with_the_official_images() -> None:
    llm = FakeLLM()
    config = load_llm_config(ROOT / "config")
    agents = ProductionAgents(
        llm=llm,
        budget=None,  # type: ignore[arg-type]
        config=config,
        models=AgentModels(),
        prompts=PromptLibrary(ROOT / "agents" / "prompts"),
        production=CONFIG,
    )
    script = story()
    beat = script.scenes[0].beats[0]
    first = shot(1, "gus").model_copy(update={"description": "Gus rolls to the bin."})
    brief = SheetBrief(
        series="Laverie",
        story=script,
        shots=[first, shot(2, "mira", move="push_in")],
        people=PEOPLE,
        things=[],
        places=PLACES,
        canon={("ep14.sh02", "mira"): "raincoat"},
        changes={beat.beat_id: ["Mira wears raincoat"]},
        plans={"laundromat": "room 6 x 4; Séchoir at x -1.2, z -1.5"},
    )
    agent = ContinuityAgent(agents)
    call = agent.sheet(brief).call
    assert call.purpose == "production.write_continuity"
    assert call.model == AgentModels().continuity == AgentModels().art_director  # the best eyes
    assert call.max_tokens >= 4000
    for words in (
        "approved outfits: usual, raincoat (Ciré jaune)",
        "Gus rolls to the bin.",
        "The script says: Mira wears raincoat",
        "the canon says they wear raincoat",
        "Séchoir at x -1.2",
    ):
        assert words in call.prompt, words
    assert "French" in call.system
    assert agent.price("write_continuity", 12, words=9000) < 1

    # What the creator asks to change comes with the sheet they read.
    made = sheet(brief.shots, [look("gus"), look("mira")], [line(1, "gus"), line(2, "mira")])
    again = SheetBrief(**{**brief.__dict__, "current": made.sheet, "note": "elle est pieds nus"})
    prompt = agent.sheet(again).call.prompt
    assert "They ask: elle est pieds nus" in prompt and "a navy skirt" in prompt


def test_ids_of_notes_worked_out_again_do_not_move() -> None:
    gown = look("mira", outfit="missing")
    made = sheet([shot(1, "mira")], [gown], [line(1, "mira")]).sheet
    assert missing_outfits(made)[0].note_id == missing_outfits(made)[0].note_id
