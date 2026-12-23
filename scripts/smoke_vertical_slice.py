"""Real vertical slice (ticket L1-13): the Lab journey on real models, about 1.6 $. By hand.

    uv run python scripts/smoke_vertical_slice.py --dry-run   # every request and the total
    uv run python scripts/smoke_vertical_slice.py             # asks once before spending
    uv run python scripts/smoke_vertical_slice.py --fake      # fake back ends, nothing paid

Four concepts -> sheet with the first concept as @Image1 (6 views, 4 expressions) -> identity
of every view against that anchor (DINOv2 on Modal, `identity_threshold` of
config/capsules.yaml) -> a Claude judge on the same pictures (strict JSON) -> a 6 s Muse Video 2
clip of the anchor. Every call is priced first and reserved through BudgetGuard (scope
`system`), every request is written to disk with its sha256 before it is sent and every output
is copied to the object store (hard rules 2, 6, 7). The HTML report (contact sheet, prompts,
references, scores, costs, checks) goes to docs/smoke/ for a real run, to the run folder with
--fake.

Needs the local stack (docker compose, `uv run alembic upgrade head`) and, for a real run,
META_MODEL_API_KEY (or FAL_KEY with --provider fal), ANTHROPIC_API_KEY, MODAL_TOKEN_ID and
MODAL_TOKEN_SECRET with the embedder deployed (`modal deploy infra/modal/embed.py`). The test
(tests/integration/test_smoke_vertical_slice.py) runs it with --fake only (rule 1).
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import html
import json
import sys
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from _smoke import Checks, Smoke, arguments
from pydantic import BaseModel, ConfigDict, Field

from studio_core.agents.prompts import PromptLibrary
from studio_core.agents.structured import estimate_call, run_structured
from studio_core.assets import ImageEmbedder, ModalEmbedder
from studio_core.assets.embeddings import FingerprintEmbedder, cosine
from studio_core.config import (
    LLMConfig,
    load_capsules_config,
    load_embedding_config,
    load_lab_presets,
    load_llm_config,
)
from studio_core.db import models
from studio_core.errors import ConfigError
from studio_core.ir.generation import ReferenceItem, RefRole
from studio_core.ir.lab import GenerationSpec, SpecReference
from studio_core.lab.sheets import SheetCell, SheetSet, SheetSetRequest, cell_prompt, expand_set
from studio_core.media import MediaTools
from studio_core.providers.base import (
    OUTPUT_SIZES,
    JobState,
    ProviderRequest,
    ResolvedReference,
    ResolvedReferences,
)
from studio_core.providers.fake import FakeLLM
from studio_core.providers.llm import LLMCall, LLMClient, LLMImage
from studio_core.providers.params import check_params

ROOT = Path(__file__).resolve().parents[1]
NAME = "Arthur Penn"
DESCRIPTION = (
    "a lanky inventor in his fifties, long face, round brass glasses, wild grey hair, "
    "mustard knitted pullover with leather elbow patches, brown corduroy trousers, slightly "
    "stooped; 2D animated feature style, clean lines, warm palette"
)
VIDEO_PROMPT = (
    "@Image1 walks into his cluttered workshop, stops, turns to the camera and waves with a "
    "shy smile. Warm afternoon light through the window, slow camera push-in. Keep him exactly "
    "as in @Image1."
)
SHEETS = (
    SheetSetRequest(set="views"),
    SheetSetRequest(set="expressions", only=["neutral", "joy", "anger", "surprise"]),
)
VIDEO_S, VIDEO_RATIO = 6, "16:9"
CONCEPTS = 4
# A 1x1 grey PNG: the placeholder reference of the priced plan (build() is pure, the price
# does not depend on the picture).
PLACEHOLDER_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAAAAAA6fptVAAAACklEQVR4nGNoAAAAggCBd81ytgAAAABJRU5ErkJggg=="
)


# ------------------------------------------------------------------ judge answer
class ViewVerdict(BaseModel):
    model_config = ConfigDict(extra="forbid")

    index: int = Field(ge=1)
    same_character: bool
    score: float = Field(ge=0, le=1)
    note: str = Field(max_length=300)


class JudgeAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    views: list[ViewVerdict]


# ------------------------------------------------------------------ back ends
@dataclass
class Kit:
    """The back ends of one run: real ones with their keys, or the fakes of the tests."""

    image_id: str
    video_id: str
    image: Any
    video: Any
    embedder: ImageEmbedder
    llm: LLMClient
    judge_model: str
    fake: bool


def real_kit(smoke: Smoke, provider: str) -> Kit:
    image, _ = smoke.backend(f"{provider}.muse-image-2", "image")
    video, _ = smoke.backend(f"{provider}.muse-video-2", "video")
    s = smoke.settings
    if not smoke.dry_run and (s.modal_token_id is None or s.modal_token_secret is None):
        raise ConfigError("MODAL_TOKEN_ID and MODAL_TOKEN_SECRET are not set")
    if not smoke.dry_run and s.anthropic_api_key is None:
        raise ConfigError("ANTHROPIC_API_KEY is not set")
    embedder: ImageEmbedder = FingerprintEmbedder(model="dry-run")
    llm: LLMClient = FakeLLM()
    if not smoke.dry_run:
        from studio_core.providers.anthropic_llm import AnthropicLLM

        assert s.modal_token_id and s.modal_token_secret and s.anthropic_api_key
        embedder = ModalEmbedder(
            load_embedding_config(s.config_dir),
            token_id=s.modal_token_id.get_secret_value(),
            token_secret=s.modal_token_secret.get_secret_value(),
        )
        llm = AnthropicLLM.from_api_key(
            s.anthropic_api_key.get_secret_value(), load_llm_config(s.config_dir)
        )
    else:
        embedder.usd_per_image = float(load_embedding_config(s.config_dir).usd_per_image)
    return Kit(
        image_id=f"{provider}.muse-image-2",
        video_id=f"{provider}.muse-video-2",
        image=image,
        video=video,
        embedder=embedder,
        llm=llm,
        judge_model=s.agent_models.for_agent("qc_judge"),
        fake=False,
    )


def judge_everything_alike(call: LLMCall) -> dict[str, Any]:
    """The fake judge: every candidate (the images after the anchor) is the same character."""
    count = len(call.images) - 1
    return {
        "views": [
            {"index": i, "same_character": True, "score": 0.9, "note": "identical"}
            for i in range(1, count + 1)
        ]
    }


def fake_kit(smoke: Smoke) -> Kit:
    media = MediaTools(smoke.assets_config.media)
    return Kit(
        image_id="fake.image",
        video_id="fake.video",
        image=smoke.registry.build("fake.image"),
        video=smoke.registry.build("fake.video", media=media),
        embedder=FingerprintEmbedder(),
        llm=FakeLLM().on(purpose="smoke.judge", respond=judge_everything_alike),
        judge_model=smoke.settings.agent_models.for_agent("qc_judge"),
        fake=True,
    )


# ------------------------------------------------------------------ report records
@dataclass
class Cost:
    step: str
    backend: str
    estimate_usd: Decimal
    settled_usd: Decimal = Decimal(0)
    request_hash: str | None = None


@dataclass
class Picture:
    label: str
    asset: models.Asset
    thumb: bytes  # JPEG shown in the report
    identity: float | None = None
    verdict: ViewVerdict | None = None


@dataclass
class Report:
    started: datetime
    kit: Kit
    prompts: dict[str, str] = field(default_factory=dict)
    anchor_sha: str | None = None
    concepts: list[Picture] = field(default_factory=list)
    sheet: list[Picture] = field(default_factory=list)
    video: Picture | None = None
    video_facts: dict[str, Any] = field(default_factory=dict)
    costs: list[Cost] = field(default_factory=list)
    checks: Checks = field(default_factory=Checks)
    threshold: float = 0.0

    @property
    def settled_usd(self) -> Decimal:
        return sum((c.settled_usd for c in self.costs), Decimal(0))


# ------------------------------------------------------------------ plan
@dataclass
class Plan:
    concept: GenerationSpec
    sets: list[SheetSet]
    sheet_specs: list[tuple[SheetSet, SheetCell, GenerationSpec]]  # one image per cell
    video: GenerationSpec


def concept_prompt() -> str:
    return (
        f"Character concept of {NAME}, {DESCRIPTION}. Full body, standing, neutral pose, "
        "plain light grey background, soft studio light."
    )


def anchor_reference(asset_id: uuid.UUID, sha256: str) -> SpecReference:
    item = ReferenceItem(
        asset_id=asset_id,
        sha256=sha256,
        media="image",
        role=RefRole.IDENTITY,
        label=f"{NAME}, concept",
        reason="smoke: the chosen concept is the identity reference",
    )
    return SpecReference(item=item, source="pinned", scope="temporary")


def make_plan(smoke: Smoke, kit: Kit, anchor: SpecReference) -> Plan:
    presets = load_lab_presets(smoke.settings.config_dir)
    image_caps = smoke.registry.get(kit.image_id)
    video_caps = smoke.registry.get(kit.video_id)
    image_params = check_params(image_caps.params, {}, "generate").params
    concept = GenerationSpec(
        media="image",
        operator="generate",
        backend_id=kit.image_id,
        prompt=concept_prompt(),
        params=image_params,
        n_outputs=CONCEPTS,
    )
    sets = [expand_set(presets, "character", request) for request in SHEETS]
    sheet_specs = [
        (
            s,
            cell,
            GenerationSpec(
                media="image",
                operator="generate",
                backend_id=kit.image_id,
                prompt=cell_prompt(
                    DESCRIPTION,
                    NAME,
                    presets.sheets["character"][s.key].prompt,
                    cell,
                    presets.sheet_single_image,
                ),
                references=[anchor],
                params=image_params,
                n_outputs=1,
                dialect=f"sheet.{s.key}",
            ),
        )
        for s in sets
        for cell in s.cells
    ]
    video = GenerationSpec(
        media="video",
        operator="generate",
        backend_id=kit.video_id,
        prompt=VIDEO_PROMPT,
        references=[anchor],
        params=check_params(
            video_caps.params, {"duration": VIDEO_S, "ratio": VIDEO_RATIO}, "generate"
        ).params,
    )
    return Plan(concept=concept, sets=sets, sheet_specs=sheet_specs, video=video)


def judge_call(
    prompts: PromptLibrary, kit: Kit, anchor: bytes, views: Sequence[tuple[str, bytes]]
) -> LLMCall:
    images = [LLMImage(media_type="image/jpeg", data=anchor, label="anchor")]
    images += [LLMImage(media_type="image/jpeg", data=data, label=label) for label, data in views]
    return LLMCall(
        purpose="smoke.judge",
        model=kit.judge_model,
        system=prompts.render("smoke/judge_system.md"),
        prompt=prompts.render(
            "smoke/identity_judge.md",
            name=NAME,
            description=DESCRIPTION,
            count=len(views),
            labels=[label for label, _ in views],
        ),
        max_tokens=2000,
        effort="low",
        images=tuple(images),
        metadata={"trace_id": str(uuid.uuid4()), "trace_name": "smoke.judge"},
    )


async def price(
    smoke: Smoke, kit: Kit, llm_config: LLMConfig, prompts: PromptLibrary
) -> list[Cost]:
    """Every paid call of the run, priced before anything is sent (the placeholder reference
    stands for the concept: the price does not depend on the picture)."""
    placeholder = anchor_reference(uuid.uuid4(), hashlib.sha256(PLACEHOLDER_PNG).hexdigest())
    resolved = ResolvedReference(
        item=placeholder.item,
        url=f"data:image/png;base64,{base64.b64encode(PLACEHOLDER_PNG).decode()}",
    )
    plan = make_plan(smoke, kit, placeholder)
    costs: list[Cost] = []

    async def priced(step: str, backend: Any, *requests: ProviderRequest) -> None:
        usd = Decimal(0)
        for request in requests:
            found = await smoke.guard.estimate(
                request, scope="system", confirm_above_usd=Decimal(0)
            )
            usd += found.usd
        costs.append(Cost(step, backend.backend_id, usd))

    await priced("concepts", kit.image, kit.image.build(plan.concept, ResolvedReferences()))
    refs = ResolvedReferences(items=[resolved])
    for sheet_set in plan.sets:  # one line per set, the sum of its cells
        cells = [kit.image.build(sp, refs) for st, _, sp in plan.sheet_specs if st is sheet_set]
        await priced(f"sheet {sheet_set.key}", kit.image, *cells)
    views = len(plan.sets[0].cells)
    embed_usd = Decimal(str(kit.embedder.usd_per_image)) * (views + 1)
    costs.append(Cost("identity", kit.embedder.model, embed_usd))
    tiny = [(c.label, PLACEHOLDER_PNG) for c in plan.sets[0].cells]
    call = judge_call(prompts, kit, PLACEHOLDER_PNG, tiny)
    costs.append(Cost("judge", kit.judge_model, estimate_call(call, llm_config, JudgeAnswer)))
    video_refs = ResolvedReferences(items=[resolved])
    await priced("video", kit.video, kit.video.build(plan.video, video_refs))
    return costs


# ------------------------------------------------------------------ run
def write_request(folder: Path, step: str, request: ProviderRequest) -> None:
    """Hard rule 7: the exact request and its sha256 on disk before it is sent."""
    safe = step.replace(" ", "-")
    body = json.dumps(_redacted(request.body), indent=2, ensure_ascii=False)
    (folder / f"{safe}.request.json").write_text(
        json.dumps(
            {"backend_id": request.backend_id, "request_hash": request.request_hash},
            ensure_ascii=False,
        )
        + "\n"
        + body,
        encoding="utf-8",
    )


def _redacted(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _redacted(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_redacted(v) for v in value]
    if isinstance(value, str) and value.startswith("data:") and len(value) > 80:
        return f"{value[:40]}…({len(value)} chars)"
    return value


async def thumb_of(smoke: Smoke, asset: models.Asset) -> bytes:
    async with smoke.assets() as assets:
        thumb_id = (asset.meta or {}).get("thumbnail_asset_id")
        source = await assets.get(uuid.UUID(thumb_id)) if thumb_id else asset
    return await smoke.store.get_bytes(source.storage_key)


async def images(
    smoke: Smoke, kit: Kit, report: Report, step: str, spec: GenerationSpec, refs: Any
) -> list[tuple[models.Asset, Path]]:
    request = kit.image.build(spec, refs)
    write_request(smoke.folder, step, request)
    folder = smoke.folder / step.replace(" ", "-")
    async with smoke.guard.spend(
        provider=kit.image_id,
        usd=request.estimated_cost_usd,
        units=spec.n_outputs,
        unit="images",
        scope="system",
    ):
        paths = await kit.image.run(request, folder)  # settled on exit
    report.costs.append(
        Cost(
            step,
            kit.image_id,
            Decimal(str(request.estimated_cost_usd)),
            Decimal(str(request.estimated_cost_usd)),
            request.request_hash,
        )
    )
    stored = await smoke.store_outputs(request, paths)
    width, height = (int(x) for x in str(spec.params.get("size", "0x0")).split("x"))
    report.checks.check(len(stored) == spec.n_outputs, f"{step}: {len(stored)}/{spec.n_outputs}")
    for s in stored:
        a = s.asset
        if width and height:
            report.checks.check(
                (a.width, a.height) == (width, height), f"{step}: {a.width}x{a.height}"
            )
    return [(s.asset, p) for s, p in zip(stored, paths, strict=True)]


async def run(smoke: Smoke, kit: Kit, *, max_usd: float, yes: bool) -> Report | None:
    """The slice; None after a dry run (nothing sent)."""
    s = smoke.settings
    llm_config = load_llm_config(s.config_dir)
    prompts = PromptLibrary(s.prompts_dir)
    report = Report(started=datetime.now(UTC), kit=kit)
    report.threshold = load_capsules_config(s.config_dir).identity_threshold

    planned = await price(smoke, kit, llm_config, prompts)
    total = sum((c.estimate_usd for c in planned), Decimal(0))
    for c in planned:
        print(f"  {c.step:<20} {c.backend:<24} {c.estimate_usd:>8.4f} $")
    print(f"  {'total':<20} {'':<24} {total:>8.4f} $ (limit {max_usd} $)")
    (smoke.folder / "plan.json").write_text(
        json.dumps(
            [{"step": c.step, "backend": c.backend, "usd": str(c.estimate_usd)} for c in planned],
            indent=2,
        ),
        encoding="utf-8",
    )
    if smoke.dry_run:
        print(f"dry run: {smoke.folder / 'plan.json'} written, nothing sent")
        return None
    if total > Decimal(str(max_usd)):
        raise SystemExit(f"estimate {total} $ is above --max-usd {max_usd} $")
    answer = "y" if yes else await asyncio.to_thread(input, f"Spend about {total} $? [y/N] ")
    if answer.strip().lower() not in ("y", "yes"):
        raise SystemExit("cancelled, nothing spent")

    # 1. Four concepts; the first one becomes the anchor (@Image1 of everything after).
    concept_spec = make_plan(smoke, kit, anchor_reference(uuid.uuid4(), "0" * 64)).concept
    report.prompts["concepts"] = concept_spec.prompt or ""
    concepts = await images(smoke, kit, report, "concepts", concept_spec, ResolvedReferences())
    for i, (asset, _) in enumerate(concepts, start=1):
        report.concepts.append(Picture(f"Concept {i}", asset, await thumb_of(smoke, asset)))
    anchor_path = concepts[0][1]
    anchor, resolved = await smoke.reference(anchor_path, f"{NAME}, concept")
    report.anchor_sha = anchor.item.sha256
    plan = make_plan(smoke, kit, anchor)

    # 2. The sheet: one image per cell, the anchor as its only reference (ADR 0008).
    views: list[tuple[Picture, Path]] = []
    for sheet_set, cell, spec in plan.sheet_specs:
        step = f"sheet {sheet_set.key} {cell.key}"
        report.prompts[step] = spec.prompt or ""
        refs = ResolvedReferences(items=[resolved])
        [(asset, path)] = await images(smoke, kit, report, step, spec, refs)
        picture = Picture(f"{sheet_set.label} · {cell.label}", asset, await thumb_of(smoke, asset))
        report.sheet.append(picture)
        if sheet_set.key == "views":
            views.append((picture, path))

    # 3. Identity of every view against the anchor (DINOv2), reserved like any paid call.
    pictures = [anchor_path.read_bytes(), *(p.read_bytes() for _, p in views)]
    embed_usd = Decimal(str(kit.embedder.usd_per_image)) * len(pictures)
    async with smoke.guard.spend(
        provider=kit.embedder.model,
        usd=embed_usd,
        units=len(pictures),
        unit="images",
        scope="system",
    ):
        vectors = await kit.embedder.embed(pictures)
    report.costs.append(Cost("identity", kit.embedder.model, embed_usd, embed_usd))
    for (picture, _), vector in zip(views, vectors[1:], strict=True):
        picture.identity = cosine(vectors[0], vector)
        report.checks.check(
            picture.identity >= report.threshold,
            f"identity {picture.label}: {picture.identity:.3f} ≥ {report.threshold}",
        )

    # 4. A Claude judge on the same pictures (thumbnails), strict JSON.
    anchor_thumb = report.concepts[0].thumb
    call = judge_call(prompts, kit, anchor_thumb, [(p.label, p.thumb) for p, _ in views])

    def complete(answer: JudgeAnswer) -> JudgeAnswer:
        indexes = sorted(v.index for v in answer.views)
        if indexes != list(range(1, len(views) + 1)):
            raise ValueError(f"expected one verdict per candidate (1..{len(views)})")
        return answer

    judged = await run_structured(
        kit.llm,
        smoke.guard,
        llm_config,
        call,
        JudgeAnswer,
        check=complete,
        what="an identity verdict",
        max_attempts=llm_config.assist.max_attempts,
        scope="system",
    )
    estimate = estimate_call(call, llm_config, JudgeAnswer)
    report.costs.append(Cost("judge", judged.model, estimate, judged.cost_usd))
    for verdict in judged.output.views:
        picture = views[verdict.index - 1][0]
        picture.verdict = verdict
        report.checks.check(
            verdict.same_character, f"judge {picture.label}: {verdict.score:.2f} {verdict.note}"
        )

    # 5. A 6 s clip of the anchor.
    report.prompts["video"] = plan.video.prompt or ""
    request = kit.video.build(plan.video, ResolvedReferences(items=[resolved]))
    write_request(smoke.folder, "video", request)
    caps = smoke.registry.get(kit.video_id)
    started = time.monotonic()
    submitted = await smoke.guard.submit(
        kit.video, request, units=VIDEO_S, unit="seconds", scope="system"
    )
    status = await kit.video.poll(submitted.handle)
    while not status.done:
        if time.monotonic() - started > caps.timeout_s:
            report.checks.check(False, f"video timed out after {caps.timeout_s:.0f} s")
            return report
        await asyncio.sleep(0 if kit.fake else caps.poll_interval_s)
        status = await kit.video.poll(submitted.handle)
        print(f"  video {status.state} after {time.monotonic() - started:.0f} s")
    if status.state is JobState.FAILED:
        await smoke.guard.settle(submitted.reservation.id, 0)  # a failed render is not billed
        report.checks.check(False, f"video failed: {status.error_code} {status.error_message}")
        return report
    path = await kit.video.download(submitted.handle, smoke.folder / "clip.mp4")
    (stored,) = await smoke.store_outputs(request, [path])
    usd = Decimal(str(request.estimated_cost_usd))
    await smoke.guard.settle(submitted.reservation.id, usd)
    report.costs.append(Cost("video", kit.video_id, usd, usd, request.request_hash))
    asset = stored.asset
    report.video = Picture(f"Vidéo {VIDEO_S} s", asset, await thumb_of(smoke, asset))
    width, height = OUTPUT_SIZES[caps.resolution or "720p"][VIDEO_RATIO]
    duration = (asset.duration_ms or 0) / 1000
    report.video_facts = {
        "frame": f"{asset.width}x{asset.height}",
        "duration_s": duration,
        "fps": str(asset.fps),
        "render_s": round(time.monotonic() - started),
        "references": [r.get("sha256") for r in request.body.get("references", [])]
        if isinstance(request.body.get("references"), list)
        else [],
    }
    report.checks.check((asset.width, asset.height) == (width, height), f"frame {width}x{height}")
    report.checks.check(abs(duration - VIDEO_S) <= 0.5, f"duration {duration:.2f} s")
    return report


# ------------------------------------------------------------------ HTML report
def _img(data: bytes, alt: str) -> str:
    encoded = base64.b64encode(data).decode()
    return f'<img src="data:image/jpeg;base64,{encoded}" alt="{html.escape(alt)}">'


def _card(p: Picture) -> str:
    lines = [f"<b>{html.escape(p.label)}</b>", f"<code>{p.asset.sha256[:12]}</code>"]
    if p.identity is not None:
        lines.append(f"identité {p.identity:.3f}")
    if p.verdict is not None:
        mark = "même personnage" if p.verdict.same_character else "autre personnage"
        lines.append(f"juge {p.verdict.score:.2f} · {mark}<br><i>{html.escape(p.verdict.note)}</i>")
    return f"<figure>{_img(p.thumb, p.label)}<figcaption>{'<br>'.join(lines)}</figcaption></figure>"


def render_report(report: Report) -> str:
    kit = report.kit
    rows = "".join(
        f"<tr><td>{html.escape(c.step)}</td><td>{html.escape(c.backend)}</td>"
        f"<td>{c.estimate_usd:.4f} $</td><td>{c.settled_usd:.4f} $</td>"
        f"<td><code>{(c.request_hash or '')[:16]}</code></td></tr>"
        for c in report.costs
    )
    checks = "".join(
        f"<li class={'fail' if line in report.checks.failed else 'pass'}>{html.escape(line)}</li>"
        for line in report.checks.lines
    )
    prompts = "".join(
        f"<dt>{html.escape(k)}</dt><dd>{html.escape(v)}</dd>" for k, v in report.prompts.items()
    )
    video = ""
    if report.video is not None:
        facts = ", ".join(f"{k}: {html.escape(str(v))}" for k, v in report.video_facts.items())
        video = f"<h2>Vidéo</h2><div class=grid>{_card(report.video)}</div><p>{facts}</p>"
    verdict = "PASS" if not report.checks.failed else f"FAIL ({len(report.checks.failed)})"
    return f"""<!DOCTYPE html>
