"""The quality control of a clip (docs/plan.md 15; tickets M6-01 to M6-05, ADR 0016).

    its length, its changes of image      FFmpeg, on this machine
    who is who, moment after moment       a tracker on a GPU, when there is one
    the lines, and with which voice       the words written down (`perceive.py`)
    everything else a person would see    Claude, on two images a second next to the references,
                                          the continuity sheet and the neighbouring shots

Each part does what it can: a service that is not configured, or that fails, is said in the
report and leaves its questions to the next one. Nothing here holds a session while a service
works, and nothing is judged twice: an answer is kept under what was asked.
"""

from __future__ import annotations

import asyncio
import json
import tempfile
from collections.abc import Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field, replace
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import UUID

from sqlalchemy import select

from studio_core.agents.production import ClipBrief
from studio_core.assets.embeddings import ImageEmbedder, cosine
from studio_core.assets.vectors import AssetVectors
from studio_core.buildgraph import BuildGraph, Graph, Node
from studio_core.compiler.companions import Beside
from studio_core.config import QcConfig
from studio_core.db import models
from studio_core.errors import StorageError, StudioError
from studio_core.ir.generation import GenerationUnitIR
from studio_core.ir.qc import DefectCode
from studio_core.ir.shot import Severity
from studio_core.lab.references import PERSON_KINDS
from studio_core.learning.heads import Heads
from studio_core.logging import get_logger
from studio_core.perception.cuts import Alignment, ShotWindow, align, find_cuts, sample_times
from studio_core.perception.dialogue import Line, compare, wrong_voices
from studio_core.perception.identity import (
    Finding,
    IdentityReading,
    Person,
    Track,
    as_it_is,
    centroid,
    read_identity,
)
from studio_core.perception.judge import (
    Answer,
    Judgement,
    Known,
    Neighbour,
    Question,
    ends_of_action,
    questions,
)
from studio_core.perception.places import Seat, at_fault, read_places, said_by, side_of
from studio_core.perception.speech import Word
from studio_core.perception.verdict import Check, Fault, Report, Seen, confidence_of
from studio_core.production.compile import Member, Surroundings
from studio_core.production.looking import pictures
from studio_core.providers.budget import Spend
from studio_core.providers.llm import LLMImage
from studio_core.stages.model import Placed

if TYPE_CHECKING:
    from studio_core.deps import StudioDeps
    from studio_core.production.takes import ToPerceive

log = get_logger("production.quality")

NO_CLAUDE = "Claude n’a pas pu regarder ce clip"
NO_WORDS = "les répliques n’ont pas pu être écoutées"
NEIGHBOURS = 2  # the shot before and the shot after


@dataclass(frozen=True)
class _Clip:
    """A clip on disk, and what the canon says of it."""

    take: ToPerceive
    path: Path
    seconds: float
    members: Sequence[Member]
    style: str
    style_image: UUID | None
    alignment: Alignment
    seen: Mapping[str, Sequence[Placed]]  # what the stage shows of each shot, when it was used
    around: Surroundings  # what it must follow

    @property
    def unit(self) -> GenerationUnitIR:
        return self.take.unit

    @property
    def windows(self) -> list[ShotWindow]:
        return self.alignment.windows

    def window(self, shot_id: str | None) -> tuple[float, float]:
        found = next((w for w in self.windows if w.shot_id == shot_id), None)
        return (found.start_s, found.end_s) if found else (0.0, self.seconds)


@dataclass(frozen=True)
class _Frame:
    shot_id: str
    at_s: float
    image: LLMImage


@dataclass(frozen=True)
class _Part:
    """What a service read: its checks, what is wrong, and the defects it answers for."""

    checks: list[Check]
    faults: list[Fault]
    answers: frozenset[DefectCode] = frozenset()
    figures: list[Seen] = field(default_factory=list)


IDENTITY = frozenset(
    {
        DefectCode.ID_DRIFT,
        DefectCode.ID_SWAP,
        DefectCode.MISSING_ENTITY,
        DefectCode.EXTRA_ENTITY,
    }
)


