"""Claude as the showrunner and the cinematographer, without Claude (M5-08).

The e2e suite and the production rehearsal write their episodes with these answers. They read
the prompt as Claude would: the characters, the places and the ids are those of the universe
on screen, so an episode can be played in a universe made a minute before.

- an intent with `VOLE` contradicts the canon: two ways out, the first one plays;
- what the person says of the script goes into the last line, and into the title.
"""

from __future__ import annotations

import re
from typing import Any

from studio_core.providers.fake import FakeLLM
from studio_core.providers.llm import LLMCall

KNOWN = re.compile(r"^(?:- |#+ )?([a-z0-9][a-z0-9-]*) \((\w+)\)", re.M)
FACT = "episode-secret"


def _known(call: LLMCall, *kinds: str) -> list[str]:
    return [slug for slug, kind in KNOWN.findall(call.system) if kind in kinds]


def _quoted(prompt: str, before: str) -> str:
    found = re.search(re.escape(before) + r'[^\n]*\n"""\n(.*?)\n"""', prompt, re.S)
    return found.group(1).strip() if found else ""


def _line(speaker: str, text: str, delivery: str = "") -> dict[str, Any]:
    return {"id": None, "speaker": speaker, "delivery": delivery, "text": text}


def write_story(call: LLMCall) -> dict[str, Any]:
    intent = _quoted(call.prompt, "What the creator wants for episode")
    asked = _quoted(call.prompt, "What the creator says now")
    answer: dict[str, Any] = {"look_ups": [], "conflict": None, "script": None, "reply": ""}
    people = _known(call, "character", "creature")
    place = _known(call, "location")[0]
    lead, friend = people[0], people[1] if len(people) > 1 else people[0]
    if "VOLE" in intent:
        return answer | {
            "reply": "Votre idée contredit une règle du canon.",
            "conflict": {
                "explanation": "Le canon dit que personne ici ne peut voler.",
                "options": [
                    {"label": "Faire semblant", "intent": "Le héros rêve qu’il s’envole."},
                    {"label": "Rester au sol", "intent": "Le héros regarde passer un oiseau."},
                ],
            },
        }
    fact = "Une lettre était cachée dans la machine."
    beats = [
        [
            ("hook", "Une machine s’arrête toute seule.", [friend], [], []),
            (
                "setup",
                "Quelque chose brille derrière le hublot.",
                [lead, friend],
                [_line(lead, "Tu as entendu ça ?", "à voix basse")],
                [],
            ),
        ],
        [
            (
                "payoff",
                "Une lettre tombe du tambour, encore tiède.",
                [lead],
                [_line(lead, asked or "Elle est pour moi.", "émerveillé")],
                [
                    {"type": "fact", "fact_id": FACT, "statement": fact},
                    {"type": "learns", "who": lead, "fact_id": FACT},
                ],
            ),
        ],
    ]
    already = re.search(rf"fact {FACT}\b|{FACT}:", call.system)
    script = {
        "title": "La lettre tiède" + (", nouvelle version" if asked else ""),
        "logline": intent.splitlines()[0][:200] if intent else "Une nuit pas comme les autres.",
        "scenes": [
            {
                "location": place,
                "time_of_day": "night",
                "weather": "",
                "beats": [
                    {
                        "id": None,
                        "purpose": purpose,
                        "summary": summary,
                        "cast": list(dict.fromkeys(cast)),
                        "dialogue": lines,
                        "changes": [] if already else changes,
                    }
                    for purpose, summary, cast, lines, changes in scene
                ],
            }
            for scene in beats
        ],
    }
    said = "J’ai repris la fin comme vous le demandez." if asked else "Une nuit, une lettre."
    return answer | {"script": script, "reply": said}


def lower_story(call: LLMCall) -> dict[str, Any]:
    """One shot per beat, their lengths adding up to the episode's."""
    target = float(re.search(r"Length: (\d+) seconds", call.prompt).group(1))  # type: ignore[union-attr]
    script = call.prompt.split("Script, beat by beat:")[1].split("For each shot")[0]
    beats = re.split(r"\n(?=\[ep\d+)", script)[1:]
    note = re.search(r"They ask: (.*)", script)
    per_beat = max(1, round(target / len(beats) / 6))  # shots of about six seconds
    count = per_beat * len(beats)
    each = int(target / count * 2) / 2
    shots = []
    for n, beat in enumerate(beats):
        beat_id = re.match(r"\[(\S+?)\]", beat).group(1)  # type: ignore[union-attr]
        cast = re.search(r"Cast: (.*)", beat).group(1).split(", ")  # type: ignore[union-attr]
        people = [c for c in cast if c != "nobody"]
        lines = re.findall(r"- line (\S+),", beat)
        for k in range(per_beat):
            shots.append(
                {
                    "beat_id": beat_id,
                    "duration_s": each,
                    "framing": ("wide", "medium", "close_up")[(n + k) % 3],
                    "yaw_deg": 0,
                    "pitch_deg": 0,
                    "lens_mm": 35,
                    "move": "push_in" if k else "static",
                    "placements": [
                        {"entity": who, "mark": None, "facing": "camera", "action": "looks around"}
                        for who in people
                    ],
                    "line_ids": lines if k == 0 else [],
                    "description": (
                        f"Beat {n + 1}, shot {k + 1}: they look at the washing machine"
                        + (f" ({note.group(1).strip()})" if note else "")
                        + "."
                    ),
                    "intent": "wonder",
                    "continuous_with_previous": False,
                }
            )
    return {"shots": shots}


def judge(call: LLMCall) -> dict[str, Any]:
    """The rules Claude reads: nothing breaks them, unless the text says `INTERDIT`."""
    excerpt = call.prompt.partition("Excerpt:")[2]
    broken = "INTERDIT" in excerpt
    return {"violated": broken, "evidence": "INTERDIT" if broken else "", "confidence": 0.95}


def with_showrunner(llm: FakeLLM) -> FakeLLM:
    llm.on(purpose="production.write_story", respond=write_story)
    llm.on(purpose="production.lower_story", respond=lower_story)
    llm.responders.append(lambda call: judge(call) if call.purpose.startswith("lint.") else None)
    return llm
