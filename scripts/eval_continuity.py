"""How well the studio sees what does not follow from shot to shot (ADR 0023; ST-49). Paid, by hand.

    uv run python scripts/eval_continuity.py --dry-run          # the price, nothing sent
    uv run python scripts/eval_continuity.py                    # asks once, then the seven films
    uv run python scripts/eval_continuity.py --exam film.yaml   # a real film, described elsewhere
    uv run python scripts/eval_continuity.py --eyes clips --judge claude-haiku-5-5 ...

Each film goes through the eyes of production, with its prompts, settings and models, through
BudgetGuard: the sheet when it has none and `sheet` is asked, the storyboard (the first image of
each shot), each clip beside its neighbours, then the film. Prints what each eye saw, what nobody
saw and what was invented, and writes `<out>/continuity-<date>.json`; the marks of the drawn films
are kept in `model_evals`. `--exam`: the same description with `video` and `cuts`, next to the file
of the film; a creator's film stays out of the repository. Needs ANTHROPIC_API_KEY and the local
stack.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy.dialects.postgresql import insert

from studio_core.agents.continuity import BoardBrief, ContinuityAgent, FilmBrief, SheetBrief
from studio_core.agents.production import ClipBrief, PreparedCall, ProductionAgents
from studio_core.agents.prompts import PromptLibrary
from studio_core.agents.structured import run_structured
from studio_core.clients import claude_client
from studio_core.compiler.companions import beside
from studio_core.compiler.continuity import Wardrobe
from studio_core.compiler.lowering import CastEntry
from studio_core.config import (
    ProductionAction,
    load_assets_config,
    load_budget_config,
    load_llm_config,
    load_production_config,
    load_qc_config,
)
from studio_core.db import models
from studio_core.db.session import Database
from studio_core.ir.base import EntityRef
from studio_core.ir.continuity import ContinuitySheet
from studio_core.media import MediaTools
from studio_core.perception.continuity_set import (
    EYES,
    FILE,
    ContinuitySet,
    Dress,
    Eye,
    Film,
    Instant,
    Marks,
    Remark,
    entity_id,
    instants_of,
    known_of,
    load_continuity_set,
    mark,
    metrics,
    people_of,
    remark,
    remark_of_clip,
    sheet_of,
    shots_of,
    story_of,
)
from studio_core.perception.judge import Judgement, Neighbour, Question, questions
from studio_core.perception.verdict import blocks, counts
from studio_core.providers.budget import BudgetGuard
from studio_core.providers.llm import LLMClient, LLMImage
from studio_core.settings import Settings, load_settings

AT_ONCE = 4
ACTIONS: dict[Eye, ProductionAction] = {
    "sheet": "write_continuity",
    "board": "check_board",
    "clips": "judge_clip",
    "film": "check_film",
}
SHOT_CLASS = "continuity"  # of `model_evals`: how a model watches, not how it films


@dataclass
class _Watched:
    """A film on its way through the eyes."""

    film: Film
    sheet: ContinuitySheet | None
    remarks: list[Remark] = field(default_factory=list)
    usd: dict[Eye, Decimal] = field(default_factory=dict)
    viewer: str = ""


class ContinuityEval:
    """The films of a set, ready to be watched by `llm`."""

    def __init__(
        self,
        settings: Settings,
        db: Database,
        llm: LLMClient | None,
        *,
        path: Path | None = None,
        eyes: Sequence[Eye] = EYES[1:],
        judge: str | None = None,
    ) -> None:
        folder = settings.config_dir
        path = path or folder / FILE
        self.db, self.llm, self.eyes = db, llm, tuple(eyes)
        self.config = load_llm_config(folder)
        self.qc = load_qc_config(folder)
        self.look = load_production_config(folder).continuity
        self.media = MediaTools(load_assets_config(folder).media)
        self.set: ContinuitySet = load_continuity_set(path)
        self.beside, self.drawings = path.parent, path.parent / self.set.image_dir
        self.guard = BudgetGuard(db, load_budget_config(folder))
        models_ = settings.agent_models
        if judge:
            models_ = models_.model_copy(update={"qc_judge": judge})
        self.agents = ProductionAgents(
            llm=llm,
            budget=self.guard,
            config=self.config,
            models=models_,
            prompts=PromptLibrary(settings.prompts_dir),
            production=load_production_config(folder),
        )
        self.agent = ContinuityAgent(self.agents)
        self.style = {"guide": self.set.style}

    # ------------------------------------------------------------------ the images
    async def frames(
        self, film: Film, instants: Sequence[Instant], side_px: int, work: Path | None
    ) -> list[LLMImage]:
        """The images themselves; `work`: where those of a video are taken out. None: only their
        number counts, for the price."""
        found = []
        for n, i in enumerate(instants, start=1):
            label = f"image {n}: shot {i.moment.shot}, {i.moment.at_s:.1f} s"
            if i.image is not None:
                data = (self.drawings / i.image).read_bytes()
                found.append(LLMImage(media_type="image/png", data=data, label=label))
                continue
            data = b""
            if work is not None:
                assert film.video is not None
                still = await self.media.still(
                    self.beside / film.video,
                    work / f"{film.name}-{side_px}-{i.moment.at_s:08.3f}.jpg",
                    at_s=i.moment.at_s,
                    side_px=side_px,
                )
                data = still.read_bytes()
            found.append(LLMImage(media_type="image/jpeg", data=data, label=label))
        return found

    def official(self, film: Film) -> list[tuple[str, LLMImage]]:
        """The official images of who and what is in a film, with whose they are."""
        shown = dict.fromkeys(who for p in film.shots for who in p.shows)
        named: list[tuple[str, str, str, str | None]] = [
            (w, p.name, p.kind, p.image) for w in shown if (p := self.set.people[w])
        ]
        place = self.set.places[film.place]
        named.append((film.place, place.name, "location", place.image))
        return [
            (
                slug,
                LLMImage(
                    media_type="image/png",
                    data=(self.drawings / image).read_bytes(),
                    label=f"{name}, {kind}",
                ),
            )
            for slug, name, kind, image in named
            if image
        ]

    # ------------------------------------------------------------------ each eye
    def sheet_call(self, film: Film) -> PreparedCall[Any, Any]:
        def entry(slug: str, kind: str, name: str, look: str) -> CastEntry:
            return CastEntry(EntityRef(entity_id=entity_id(slug), slug=slug), kind, name, look)

        shown = dict.fromkeys(who for p in film.shots for who in p.shows)
        people = {w: self.set.people[w] for w in shown}
        place = self.set.places[film.place]
        return self.agent.sheet(
            SheetBrief(
                series=self.set.series,
                story=story_of(film),
                shots=shots_of(film),
                people={w: Wardrobe(entry(w, p.kind, p.name, p.look)) for w, p in people.items()},
                things=[],
                places={film.place: entry(film.place, "location", place.name, place.look)},
                canon={},
                style=self.style,
                pictures=[image for _, image in self.official(film)],
            )
        )

    async def board_call(
        self, film: Film, sheet: ContinuitySheet, work: Path | None
    ) -> PreparedCall[Any, Any]:
        firsts: dict[str, Instant] = {}
        for i in instants_of(film, self.look.film.per_s, self.look.film.images):
            firsts.setdefault(i.moment.shot, i)
        shots = shots_of(film)
        frames = await self.frames(film, list(firsts.values()), self.look.board_side_px, work)
        return self.agent.board(
            BoardBrief(
                series=self.set.series,
                story=story_of(film),
                shots=shots,
                sheet=sheet,
                people=people_of(film),
                style=self.style,
                pictures=[image for _, image in self.official(film)],
                frames=[
                    f.model_copy(update={"label": f"shot {s.shot_id}"})
                    for f, s in zip(frames, shots, strict=True)
                ],
                fresh=[s.shot_id for s in shots],
            )
        )

    async def film_call(
        self, film: Film, sheet: ContinuitySheet | None, work: Path | None
    ) -> PreparedCall[Any, Any]:
        instants = instants_of(film, self.look.film.per_s, self.look.film.images)
        shots = shots_of(film)
        return self.agent.film(
            FilmBrief(
                series=self.set.series,
                story=story_of(film),
                shots=shots,
                people=people_of(film),
                moments=[i.moment for i in instants],
                sheet=sheet,
                sound=film.sound,
                style=self.style,
                pictures=[image for _, image in self.official(film)],
                frames=await self.frames(film, instants, self.look.film.side_px, work),
                fresh=[s.shot_id for s in shots],
            )
        )

    async def clip_call(
        self, film: Film, number: int, sheet: ContinuitySheet | None, work: Path | None
    ) -> tuple[PreparedCall[Any, Judgement], list[Question]]:
        """A clip as `QualityControl` shows it: official images, neighbours, its own images."""
        samples, shots = self.qc.samples, shots_of(film)
        shot, side = shots[number - 1], samples.judge_side_px

        def of(shot_id: str) -> list[Instant]:
            return instants_of(film, samples.judge_per_s, samples.judge_images, only=shot_id)

        official = self.official(film)[: samples.references]
        references, neighbours = [image for _, image in official], []
        for b in beside([shot.shot_id], shots, sheet):
            ends = b.when == "before"
            [image] = await self.frames(film, [of(b.shot_id)[-1 if ends else 0]], side, work)
            where = "just before this clip, its last image" if ends else "just after this clip"
            label = f"another shot of the film, {where}"
            references.append(image.model_copy(update={"label": label}))
            neighbours.append(Neighbour(b, len(references), ends))
        asked = questions(
            [shot],
            known_of(self.set, film),
            compared={entity_id(slug) for slug, _ in official},
            style=self.set.style,
            sheet=sheet,
            neighbours=neighbours,
            at_most=self.qc.judge.max_questions,
        )
        own = of(shot.shot_id)
        start = own[0].moment.at_s
        images = await self.frames(film, own, side, work)
        prepared = self.agents.judge(
            ClipBrief(
                shots=[shot],
                names={k.entity_id: k.name for k in known_of(self.set, film).values()},
                questions=asked,
                references=references,
                frames=[
                    (shot.shot_id, i.moment.at_s - start, image)
                    for i, image in zip(own, images, strict=True)
                ],
            ),
            about={"eval": f"{film.name} {shot.shot_id}"},
        )
        return prepared, asked

    # ------------------------------------------------------------------ the price
    async def price(self) -> dict[Eye, Decimal]:
        """What each eye costs at most, when every answer is the right shape at once."""
        usd: dict[Eye, Decimal] = dict.fromkeys(self.eyes, Decimal(0))
        estimate = self.agents.estimate
        for film in self.set.films:
            sheet = sheet_of(self.set, film)
            if sheet is None and "sheet" in self.eyes:
                usd["sheet"] += estimate(self.sheet_call(film)).usd
            stand_in = sheet or self._stand_in(film)
            if "board" in self.eyes and (sheet or "sheet" in self.eyes):
                usd["board"] += estimate(await self.board_call(film, stand_in, None)).usd
            if "clips" in self.eyes:
                for n in range(1, len(film.shots) + 1):
                    usd["clips"] += estimate((await self.clip_call(film, n, sheet, None))[0]).usd
            if "film" in self.eyes:
                usd["film"] += estimate(await self.film_call(film, sheet, None)).usd
        return usd

    def _stand_in(self, film: Film) -> ContinuitySheet:
        """As long as the sheet Claude will write, to price what reads it."""
        looks = {
            f"look-{who}": Dress(who=who, clothes="x" * 160, shoes="x" * 80)
            for p in film.shots
            for who in p.shows
        }
        found = sheet_of(self.set, film.model_copy(update={"looks": looks}))
        assert found is not None
        return found

    # ------------------------------------------------------------------ watching
    async def run(self) -> list[Marks]:
        assert self.llm is not None
        gate = asyncio.Semaphore(AT_ONCE)
        with tempfile.TemporaryDirectory(prefix="exam-") as tmp:
            watched = await asyncio.gather(
                *(self._watch(film, Path(tmp), gate) for film in self.set.films)
            )
        return [
            mark(
                w.film,
                w.remarks,
                viewer=w.viewer,
                usd={eye: float(usd) for eye, usd in w.usd.items()},
            )
            for w in watched
        ]

    async def _watch(self, film: Film, work: Path, gate: asyncio.Semaphore) -> _Watched:
        w = _Watched(film, sheet_of(self.set, film))
        if w.sheet is None and "sheet" in self.eyes:
            written = await self._ask(w, "sheet", self.sheet_call(film), gate)
            w.sheet = written.sheet
            w.remarks += [remark("sheet", n) for n in written.notes]

        async def board() -> None:
            if w.sheet is not None:
                call = await self.board_call(film, w.sheet, work)
                notes = await self._ask(w, "board", call, gate)
                w.remarks += [remark("board", n) for n in notes]

        async def whole() -> None:
            read = await self._ask(w, "film", await self.film_call(film, w.sheet, work), gate)
            w.remarks += [remark("film", n) for n in read.notes]
            w.viewer = read.viewer

        async def clip(number: int) -> None:
            call, asked = await self.clip_call(film, number, w.sheet, work)
            judged: Judgement = await self._ask(w, "clips", call, gate)
            of, verdict = {q.number: q for q in asked}, self.qc.verdict
            for a in judged.answers:
                q = of[a.question]
                if a.verdict == "no" and counts(q.code, a.confidence, verdict):
                    stops = blocks(q.code, q.severity, a.confidence, verdict)
                    w.remarks.append(remark_of_clip(number, q.code, a.seen, stops=stops))

        todo = []
        if "board" in self.eyes:
            todo.append(board())
        if "clips" in self.eyes:
            todo += [clip(n) for n in range(1, len(film.shots) + 1)]
        if "film" in self.eyes:
            todo.append(whole())
        await asyncio.gather(*todo)
        return w

    async def _ask(
        self, w: _Watched, eye: Eye, prepared: PreparedCall[Any, Any], gate: asyncio.Semaphore
    ) -> Any:
        assert self.llm is not None
        async with gate:
            run = await run_structured(
                self.llm, self.guard, self.config, prepared.call, prepared.schema,
                check=prepared.check, what=prepared.what,
                max_attempts=self.config.production.max_attempts, scope="system",
            )  # fmt: skip
        w.usd[eye] = w.usd.get(eye, Decimal(0)) + run.cost_usd
        return run.output

    def model(self, eye: Eye) -> str:
        return self.agents.models.for_agent(self.config.production.actions[ACTIONS[eye]].agent)

    async def keep(self, marks: Sequence[Marks]) -> None:
        """In `model_evals`, over the marks of the last run: a line per eye, model and measure."""
        e = models.ModelEval
        there = sum(len(m.found) for m in marks)
        async with self.db.session() as s:
            for eye in self.eyes:
                for metric, value in metrics(marks, eye).items():
                    row = {"value": value, "n": there, "updated_at": datetime.now(UTC)}
                    key = {
                        "backend_id": self.model(eye),
                        "shot_class": f"{SHOT_CLASS}-{eye}",
                        "metric": metric,
                    }
                    await s.execute(
                        insert(e)
                        .values(**key, **row)
                        .on_conflict_do_update(
                            index_elements=[e.backend_id, e.shot_class, e.metric], set_=row
                        )
                    )


# ---------------------------------------------------------------------- the report
def _shots(numbers: Sequence[int]) -> str:
    return "shots " + ", ".join(map(str, sorted(numbers)))


def report(marks: Sequence[Marks], eyes: Sequence[Eye]) -> str:
    lines = []
    for m in marks:
        spent = sum(m.usd.values())
        lines.append(f"\n{m.film}: {len(m.found) - len(m.missed)}/{len(m.found)}, {spent:.3f} $")
        for f in m.found:
            seen = ", ".join(f.eyes) or "NOBODY"
            stop = f"; stopped at {f.stopped}" if f.stopped else ""
            lines.append(f"  [{seen}{stop}] {f.label.what} ({_shots(f.label.shots)})")
            for r in f.by:
                doubt = " (a doubt)" if r.doubt else ""
                lines.append(f"      {r.eye}{doubt}, {_shots(list(r.shots))}: {r.said}")
        for r, fine in m.invented:
            why = f"it is: {fine}" if fine else "not in the list: look at it"
            lines.append(f"  ! {r.eye}, {_shots(list(r.shots))}: {r.said} ({why})")
        if m.viewer:
            lines.append(f"  viewer: {m.viewer}")
    there = sum(len(m.found) for m in marks)
    lines.append("")
    for eye in eyes:
        count, usd = sum(m.seen_by(eye) for m in marks), sum(m.usd.get(eye, 0.0) for m in marks)
        extra = sum(r.eye == eye for m in marks for r, _ in m.invented)
        lines.append(f"{eye:<6} saw {count}/{there}, {extra} not in the list, {usd:.3f} $")
    missed = sum(len(m.missed) for m in marks)
    lines.append(f"all    saw {there - missed}/{there}")
    return "\n".join(lines).lstrip("\n")


def written(marks: Sequence[Marks]) -> list[dict[str, Any]]:
    def said(r: Remark) -> dict[str, Any]:
        return {
            "eye": r.eye,
            "topics": sorted(r.topics),
            "shots": sorted(r.shots),
            "said": r.said,
            "stops": r.stops,
            "doubt": r.doubt,
            "at_s": r.at_s,
        }

    return [
        {
            "film": m.film,
            "usd": m.usd,
            "viewer": m.viewer,
            "mistakes": [
                {**f.label.model_dump(), "eyes": f.eyes, "by": [said(r) for r in f.by]}
                for f in m.found
            ],
            "others": [{**said(r), "really": fine} for r, fine in m.invented],
        }
        for m in marks
    ]


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--exam", type=Path, help="the description of a real film, elsewhere")
    parser.add_argument("--eyes", default="board,clips,film", help=f"among {', '.join(EYES)}")
    parser.add_argument("--judge", help="another model for the clips")
    parser.add_argument("--max-usd", type=float, default=5.0, help="refuse a larger estimate")
    parser.add_argument("--yes", action="store_true", help="do not ask before spending")
    parser.add_argument("--dry-run", action="store_true", help="price it, send nothing")
    parser.add_argument("--out", type=Path, default=Path(".data/evals"))
    args = parser.parse_args()
    eyes = [eye for eye in EYES if eye in args.eyes.split(",")]
    if len(eyes) != len(set(args.eyes.split(","))):
        parser.error(f"--eyes: among {', '.join(EYES)}")

    settings = load_settings()
    db = Database(settings.database_url, pool_size=AT_ONCE)
    try:
        evaluation = ContinuityEval(
            settings,
            db,
            claude_client(settings, load_llm_config(settings.config_dir)),
            path=args.exam,
            eyes=eyes,
            judge=args.judge,
        )
        prices = await evaluation.price()
        total = sum(prices.values(), Decimal(0))
        for eye, usd in prices.items():
            if usd:
                print(f"{eye:<6} at most {usd:.3f} $ with {evaluation.model(eye)}")
            else:
                why = (
                    "no film has a sheet: add --eyes sheet" if eye == "board" else "nothing to ask"
                )
                print(f"{eye:<6} {why}")
        print(f"{len(evaluation.set.films)} film(s): at most {total:.3f} $")
        if args.dry_run:
            return 0
        if evaluation.llm is None:
            print("ANTHROPIC_API_KEY is not set", file=sys.stderr)
            return 2
        if total > Decimal(str(args.max_usd)):
            print(f"above --max-usd {args.max_usd} $", file=sys.stderr)
            return 2
        answer = "y" if args.yes else await asyncio.to_thread(input, "Spend it? [y/N] ")
        if answer.strip().lower() not in ("y", "yes"):
            print("cancelled, nothing spent")
            return 1
        marks = await evaluation.run()
        if args.exam is None:
            await evaluation.keep(marks)
        print(report(marks, eyes))
        args.out.mkdir(parents=True, exist_ok=True)
        path = args.out / f"continuity-{datetime.now(UTC):%Y%m%dT%H%M%SZ}.json"
        found = {"models": {e: evaluation.model(e) for e in eyes}, "films": written(marks)}
        path.write_text(json.dumps(found, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"written to {path}")
        return 0
    finally:
        await db.dispose()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