class QualityControl:
    def __init__(self, deps: StudioDeps) -> None:
        if deps.qc is None:
            raise ValueError("config/qc.yaml was not given to this process")
        self.deps = deps
        self.config: QcConfig = deps.qc

    # ------------------------------------------------------------------ the price
    def price(self, seconds: float) -> Decimal:
        """What checking a clip costs at most, beyond hearing it: a part of its price."""
        usd = Decimal(0)
        if self.deps.tracker is not None and self.deps.embedder is not None:
            usd += Decimal(str(self.deps.tracker.price(seconds)))
        if self.deps.llm is not None and self.deps.llm_config is not None:
            samples = self.config.samples
            looked = min(samples.judge_images, round(seconds * samples.judge_per_s) + 1)
            images = looked + samples.references + NEIGHBOURS
            usd += self.deps.scripts().agents().price_of_judging(images)
        return usd

    # ------------------------------------------------------------------ a clip
    async def check(self, found: ToPerceive, words: Sequence[Word] | None) -> Report:
        with tempfile.TemporaryDirectory(prefix="check-") as tmp:
            clip = await self._read(found, Path(tmp))
            checks, faults = self._length(clip)
            missing: list[str] = []
            measured: set[DefectCode] = set()
            said = self._dialogue(clip, words, missing)
            frames = await self._frames(clip, Path(tmp))
            figures: list[Seen] = []
            for part in [_Part(*said), *await self._measured(clip, frames)]:
                checks += part.checks
                faults += part.faults
                measured |= part.answers
                figures += part.figures
            judged = await self._judge(clip, frames, measured)
            if judged is None:
                missing.append(NO_CLAUDE)
                return Report(checks, faults, clip.windows, None, missing, figures)
            asked, judgement = judged
            answers = judgement.answers
            seen, wrong = self._answers(clip, frames, asked, answers)
            checks += [*seen, *_actions(clip, frames, judgement)]
            faults += wrong
            unsure = sum(a.verdict == "cannot_tell" for a in answers)
            sure = confidence_of(
                faults,
                unsure,
                self.config.verdict,
                unanswered_costs=self.config.judge.cannot_tell_costs,
            )
            return Report(checks, faults, clip.windows, sure, missing, figures)

    async def _read(self, found: ToPerceive, tmp: Path) -> _Clip:
        media = self.deps.media
        assert media is not None
        path = tmp / "clip.mp4"
        await self.deps.store.download(found.clip.storage_key, path)
        info = await media.probe(path)
        seconds = (info.duration_ms or 0) / 1000
        async with self.deps.db.session() as s:
            compiler = self.deps.compiler(s)
            members = await compiler.members(found.episode_id, found.unit)
            style, image = await compiler.style_of(found.episode_id)
            seen = await compiler.seen(found.episode_id, found.unit)
            around = await compiler.surroundings(found.episode_id, found.unit)
        shots = [(shot.shot_id, shot.duration_s) for shot in found.unit.shots]
        cuts = await find_cuts(media, path, self.config.cuts) if len(shots) > 1 else []
        return _Clip(
            take=found,
            path=path,
            seconds=seconds,
            members=members,
            style=style,
            style_image=image,
            alignment=align(shots, cuts, seconds, self.config.cuts),
            seen=seen,
            around=around,
        )

    # ------------------------------------------------------------------ length and cuts
    def _length(self, clip: _Clip) -> tuple[list[Check], list[Fault]]:
        asked = clip.unit.duration_s
        gap = clip.seconds - asked
        right = abs(gap) <= self.config.samples.max_duration_gap_s
        checks = [
            Check("duration", right, round(clip.seconds, 2), details={"asked_s": asked}),
        ]
        faults = []
        if not right:
            faults.append(
                Fault(
                    DefectCode.DURATION_MISMATCH,
                    "medium",
                    1.0,
                    0.0,
                    clip.seconds,
                    f"Le clip dure {_seconds(clip.seconds)} au lieu de {_seconds(asked)}.",
                )
            )
        for cut in clip.alignment.unexpected:
            checks.append(Check("extra_cut", False, cut.score, start_s=cut.at_s, end_s=cut.at_s))
        return checks, faults

    # ------------------------------------------------------------------ the lines
    def _dialogue(
        self, clip: _Clip, words: Sequence[Word] | None, missing: list[str]
    ) -> tuple[list[Check], list[Fault]]:
        names = {m.entity_id: m.name for m in clip.members}
        lines = [
            Line(line.line_id, shot.shot_id, str(line.speaker.entity_id), line.text)
            for shot in clip.unit.shots
            for line in shot.dialogue
        ]
        if not lines:
            return [], []
        if words is None:
            missing.append(NO_WORDS)
            return [], []
        config = self.config.dialogue
        said = compare(lines, words)
        checks, faults = [], []

        def when(line: Line, start: float | None, end: float | None) -> tuple[float, float]:
            window = clip.window(line.shot_id)
            return (
                start if start is not None else window[0],
                end if end is not None else window[1],
            )

        for s in said:
            start, end = when(s.line, s.start_s, s.end_s)
            right = s.distance <= config.max_distance
            who = UUID(s.line.speaker)
            details = {"line_id": s.line.line_id, "heard": s.heard, "voice": s.voice}
            checks.append(
                Check(
                    "dialogue",
                    right,
                    round(1 - s.distance, 3),
                    s.line.shot_id,
                    who,
                    s.line.line_id,
                    start,
                    end,
                    details,
                )
            )
            if right:
                continue
            heard = f"on entend « {s.heard} »" if s.heard else "on ne l’entend pas"
            faults.append(
                Fault(
                    DefectCode.DIALOGUE_MISMATCH,
                    "high",
                    round(min(1.0, 0.5 + s.distance), 3),
                    start,
                    end,
                    f"La réplique « {s.line.text} » n’est pas dite comme écrite : {heard}.",
                    shot_id=s.line.shot_id,
                    entity_id=who,
                    evidence=details | {"distance": round(s.distance, 3), "text": s.line.text},
                )
            )
        by_line = {s.line.line_id: s for s in said}
        for w in wrong_voices(said, readable=config.readable):
            s = by_line[w.line.line_id]
            start, end = when(w.line, s.start_s, s.end_s)
            who, other = UUID(w.line.speaker), names.get(UUID(w.other), "quelqu’un d’autre")
            details = {"line_id": w.line.line_id, "voice": s.voice, "reason": w.reason}
            checks.append(
                Check("voice", False, None, w.line.shot_id, who, None, start, end, details)
            )
            faults.append(
                Fault(
                    DefectCode.WRONG_SPEAKER,
                    "high",
                    0.75 if w.reason == "changed" else 0.65,
                    start,
                    end,
                    f"« {w.line.text} » est dit avec la voix de {other}.",
                    shot_id=w.line.shot_id,
                    entity_id=who,
                    evidence=details | {"text": w.line.text},
                )
            )
        return checks, faults

    # ------------------------------------------------------------------ what is measured
    async def _measured(self, clip: _Clip, frames: Sequence[_Frame]) -> list[_Part]:
        """What a service measures better than a judge says. One that fails leaves its
        questions to the judge."""
        found: list[_Part] = []
        for part in (self._identity(clip), self._style(clip, frames)):
            try:
                if (one := await part) is not None:
                    found.append(one)
            except StudioError as exc:
                log.warning("take.not_measured", take_id=str(clip.take.take_id), why=exc.detail)
        return found

    async def _identity(self, clip: _Clip) -> _Part | None:
        """Figures followed on a GPU, and named by their likeness to their references."""
        tracker, embedder = self.deps.tracker, self.deps.embedder
        living = [m for m in clip.members if m.kind in PERSON_KINDS]
        if tracker is None or embedder is None or not living:
            return None
        if any(not m.anchors for m in living):
            return None
        config = self.config.identity
        vectors = await self._vectors(clip, embedder, [i for m in living for i in m.anchors])
        async with self.deps.db.session() as s:
            head = await Heads(s).in_force(clip.take.episode_id, embedder.model)

        def seen_by(raw: Sequence[Sequence[float]]) -> Sequence[Sequence[float]]:
            """What the head keeps of these vectors, when the studio has learned one (M9-04)."""
            return raw if head is None or not raw else head.project(raw).tolist()

        people = {
            m.entity_id: Person(
                m.entity_id,
                m.slug,
                m.look or m.name,
                centroid(seen_by([vectors[i] for i in m.anchors])),
            )
            for m in living
        }
        usd = Decimal(str(tracker.price(clip.seconds)))
        async with self._paid(clip, tracker.model, usd, round(clip.seconds, 2), "seconds"):
            tracks = await tracker.tracks(clip.path, list(people.values()))
        expected = {
            shot.shot_id: [
                people[p.entity.entity_id] for p in shot.placements if p.entity.entity_id in people
            ]
            for shot in clip.unit.shots
        }
        places = self.config.places
        reading = read_identity(
            [
                replace(
                    t,
                    looks=[
                        replace(look, vector=v)
                        for look, v in zip(
                            t.looks, seen_by([k.vector for k in t.looks]), strict=True
                        )
                    ],
                )
                for t in tracks
            ],
            clip.windows,
            expected,
            config,
            opening_s=places.opening_s,
            tell=head.tell if head else as_it_is,
        )
        seats = read_places(clip.unit.shots, clip.seen, reading.opening, places)
        names = {m.entity_id: m.name for m in clip.members}
        checks = [
            Check(
                "identity",
                likeness.mean >= config.drift_below,
                round(likeness.mean, 3),
                entity_id=likeness.entity_id,
                details={"curve": [[round(t, 2), round(v, 3)] for t, v in likeness.curve]},
            )
            for likeness in reading.likeness
        ]
        placed = [
            Check(
                "place",
                None,
                round(x, 3),
                shot_id=shot_id,
                entity_id=entity_id,
            )
            for (shot_id, entity_id), x in reading.placed.items()
        ]
        marks = [
            Check(
                "mark",
                seat.right,
                round(seat.x, 3),
                shot_id=seat.shot_id,
                entity_id=seat.predicate.subject.entity_id,
                predicate_id=seat.predicate.predicate_id,
                details={"against": round(seat.against, 3)},
            )
            for seat in seats
        ]
        faults = [_identity_fault(f, names) for f in reading.findings]
        slugs = {m.slug: m.name for m in clip.members}
        for seat in at_fault(seats):
            start, _ = clip.window(seat.shot_id)
            faults.append(_place_fault(seat, slugs, start, start + places.opening_s))
        return _Part(
            [*checks, *placed, *marks],
            faults,
            IDENTITY | {DefectCode.SPATIAL_MISMATCH},
            self._figures(clip, tracks, reading, embedder.model),
        )

    def _figures(
        self, clip: _Clip, tracks: Sequence[Track], reading: IdentityReading, model: str
    ) -> list[Seen]:
        """A few moments of each person in each shot, as the embedder saw them: what the studio
        learns their face from (M9-04)."""
        if self.deps.learning is None:
            return []
        most = self.deps.learning.identity_head.figures_per_shot
        of = {t.track_id: t.looks for t in tracks}
        out = []
        for (shot_id, entity_id), track_id in reading.tracks.items():
            start, end = clip.window(shot_id)
            looks = [k for k in of[track_id] if start <= k.at_s < end]
            step = max(1.0, len(looks) / most)
            chosen = [looks[int(n * step)] for n in range(min(most, len(looks)))]
            out += [Seen(entity_id, k.at_s, k.vector, model) for k in chosen]
        return out

    async def _vectors(
        self, clip: _Clip, embedder: ImageEmbedder, ids: Sequence[UUID]
    ) -> dict[UUID, list[float]]:
        """The vectors of these references, embedded once and kept (ADR 0009)."""
        a = models.Asset
        async with self.deps.db.session() as s:
            vectors = AssetVectors(s, embedder.model)
            todo = await vectors.missing(ids)
            if todo:
                rows = list(await s.scalars(select(a).where(a.id.in_(todo))))
                usd = Decimal(str(embedder.usd_per_image)) * len(rows)
                async with self._paid(clip, embedder.model, usd, len(rows), "images"):
                    await vectors.embed(embedder, self.deps.store, rows)
            return await vectors.known(ids)

    def _paid(
        self, clip: _Clip, provider: str, usd: Decimal, units: float, unit: str
    ) -> AbstractAsyncContextManager[Spend]:
        return self.deps.guard.spend(
            provider=provider,
            usd=usd,
            units=units,
            unit=unit,
            episode_id=clip.take.episode_id,
            take_id=clip.take.take_id,
        )

    async def _style(self, clip: _Clip, frames: Sequence[_Frame]) -> _Part | None:
        """How much the clip looks like the official image of the style."""
        embedder = self.deps.embedder
        if embedder is None or clip.style_image is None or not frames:
            return None
        anchor = (await self._vectors(clip, embedder, [clip.style_image]))[clip.style_image]
        usd = Decimal(str(embedder.usd_per_image)) * len(frames)
        async with self._paid(clip, embedder.model, usd, len(frames), "images"):
            vectors = await embedder.embed([f.image.data for f in frames])
        near = [cosine(anchor, v) for v in vectors]
        mean, limit = sum(near) / len(near), self.config.identity.style_below
        right = mean >= limit
        faults = []
        if not right:
            faults.append(
                Fault(
                    DefectCode.STYLE_DRIFT,
                    "medium",
                    round(min(1.0, 0.6 + (limit - mean) / limit), 3),
                    0.0,
                    clip.seconds,
                    "Le dessin s’éloigne du style officiel de l’univers.",
                    evidence={"likeness": round(mean, 3), "threshold": limit, "whole": True},
                )
            )
        return _Part(
            [Check("style", right, round(mean, 3))], faults, frozenset({DefectCode.STYLE_DRIFT})
        )

    # ------------------------------------------------------------------ the judge
    async def _frames(self, clip: _Clip, tmp: Path) -> list[_Frame]:
        """The images of the clip somebody looks at."""
        samples, media = self.config.samples, self.deps.media
        if media is None or (self.deps.llm is None and self.deps.embedder is None):
            return []
        frames = []
        times = sample_times(clip.windows, samples.judge_per_s, samples.judge_images)
        for n, (shot, at) in enumerate(times):
            image = await media.still(
                clip.path, tmp / f"frame-{n:02d}.jpg", at_s=at, side_px=samples.judge_side_px
            )
            data = await asyncio.to_thread(image.read_bytes)
            frames.append(_Frame(shot, at, LLMImage(media_type="image/jpeg", data=data)))
        return frames

    async def _judge(
        self, clip: _Clip, frames: Sequence[_Frame], measured: set[DefectCode]
    ) -> tuple[list[Question], Judgement] | None:
        if self.deps.llm is None or not frames:
            return None
        samples = self.config.samples
        images = await self._images([m.reference for m in clip.members if m.reference])
        shown = [m for m in clip.members if m.reference in images][: samples.references]
        # The neighbours as large as the clip: a shoe is small.
        near = await pictures(
            self.deps, [i for _, i, _ in clip.around.beside], side_px=samples.judge_side_px
        )
        beside = [(b, i, ends) for b, i, ends in clip.around.beside if i in near]
        known = {m.slug: Known(m.entity_id, m.slug, m.name, m.kind, m.look) for m in clip.members}
        asked = questions(
            clip.unit.shots,
            known,
            compared={m.entity_id for m in shown},
            style=clip.style,
            measured=measured,
            seen=clip.seen,
            sheet=clip.around.sheet,
            neighbours=[
                Neighbour(b, len(shown) + n, ends) for n, (b, _, ends) in enumerate(beside, start=1)
            ],
            at_most=self.config.judge.max_questions,
        )
        agents = self.deps.scripts().agents()
        node = Node(
            "judgement",
            {
                "video": clip.take.clip.sha256,
                "questions": [q.text for q in asked],
                "references": [str(m.reference) for m in shown] + [str(i) for _, i, _ in beside],
                "times": [[f.shot_id, f.at_s] for f in frames],
                "model": agents.models.for_agent(
                    agents.config.production.actions["judge_clip"].agent
                ),
            },
        )
        if (known_answer := await self._judged(node)) is not None:
            return asked, known_answer
        references = [
            images[m.reference].model_copy(update={"label": _reference_label(m)})
            for m in shown
            if m.reference
        ]
        references += [
            near[i].model_copy(update={"label": _neighbour_label(b, ends)}) for b, i, ends in beside
        ]
        brief = ClipBrief(
            shots=clip.unit.shots,
            names={m.entity_id: m.name for m in clip.members},
            questions=asked,
            references=references,
            frames=[(f.shot_id, f.at_s, f.image) for f in frames],
        )
        prepared = agents.judge(
            brief,
            about={
                "take_id": str(clip.take.take_id),
                "unit": clip.unit.unit_id,
                "depth": clip.take.depth,
            },
        )
        try:
            answer = await agents.run(prepared, episode_id=clip.take.episode_id)
        except StudioError as exc:
            log.warning("take.not_judged", take_id=str(clip.take.take_id), why=exc.detail)
            return None
        async with self.deps.db.session() as s:
            graph = BuildGraph(s)
            await graph.record(Graph.of([node]))
            stored = await self.deps.assets(s).put(
                _dumped(answer.output),
                mime="application/json",
                meta={"judgement_of": str(clip.take.clip.id)},
            )
            await graph.made(node, stored.asset.id)
        return asked, answer.output

    async def _judged(self, node: Node) -> Judgement | None:
        """The same questions on the same clip, already answered."""
        async with self.deps.db.session() as s:
            known = (await BuildGraph(s).lookup([node.key])).get(node.key)
            if known is None:
                return None
            asset = await self.deps.assets(s).get(known)
            data = await self.deps.store.get_bytes(asset.storage_key)
        return _loaded(data)

    def _answers(
        self,
        clip: _Clip,
        frames: Sequence[_Frame],
        asked: Sequence[Question],
        answers: Sequence[Answer],
    ) -> tuple[list[Check], list[Fault]]:
        times = [f.at_s for f in frames]
        of = {q.number: q for q in asked}
        # Somebody who is not there wears nothing wrong: one defect, not three.
        gone = {
            (of[a.question].shot_id, of[a.question].entity_id)
            for a in answers
            if a.verdict == "no" and of[a.question].code is DefectCode.MISSING_ENTITY
        }
        opening = {p.predicate_id: p for s in clip.unit.shots for p in s.contract.pre}
        ids = {m.slug: m.entity_id for m in clip.members}
        wrong = [
            (q.shot_id, opening[q.predicate_id])
            for a in answers
            if a.verdict == "no" and (q := of[a.question]).shot_id and q.predicate_id in opening
        ]
        said = said_by((shot, p) for shot, p in wrong if shot)
        said |= {  # to the left of somebody who is not there
            (shot, p.predicate_id)
            for shot, p in wrong
            if shot and p.kind == "left_of" and (shot, ids.get(p.value)) in gone
        }
        checks, faults = [], []
        for a in answers:
            q = of[a.question]
            start, end = clip.window(q.shot_id)
            around = 0.5 / self.config.samples.judge_per_s
            at = [times[i - 1] for i in a.images if start <= times[i - 1] <= end]
            if at and a.verdict == "no":
                start, end = max(start, min(at) - around), min(end, max(at) + around)
            right = {"yes": True, "no": False, "cannot_tell": None}[a.verdict]
            details: dict[str, Any] = {"question": q.text, "code": q.code.value}
            if a.seen:
                details["seen"] = a.seen
            checks.append(
                Check(
                    "judge",
                    right,
                    a.confidence,
                    q.shot_id,
                    q.entity_id,
                    q.predicate_id,
                    round(start, 3),
                    round(end, 3),
                    details,
                )
            )
            same = (q.shot_id, q.entity_id) in gone and q.code is not DefectCode.MISSING_ENTITY
            same = same or (q.shot_id, q.predicate_id) in said
            if right is False and not same:
                shot = q.shot_id or _shot_at(clip.windows, start)
                faults.append(
                    Fault(
                        q.code,
                        q.severity,
                        a.confidence,
                        round(start, 3),
                        round(end, 3),
                        a.seen.strip(),
                        fix=" ".join(a.fix.split()),
                        shot_id=shot,
                        entity_id=q.entity_id,
                        evidence={
                            "question": q.text,
                            "whole": q.shot_id is None,
                            "times": [times[i - 1] for i in a.images],
                        },
                    )
                )
        return checks, faults

    # ------------------------------------------------------------------ files
    async def _images(self, ids: Sequence[UUID]) -> Mapping[UUID, LLMImage]:
        """These images as Claude and the embedder read them: small, by asset."""
        a = models.Asset
        async with self.deps.db.session() as s:
            rows = {r.id: r for r in await s.scalars(select(a).where(a.id.in_(list(ids))))}
            small = {
                r.id: UUID(str(t)) for r in rows.values() if (t := r.meta.get("thumbnail_asset_id"))
            }
            thumbs = {
                r.id: r for r in await s.scalars(select(a).where(a.id.in_(list(small.values()))))
            }
        found = {}
        for asset_id, row in rows.items():
            sent = thumbs.get(small[asset_id], row) if asset_id in small else row
            try:
                data = await self.deps.store.get_bytes(sent.storage_key)
            except StorageError as exc:  # one image less, not a check less
                log.warning("reference.unreadable", asset_id=str(asset_id), why=exc.detail)
                continue
            found[asset_id] = LLMImage(media_type=sent.mime, data=data)
        return found