<html lang="fr"><head><meta charset="utf-8">
<title>Smoke vertical slice {report.started:%Y-%m-%d}</title>
<style>
body{{font:14px/1.45 system-ui,sans-serif;background:#111;color:#eee;margin:24px}}
h1,h2{{font-weight:600}} code{{color:#9cf}} table{{border-collapse:collapse}}
td,th{{border-bottom:1px solid #333;padding:4px 10px;text-align:left}}
.grid{{display:flex;flex-wrap:wrap;gap:12px}} figure{{margin:0;width:180px}}
figure img{{width:180px;border-radius:4px;background:#222}} figcaption{{font-size:12px}}
.pass{{color:#8d8}} .fail{{color:#f77}} dd{{margin:0 0 10px 0;color:#ccc}}
</style></head><body>
<h1>Vertical slice · {verdict}</h1>
<p>{report.started:%Y-%m-%d %H:%M} UTC · {"fakes" if kit.fake else "modèles réels"} ·
images {html.escape(kit.image_id)} · vidéo {html.escape(kit.video_id)} ·
identité {html.escape(kit.embedder.model)} (seuil {report.threshold}) ·
juge {html.escape(kit.judge_model)} · réglé {report.settled_usd:.4f} $</p>
<p>Ancre (@Image1 de la planche et de la vidéo) : <code>{report.anchor_sha or "—"}</code></p>
<h2>Concepts</h2><div class=grid>{"".join(_card(p) for p in report.concepts)}</div>
<h2>Planche</h2><div class=grid>{"".join(_card(p) for p in report.sheet)}</div>
{video}
<h2>Prompts envoyés</h2><dl>{prompts}</dl>
<h2>Coûts</h2><table><tr><th>étape</th><th>modèle</th><th>estimé</th><th>réglé</th>
<th>sha256 de la requête</th></tr>{rows}</table>
<h2>Vérifications</h2><ul>{checks}</ul>
</body></html>
"""


def report_path(report: Report, smoke: Smoke, given: Path | None) -> Path:
    if given is not None:
        return given
    if report.kit.fake:
        return smoke.folder / "report.html"
    return ROOT / "docs" / "smoke" / f"{report.started:%Y-%m-%d}-vertical-slice.html"


async def main() -> int:
    parser = arguments(__doc__.splitlines()[0], "meta", max_usd=3.0)
    parser.add_argument("--provider", choices=["meta", "fal"], default="meta")
    parser.add_argument("--fake", action="store_true", help="fake back ends, nothing paid")
    parser.add_argument("--report", type=Path, help="HTML report path")
    args = parser.parse_args()
    async with Smoke.open("vertical-slice", args.out, dry_run=args.dry_run) as smoke:
        kit = fake_kit(smoke) if args.fake else real_kit(smoke, args.provider)
        report = await run(smoke, kit, max_usd=args.max_usd, yes=args.yes)
        if report is None:
            return 0
        path = report_path(report, smoke, args.report)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(render_report(report), encoding="utf-8")
        print(f"report {path}; files in {smoke.folder}; settled {report.settled_usd} $")
        return report.checks.exit_code


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
