"""L1-05: one-shot Claude actions through the API, with FakeLLM (never a paid call).

Acceptance: answers validated by Pydantic (EntityProfile); 3 attempts, then a readable
RFC 9457 error; every attempt's cost in cost_ledger with scope 'lab'.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select

from services.api.main import create_app
from studio_core.assets import AssetService, ObjectStore
from studio_core.config import BudgetConfig
from studio_core.db import models
from studio_core.db.session import Database
from studio_core.media.synth import solid_png
from studio_core.providers.fake import FakeLLM
from studio_core.providers.llm import LLMCall, LLMClient
from studio_core.providers.tracing import GenerationEvent, TracedLLM
from tests.conftest import make_settings, make_token

pytestmark = pytest.mark.integration
AUTH = {"Authorization": f"Bearer {make_token()}"}
GOOD_PROFILE: dict[str, Any] = {
    "name": "Zoé",
    "names": ["Zoé Vasquez", "Zo", "Zoé"],
    "logline": "A girl who repairs the laundromat's machines at night.",
    "core": [
        {"key": "silhouette", "value": "small, round, oversized raincoat"},
        {"key": "face", "value": "freckles, gap tooth"},
    ],
    "surface": [{"key": "outfit", "value": "yellow raincoat, red boots"}],
    "palette": ["#F2C14E", "#D1495B", "#00798C"],
    "personality": "curious, stubborn",
    "voice_brief": "bright, fast",
    "donts": ["never glasses", " "],
    "tags": ["Pluie", "pluie", "enfant"],
    "generation_prompt": "a small girl in a yellow raincoat, full body, neutral background",
}


@dataclass
class Recorder:
    events: list[GenerationEvent] = field(default_factory=list)

    async def generation(self, event: GenerationEvent) -> None:
        self.events.append(event)


@dataclass
class Assist:
    api: httpx.AsyncClient
    app: FastAPI
    llm: FakeLLM
    traces: Recorder


@pytest.fixture
async def make(
    db: Database, migrated_url: str, object_store: ObjectStore
) -> AsyncIterator[Callable[..., Any]]:
    clients: list[httpx.AsyncClient] = []

    async def build(*responders: Any, default: Any = None, llm: bool = True) -> Assist:
        fake = FakeLLM(*responders, default=default)
        traces = Recorder()
        client: LLMClient | None = TracedLLM(fake, traces) if llm else None
        app = create_app(
            settings=make_settings(migrated_url), db=db, store=object_store, assist_llm=client
        )
        api = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test/api/v1", headers=AUTH
        )
        clients.append(api)
        return Assist(api, app, fake, traces)

    yield build
    for client in clients:
        await client.aclose()


def key() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid.uuid4())}


async def universe(api: httpx.AsyncClient) -> str:
    r = await api.post("/universes", json={"slug": f"moon-{uuid.uuid4().hex[:6]}", "name": "Moon"})
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


async def draft(api: httpx.AsyncClient, uid: str, name: str = "Zoé") -> dict[str, Any]:
    r = await api.post(f"/universes/{uid}/drafts", json={"kind": "character", "name": name})
    assert r.status_code == 201, r.text
    entity: dict[str, Any] = r.json()["entity"]
    return entity


async def image(db: Database, store: ObjectStore, rgb: tuple[int, int, int]) -> models.Asset:
    async with db.session() as s:
        stored = await AssetService(s, store, None, presign_ttl_s=60).put(  # type: ignore[arg-type]
            solid_png(8, 8, rgb), mime="image/png", analyze=False
        )
        return stored.asset


async def ledger(db: Database) -> list[models.CostLedgerEntry]:
    async with db.session() as s:
        rows = await s.scalars(
            select(models.CostLedgerEntry).order_by(models.CostLedgerEntry.created_at)
        )
        return list(rows.all())


def bare(value: Any) -> Any:
    """An IR dump without its `ir_version` stamps."""
    if isinstance(value, dict):
        return {k: bare(v) for k, v in value.items() if k != "ir_version"}
    if isinstance(value, list):
        return [bare(v) for v in value]
    return value


def mention(entity: dict[str, Any], label: str) -> dict[str, Any]:
    return {
        "kind": "mention",
        "entity": {"entity_id": entity["id"], "slug": entity["slug"]},
        "label": label,
    }


def text(value: str) -> dict[str, Any]:
    return {"kind": "text", "text": value}


# ------------------------------------------------------------------ structure-profile
async def test_a_description_and_images_become_a_validated_profile_billed_to_the_lab(
    make: Callable[..., Any], db: Database, object_store: ObjectStore
) -> None:
    lab = await make(default=GOOD_PROFILE)
    uid = await universe(lab.api)
    zoe = await draft(lab.api, uid)
    sketch = await image(db, object_store, (250, 200, 0))
    r = await lab.api.post(
        "/assist/structure-profile",
        json={
            "entity_id": zoe["id"],
            "description": {"segments": [text("une petite fille en ciré jaune")]},
            "asset_ids": [str(sketch.id)],
        },
    )
    assert r.status_code == 200, r.text
    out = r.json()
    profile = out["profile"]
    assert (profile["kind"], profile["name"], profile["palette"]) == (
        "character",
        "Zoé",
        ["#F2C14E", "#D1495B", "#00798C"],
    )
    assert profile["core"] == {
        "silhouette": "small, round, oversized raincoat",
        "face": "freckles, gap tooth",
    }
    assert profile["donts"] == ["never glasses"]
    assert profile["tags"] == ["Pluie", "enfant"]
    assert bare(profile["generation_prompt"]["segments"]) == [
        text("a small girl in a yellow raincoat, full body, neutral background")
    ]
    assert out["names"] == ["Zoé Vasquez", "Zo"]
    assert (out["base_revision"], out["attempts"], out["model"]) == (1, 1, "claude-opus-5-5")

    [call] = lab.llm.calls
    assert (call.purpose, call.model, call.effort) == (
        "assist.structure_profile",
        "claude-opus-5-5",
        "medium",
    )
    assert [i.sha256 for i in call.images] == [sketch.sha256]
    assert "Moon" in call.system and "Mode: copilot." in call.system
    assert "une petite fille en ciré jaune" in call.prompt
    assert "Current profile (revision 1)" in call.prompt

    rows = await ledger(db)
    assert [(r.kind, r.scope, r.provider, r.unit) for r in rows] == [
        ("reservation", "lab", "claude-opus-5-5", "tokens"),
        ("settlement", "lab", "claude-opus-5-5", "tokens"),
    ]
    assert rows[1].usd == Decimal(str(out["cost_usd"])) > 0
    assert rows[0].usd >= rows[1].usd  # the reservation held the most expensive case
    assert [e.trace_id for e in lab.traces.events] == [out["trace_id"]]

    # A proposal only: the draft keeps its revision 1 until a person applies it.
    revisions = (await lab.api.get(f"/entities/{zoe['id']}/profile")).json()["items"]
    assert [p["revision"] for p in revisions] == [1]


async def test_an_invalid_answer_is_sent_back_with_its_errors(
    make: Callable[..., Any], db: Database
) -> None:
    answers = iter([{**GOOD_PROFILE, "palette": ["yellow"]}, GOOD_PROFILE])
    lab = await make(lambda call: next(answers))
    uid = await universe(lab.api)
    zoe = await draft(lab.api, uid)
    r = await lab.api.post("/assist/structure-profile", json={"entity_id": zoe["id"]})
    assert r.status_code == 200, r.text
    assert r.json()["attempts"] == 2

    first, second = lab.llm.calls
    assert "<errors>" not in first.prompt
    assert '"palette":["yellow"]' in second.prompt.replace(" ", "")
    assert "palette: Value error, palette colours must be #RRGGBB" in second.prompt
    rows = [r for r in await ledger(db) if r.kind == "settlement"]
    assert len(rows) == 2 and all(r.scope == "lab" for r in rows)  # both were billed
    assert sum(r.usd for r in rows) == Decimal(str(r.json()["cost_usd"]))
    assert len({e.trace_id for e in lab.traces.events}) == 1  # one trace, two calls


async def test_three_invalid_answers_end_in_a_readable_problem(
    make: Callable[..., Any], db: Database
) -> None:
    lab = await make(default={**GOOD_PROFILE, "palette": ["yellow"], "generation_prompt": ""})
    uid = await universe(lab.api)
    zoe = await draft(lab.api, uid)
    r = await lab.api.post("/assist/structure-profile", json={"entity_id": zoe["id"]})
    assert r.status_code == 502
    assert r.headers["content-type"].startswith("application/problem+json")
    problem = r.json()
    assert (problem["code"], problem["attempts"]) == ("agent_output_invalid", 3)
    assert problem["title"] == "Claude's answer could not be used"
    assert problem["detail"].startswith("Claude did not return a valid profile after 3 attempts: ")
    assert problem["errors"] == ["generation_prompt: must not be empty"]
    assert len(lab.llm.calls) == 3
    settled = [r for r in await ledger(db) if r.kind == "settlement"]
    assert len(settled) == 3 and {r.scope for r in settled} == {"lab"}
    assert Decimal(problem["cost_usd"]) == sum(r.usd for r in settled)


async def test_only_a_draft_is_structured_and_claude_must_be_configured(
    make: Callable[..., Any],
) -> None:
    lab = await make(default=GOOD_PROFILE)
    uid = await universe(lab.api)
    r = await lab.api.post(
        f"/universes/{uid}/entities",
        json={"kind": "character", "slug": "mira", "name": "Mira"},
        headers=key(),
    )
    mira = r.json()["entity"]
    refused = await lab.api.post("/assist/structure-profile", json={"entity_id": mira["id"]})
    assert refused.status_code == 409 and refused.json()["lifecycle"] == "canonical"
    assert lab.llm.calls == []

    none = await make(llm=False)
    zoe = await draft(none.api, uid)
    r = await none.api.post("/assist/structure-profile", json={"entity_id": zoe["id"]})
    assert r.status_code == 503 and "ANTHROPIC_API_KEY" in r.json()["detail"]


async def test_an_action_is_priced_before_and_refused_past_the_lab_cap(
    make: Callable[..., Any], db: Database
) -> None:
    lab = await make(default=GOOD_PROFILE)
    uid = await universe(lab.api)
    zoe = await draft(lab.api, uid)
    r = await lab.api.post(
        "/assist/estimate", json={"action": "structure_profile", "entity_id": zoe["id"]}
    )
    assert r.status_code == 200, r.text
    estimate = r.json()
    assert (estimate["action"], estimate["model"]) == ("structure_profile", "claude-opus-5-5")
    # Opus 5.5 at 20 $ per million output tokens: 8,000 tokens of output budget alone.
    assert 0.16 < estimate["estimated_usd"] < 0.2
    assert estimate["max_usd"] == pytest.approx(3 * estimate["estimated_usd"])
    assert [c["scope"] for c in estimate["caps"]] == ["lab", "daily"]
    assert (estimate["blocking"], estimate["requires_confirmation"]) == (None, False)
    assert lab.llm.calls == [] and await ledger(db) == []

    config: BudgetConfig = lab.app.state.budget_config
    lab.app.state.budget_config = config.model_copy(update={"lab_daily_cap_usd": Decimal("0.01")})
    blocked = await lab.api.post(
        "/assist/estimate", json={"action": "structure_profile", "entity_id": zoe["id"]}
    )
    assert blocked.json()["blocking"] == "lab"
    r = await lab.api.post("/assist/structure-profile", json={"entity_id": zoe["id"]})
    assert r.status_code == 409 and r.json()["code"] == "budget_exceeded"
    assert lab.llm.calls == []


# ------------------------------------------------------------------ improve-prompt
async def test_an_improved_prompt_keeps_its_mentions_bound(
    make: Callable[..., Any], db: Database, object_store: ObjectStore
) -> None:
    answers = iter(
        [
            {"text": "[[gus]] et [[{slug}]]", "changes": []},
            {
                "text": "Full shot of [[{slug}]] in a yellow raincoat, neon rain, "
                "lit like [[ref:1]]",
                "changes": ["cadrage précisé", "lumière décrite"],
            },
        ]
    )
    zoe_slug: dict[str, str] = {}

    def respond(call: LLMCall) -> dict[str, Any]:
        answer = next(answers)
        return {**answer, "text": answer["text"].replace("{slug}", zoe_slug["slug"])}

    lab = await make(respond)
    uid = await universe(lab.api)
    zoe = await draft(lab.api, uid)
    zoe_slug["slug"] = zoe["slug"]
    sketch = await image(db, object_store, (0, 120, 140))
    doc = {
        "segments": [
            mention(zoe, "Zo"),
            text(" sous la pluie comme "),
            {"kind": "ref", "asset_id": str(sketch.id)},
        ],
        "language": "fr",
    }
    r = await lab.api.post(
        "/assist/improve-prompt",
        json={
            "universe_id": uid,
            "prompt_doc": doc,
            "goal": "plus cinématique",
            "backend_id": "fake.video",
        },
    )
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["attempts"] == 2
    assert out["changes"] == ["cadrage précisé", "lumière décrite"]
    assert bare(out["prompt_doc"]) == {
        "segments": [
            text("Full shot of "),
            mention(zoe, "Zoé"),  # bound to the entity, with its current name
            text(" in a yellow raincoat, neon rain, lit like "),
            {"kind": "ref", "asset_id": str(sketch.id)},
        ],
        "language": "fr",
    }
    first, second = lab.llm.calls
    assert f"[[{zoe['slug']}]] sous la pluie comme [[ref:1]]" in first.prompt
    assert "video generation" in first.prompt and "plus cinématique" in first.prompt
    assert "[[gus]] is not a mention of the prompt" in second.prompt
    assert first.model == "claude-opus-5-5" and first.effort == "low"


# ------------------------------------------------------------------ suggest-tags
async def test_outputs_get_suggested_tags_and_detected_metadata(
    make: Callable[..., Any], db: Database, object_store: ObjectStore
) -> None:
    lab = await make(
        default={
            "items": [
                {
                    "index": 2,
                    "tags": ["Profil", "nuit", "Mira"],
                    "view_yaw": 90,
                    "expression": None,
                    "pose": "idle",
                    "framing": "medium",
                    "lighting": "night",
                },
                {
                    "index": 1,
                    "tags": ["trois-quarts", "sourire"],
                    "view_yaw": -40,
                    "expression": "joy",
                    "pose": None,
                    "framing": None,
                    "lighting": None,
                },
            ]
        }
    )
    uid = await universe(lab.api)
    first = await image(db, object_store, (200, 30, 30))
    second = await image(db, object_store, (30, 30, 200))
    async with db.session() as s:
        generation = models.Generation(
            universe_id=uuid.UUID(uid),
            media="image",
            operator="generate",
            backend_id="fake.image",
            model="fake",
            spec={
                "media": "image",
                "operator": "generate",
                "backend_id": "fake.image",
                "prompt": "Mira",
            },
            created_by="creator@example.com",
            status="completed",
        )
        s.add(generation)
        await s.flush()
        outputs = [
            models.GenerationOutput(
                generation_id=generation.id,
                index=0,
                asset_id=first.id,
                attrs={"preset": "three_quarter_left", "view_yaw": -45},
            ),
            models.GenerationOutput(
                generation_id=generation.id, index=1, asset_id=second.id, tags=["mira"]
            ),
        ]
        s.add_all(outputs)
        await s.flush()
        ids = [str(o.id) for o in outputs]

    r = await lab.api.post("/assist/suggest-tags", json={"output_ids": ids})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["model"] == "claude-haiku-5-5"
    assert [(i["output_id"], i["tags"]) for i in out["items"]] == [
        (ids[0], ["trois-quarts", "sourire"]),
        (ids[1], ["Profil", "nuit"]),  # "Mira" is already a tag of the output
    ]
    assert out["items"][1]["attrs"]["view_yaw"] == 90
    [call] = lab.llm.calls
    assert [i.sha256 for i in call.images] == [first.sha256, second.sha256]
    assert "Image 1 was asked as: preset three_quarter_left, view_yaw -45." in call.prompt
    assert "Image 2 already has the tags: mira" in call.prompt

    async with db.session() as s:
        stored = {o.id: o for o in await s.scalars(select(models.GenerationOutput))}
    one, two = (stored[uuid.UUID(i)] for i in ids)
    assert one.suggested_tags == ["trois-quarts", "sourire"]
    assert one.attrs == {
        "preset": "three_quarter_left",
        "view_yaw": -45,
        "detected": {"view_yaw": -40, "expression": "joy"},
    }
    assert two.attrs["detected"] == {
        "view_yaw": 90,
        "pose": "idle",
        "framing": "medium",
        "lighting": "night",
    }
    assert two.tags == ["mira"]  # suggestions never touch the accepted tags


# ------------------------------------------------------------------ voice-brief
async def test_a_voice_brief_fits_the_voice_design_limits(make: Callable[..., Any]) -> None:
    good = {
        "description": "A bright, quick young girl's voice, slightly husky, playful.",
        "sample_text": "Attends, attends ! Je crois que la machine numéro trois "
        "fait encore ce bruit bizarre, tu entends ? On va la réparer ce soir.",
    }
    answers = iter([{**good, "description": "girl"}, good])
    lab = await make(lambda call: next(answers))
    uid = await universe(lab.api)
    zoe = await draft(lab.api, uid)
    r = await lab.api.post(
        "/assist/voice-brief", json={"entity_id": zoe["id"], "notes": "rapide, enjouée"}
    )
    assert r.status_code == 200, r.text
    assert (r.json()["description"], r.json()["attempts"]) == (good["description"], 2)
    assert "description: 4 characters, must be 20 to 1000" in lab.llm.calls[1].prompt
    assert "rapide, enjouée" in lab.llm.calls[0].prompt


async def test_a_dialogue_gives_each_voice_its_lines(make: Callable[..., Any]) -> None:
    def said(*speakers: int) -> dict[str, Any]:
        return {"lines": [{"speaker": s, "text": f"Réplique {n}."} for n, s in enumerate(speakers)]}

    answers = iter([said(1, 1, 1), said(1, 2, 1, 2)])  # one voice alone, then a real exchange
    lab = await make(lambda call: next(answers))
    uid = await universe(lab.api)
    zoe = await draft(lab.api, uid)
    body = {
        "universe_id": uid,
        "speakers": [{"name": "Zoé", "entity_id": zoe["id"]}, {"name": "George"}],
        "count": 4,
        "notes": "la machine numéro trois",
    }
    r = await lab.api.post("/assist/voice-dialogue", json=body)
    assert r.status_code == 200, r.text
    assert [line["speaker"] for line in r.json()["lines"]] == [0, 1, 0, 1]
    assert r.json()["attempts"] == 2 and "both must speak" in lab.llm.calls[1].prompt
    assert "la machine numéro trois" in lab.llm.calls[0].prompt
    assert "George" in lab.llm.calls[0].prompt
    stranger = {**body, "speakers": [{"name": "?", "entity_id": str(uuid.uuid4())}] * 2}
    assert (await lab.api.post("/assist/voice-dialogue", json=stranger)).status_code == 404


# ------------------------------------------------------------------ compare-identity (ST-17)
IDENTITY = {
    "aspects": [
        {"aspect": "face", "verdict": "same", "note": "Même visage rond."},
        {"aspect": "silhouette", "verdict": "same", "note": "Même carrure."},
        {"aspect": "hair", "verdict": "differs", "note": "Cheveux plus courts que sur l'ancre."},
        {"aspect": "clothes", "verdict": "unclear", "note": "Le cadrage coupe les vêtements."},
        {"aspect": "style", "verdict": "same", "note": "Même trait."},
    ],
    "summary": "Vérifiez la coiffure.",
}


async def test_an_image_is_compared_with_the_approved_references_aspect_by_aspect_without_score(
    make: Callable[..., Any], db: Database, object_store: ObjectStore
) -> None:
    incomplete = {**IDENTITY, "aspects": IDENTITY["aspects"][:4]}  # no style
    answers = iter([incomplete, IDENTITY])
    lab = await make(lambda call: next(answers))
    uid = await universe(lab.api)
    zoe = await draft(lab.api, uid)
    view = await image(db, object_store, (10, 120, 10))
    anchor = await image(db, object_store, (200, 30, 30))
    retired = await image(db, object_store, (90, 90, 90))
    candidate = await image(db, object_store, (30, 30, 200))
    compared = await image(db, object_store, (220, 220, 20))

    body = {"action": "compare_identity", "entity_id": zoe["id"], "asset_id": str(compared.id)}
    r = await lab.api.post("/assist/estimate", json=body)
    assert r.status_code == 422, r.text  # nothing approved yet: nothing to compare with
    assert "no approved image reference" in r.json()["detail"]

    async with db.session() as s:
        entity_id = uuid.UUID(zoe["id"])
        s.add_all(
            [
                models.CapsuleItem(
                    entity_id=entity_id,
                    asset_id=view.id,
                    role="view",
                    view_yaw=90,
                    status="approved",
                ),
                models.CapsuleItem(
                    entity_id=entity_id,
                    asset_id=anchor.id,
                    role="anchor",
                    is_anchor=True,
                    status="approved",
                ),
                models.CapsuleItem(
                    entity_id=entity_id, asset_id=retired.id, role="view", status="retired"
                ),
                models.CapsuleItem(
                    entity_id=entity_id, asset_id=candidate.id, role="view", status="candidate"
                ),
            ]
        )

    r = await lab.api.post("/assist/estimate", json=body)
    assert r.status_code == 200, r.text
    assert (r.json()["action"], r.json()["model"]) == ("compare_identity", "claude-opus-5-5")
    assert r.json()["estimated_usd"] > 0
    assert lab.llm.calls == []  # an estimate calls nobody

    before = len(await ledger(db))
    r = await lab.api.post("/assist/compare-identity", json=body, headers=key())
    assert r.status_code == 200, r.text
    out = r.json()
    # The anchor first, then the other approved reference; the image compared comes last.
    assert out["references"] == [str(anchor.id), str(view.id)]
    assert [i.sha256 for i in lab.llm.calls[0].images] == [
        anchor.sha256,
        view.sha256,
        compared.sha256,
    ]
    assert "anchor; view, yaw 90" in lab.llm.calls[0].prompt
    assert "Give no score" in lab.llm.calls[0].prompt
    # The answer without style was sent back with its error, then fixed.
    assert out["attempts"] == 2
    assert "give exactly one entry for each of face" in lab.llm.calls[1].prompt
    assert [(a["aspect"], a["verdict"]) for a in out["aspects"]] == [
        ("face", "same"),
        ("silhouette", "same"),
        ("hair", "differs"),
        ("clothes", "unclear"),
        ("style", "same"),
    ]
    assert out["summary"] == "Vérifiez la coiffure."
    assert not {"score", "confidence", "identity"} & set(out)
    settled = [e.scope for e in (await ledger(db))[before:] if e.kind == "settlement"]
    assert settled == ["lab", "lab"]  # each attempt is paid


# ------------------------------------------------------------------ location-directions (ST-20)
def directions(*prompts: str) -> dict[str, Any]:
    axes = ["architecture", "composition", "mood", "light"]
    return {
        "directions": [
            {"axis": axes[i % 4], "title": f"Piste {i + 1}", "pitch": "Autre chose.", "prompt": p}
            for i, p in enumerate(prompts)
        ]
    }


DIFFERENT = (
    "A 24-hour laundromat in an old red brick building, huge glowing shop window, wide shot",
    "Top-down view of a laundromat interior, machines forming a strict grid on checkered tiles",
    "Abandoned dusty laundromat, forgotten clothes in open dryers, peeling posters, melancholy",
    "Night street with rain, a single pink neon sign reflecting on wet asphalt, strong contrast",
)


async def test_a_place_gets_directions_that_really_differ_each_its_own_prompt(
    make: Callable[..., Any], db: Database
) -> None:
    """ST-20: four directions, each changing another axis; prompts that say the same picture
    are sent back; the call is priced first and billed to the Lab; only a place gets them."""
    same = "A laundromat at night with washing machines and a neon sign, wide establishing shot"
    answers = iter(
        [directions(same, same + " please", DIFFERENT[2], DIFFERENT[3]), directions(*DIFFERENT)]
    )
    lab = await make(lambda call: next(answers))
    uid = await universe(lab.api)
    r = await lab.api.post(
        f"/universes/{uid}/drafts", json={"kind": "location", "name": "La Lavomatique"}
    )
    assert r.status_code == 201, r.text
    place = r.json()["entity"]
    body = {"entity_id": place["id"], "count": 4, "notes": "plutôt la nuit"}

    estimate = await lab.api.post(
        "/assist/estimate", json={"action": "location_directions", **body}
    )
    assert estimate.status_code == 200, estimate.text
    assert estimate.json()["action"] == "location_directions"
    assert estimate.json()["estimated_usd"] > 0
    assert lab.llm.calls == []  # an estimate calls nobody

    r = await lab.api.post("/assist/location-directions", json=body, headers=key())
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["attempts"] == 2
    assert [d["axis"] for d in out["directions"]] == [
        "architecture",
        "composition",
        "mood",
        "light",
    ]
    assert [d["prompt"] for d in out["directions"]] == list(DIFFERENT)
    assert "directions 1 and 2 are the same picture" in lab.llm.calls[1].prompt
    assert "La Lavomatique" in lab.llm.calls[0].prompt
    assert "plutôt la nuit" in lab.llm.calls[0].prompt
    rows = await ledger(db)
    assert rows and all(r.scope == "lab" for r in rows)

    zoe = await draft(lab.api, uid)
    r = await lab.api.post(
        "/assist/location-directions", json={**body, "entity_id": zoe["id"]}, headers=key()
    )
    assert r.status_code == 422, r.text