def _reference_label(m: Member) -> str:
    return f"{m.name}, {m.kind}" + ("" if m.pictured else ", in other clothes than in this clip")


def _neighbour_label(b: Beside, ends: bool) -> str:
    side = "just before this clip, its last image" if ends else f"just {b.when} this clip"
    return f"another shot of the film, {side}"


def _shot_at(windows: Sequence[ShotWindow], at_s: float) -> str | None:
    found = [w for w in windows if w.start_s <= at_s + 1e-6]
    return found[-1].shot_id if found else None


def _actions(clip: _Clip, frames: Sequence[_Frame], judged: Judgement) -> list[Check]:
    """When each gesture is over: nothing is right or wrong about it, the montage waits for it."""
    ends = ends_of_action(judged, clip.windows, [(f.shot_id, f.at_s) for f in frames])
    return [
        Check("action", None, None, w.shot_id, start_s=w.start_s, end_s=round(ends[w.shot_id], 3))
        for w in clip.windows
        if w.shot_id in ends
    ]


def _dumped(judged: Judgement) -> bytes:
    said = {
        "answers": [a.model_dump() for a in judged.answers],
        "action_over": list(judged.action_over),
    }
    return json.dumps(said, ensure_ascii=False).encode()


def _loaded(data: bytes) -> Judgement:
    said = json.loads(data)
    if isinstance(said, list):  # judged before the end of a gesture was asked (TM-05)
        said = {"answers": said, "action_over": []}
    return Judgement(
        [Answer.model_validate(a) for a in said["answers"]], tuple(said["action_over"])
    )


