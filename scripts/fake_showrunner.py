"""Claude as the showrunner and the cinematographer, without Claude (M5-08).

The e2e suite and the production rehearsal write their episodes with these answers. They read
the prompt as Claude would: the characters, the places and the ids are those of the universe
on screen, so an episode can be played in a universe made a minute before.

- an intent with `VOLE` contradicts the canon: two ways out, the first one plays;
- what the person says of the script goes into the last line, and into the title;
- in the panel (`talk`, M5-06): "refais" makes the shot on screen again with those words,
  "script", "fin" or "réplique" gives a script, anything else a reply.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from studio_core.providers.fake import FakeLLM
from studio_core.providers.llm import LLMCall

KNOWN = re.compile(r"^(?:- |#+ )?([a-z0-9][a-z0-9-]*) \((\w+)\)", re.M)


def _known(call: LLMCall, *kinds: str) -> list[str]:
    return [slug for slug, kind in KNOWN.findall(call.system) if kind in kinds]


def _quoted(prompt: str, before: str) -> str:
    found = re.search(re.escape(before) + r'[^\n]*\n"""\n(.*?)\n"""', prompt, re.S)
    return found.group(1).strip() if found else ""


def _line(speaker: str, text: str, delivery: str = "") -> dict[str, Any]:
    return {"id": None, "speaker": speaker, "delivery": delivery, "text": text}


def talk(call: LLMCall) -> dict[str, Any]:
    asked = _quoted(call.prompt, "What the creator says now")
    here = re.search(r"On the creator's screen now: shot (\d+)", call.prompt)
    said = asked.lower()
    if here and "refais" in said:
        again = {"step": "storyboard", "shots": [int(here.group(1))], "note": asked}
        reply = f"Je peux refaire l’image du plan {here.group(1)} ainsi."
        return _answer(redo=again, reply=reply)
    if "VOLE" in asked or any(word in said for word in ("script", "fin", "réplique")):
        return {**write_story(call), "redo": None}
    return _answer(redo=None, reply="L’épisode tient en deux scènes. Que voulez-vous y changer ?")


def _answer(**said: Any) -> dict[str, Any]:
    return {"look_ups": [], "conflict": None, "script": None, "reply": "", **said}


def _keep_ids(script: dict[str, Any], prompt: str) -> None:
    """The beats and the lines it rewrites are those of the script it was shown."""
    beats = re.findall(r"^\[(\S+?)\] scene", prompt, re.M)
    lines = re.findall(r"^- line (\S+?),", prompt, re.M)
    written = [b for scene in script["scenes"] for b in scene["beats"]]
    if len(beats) == len(written):
        for beat, known in zip(written, beats, strict=True):
            beat["id"] = known
    said = [line for beat in written for line in beat["dialogue"]]
    if len(lines) == len(said):
        for line, known in zip(said, lines, strict=True):
            line["id"] = known


def write_story(call: LLMCall) -> dict[str, Any]:
    intent = _quoted(call.prompt, "What the creator wants for episode")
    asked = _quoted(call.prompt, "What the creator says now")
    answer = _answer()
    people = _known(call, "character", "creature")
    place = _known(call, "location")[0]
    lead, friend = people[0], people[1] if len(people) > 1 else people[0]
    if "VOLE" in intent or "VOLE" in asked:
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
    # What it reveals is new in each episode, as many of a universe are published.
    told = re.search(r"wants for episode (\d+)", call.prompt)
    number = told.group(1) if told else "0"
    fact_id = f"secret-{number}"
    fact = f"Une lettre était cachée dans la machine, dit l’épisode {number}."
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
                    {"type": "fact", "fact_id": fact_id, "statement": fact},
                    {"type": "learns", "who": lead, "fact_id": fact_id},
                ],
            ),
        ],
    ]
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
                        "changes": changes,
                    }
                    for purpose, summary, cast, lines, changes in scene
                ],
            }
            for scene in beats
        ],
    }
    _keep_ids(script, call.prompt)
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
                        # Its own words in each episode: the fakes draw the same image
                        # for the same request.
                        f"Beat {n + 1}, shot {k + 1} of {beat_id.partition('.')[0]}: "
                        "they look at the washing machine"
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


Wrong = Callable[[int, str], tuple[str, str, list[int]] | None]


def fine(depth: int, question: str) -> tuple[str, str, list[int]] | None:
    """What the fake judge finds wrong by default: nothing."""
    return None


def third_hand(depth: int, question: str) -> tuple[str, str, list[int]] | None:
    """A model that draws hands badly, the first time."""
    if depth == 0 and "free of visible faults" in question:
        return ("Une troisième main apparaît.", "Every character has two hands.", [])
    return None


def judge_clip(call: LLMCall, wrong: Wrong | None = None) -> dict[str, Any]:
    """An answer to each question about a clip: yes, unless `wrong(depth, question)` says what
    is seen, how to fix it and on which images. `depth`: 0 for a first version, 1 for its repair."""
    if wrong is None:
        wrong = third_hand if "ses deux mains" in call.prompt else fine
    asked = call.prompt.split("Answer every question below", 1)[1]
    depth = int(call.metadata.get("depth", 0))
    answers = []
    for number, text in re.findall(r"^(\d+)\. (.+)$", asked, flags=re.M):
        found = wrong(depth, text)
        seen, fix, images = found or ("", "", [])
        answers.append(
            {
                "question": int(number),
                "verdict": "no" if found else "yes",
                "confidence": 0.95,
                "images": images,
                "seen": seen,
                "fix": fix,
            }
        )
    return {"answers": answers}


def with_showrunner(llm: FakeLLM) -> FakeLLM:
    llm.on(purpose="production.write_story", respond=write_story)
    llm.on(purpose="production.talk", respond=talk)
    llm.on(purpose="production.lower_story", respond=lower_story)
    llm.on(purpose="production.judge_clip", respond=judge_clip)
    llm.responders.append(lambda call: judge(call) if call.purpose.startswith("lint.") else None)
    return llm