def _seconds(value: float) -> str:
    return f"{value:.1f}".replace(".0", "").replace(".", ",") + " s"


_WORDS: dict[str, tuple[Severity, str]] = {
    "ID_DRIFT": ("high", "{who} ne se ressemble plus à partir de {start}."),
    "ID_SWAP": ("high", "{who} et {other} ont échangé leur apparence."),
    "MISSING_ENTITY": ("high", "On ne voit pas {who}."),
    "EXTRA_ENTITY": ("medium", "Il y a quelqu’un de trop à l’image."),
}


def _identity_fault(f: Finding, names: Mapping[UUID, str]) -> Fault:
    severity, words = _WORDS[f.code]
    other = f.evidence.get("with")
    return Fault(
        DefectCode(f.code),
        severity,
        round(min(1.0, f.confidence), 3),
        round(f.start_s, 3),
        round(f.end_s, 3),
        words.format(
            who=names.get(f.entity_id, "Quelqu’un") if f.entity_id else "Quelqu’un",
            other=names.get(UUID(str(other)), "quelqu’un d’autre") if other else "",
            start=_seconds(f.start_s),
        ),
        fix="Remove the extra figure." if f.code == "EXTRA_ENTITY" else "",
        shot_id=f.shot_id,
        entity_id=f.entity_id,
        evidence=dict(f.evidence),
    )


def _place_fault(seat: Seat, names: Mapping[str, str], start: float, end: float) -> Fault:
    """Somebody who does not stand where the view of the shot puts them."""
    p = seat.predicate
    who = names.get(p.subject.slug, p.subject.slug)
    if p.kind == "left_of":
        other = names.get(p.value, p.value)
        words = f"{who} doit être à gauche de {other} quand le plan s’ouvre ; c’est l’inverse."
        fix = f"When the shot opens, {who} stands to the left of {other}."
    else:
        side = "droite" if seat.x > seat.against else "gauche"
        words = f"{who} est trop à {side} quand le plan s’ouvre, d’après la vue du plateau."
        where = {"middle": "near the middle"}.get(
            side_of(seat.against), f"on the {side_of(seat.against)} side"
        )
        fix = f"When the shot opens, {who} stands {where} of the picture."
    return Fault(
        DefectCode.SPATIAL_MISMATCH,
        p.severity,
        seat.confidence,
        round(start, 3),
        round(end, 3),
        words,
        fix=fix,
        shot_id=seat.shot_id,
        entity_id=p.subject.entity_id,
        evidence={"x": round(seat.x, 3), "against": round(seat.against, 3), "mark": p.value},
    )


__all__ = ["NO_CLAUDE", "NO_WORDS", "QualityControl"]
