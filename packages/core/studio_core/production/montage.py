"""The montage of an episode and its files (docs/plan.md 18, ADR 0015; tickets M8-01 to M8-04).

    plan      read from the database: the clip a person kept for each shot, and every file that
              can be made of them, each under the key of what it is made from
    assemble  before the last gate: the timeline, the subtitles, one light video per opening
    export    after it: the videos to publish, the subtitles, the timeline and its media

Everything is made by FFmpeg, on our machine: it costs nothing. A file made once is found again
by its key; changing one shot, one line or the strong moment makes only what depends on it.
Nothing is held in the database while FFmpeg works.
"""

from __future__ import annotations

import asyncio
import json
import tempfile
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.buildgraph import BuildGraph, Node
from studio_core.compiler.comparing import Shown
from studio_core.db import models
from studio_core.errors import ConfigError, InvalidStateTransition
from studio_core.ir.generation import GenerationUnitIR
from studio_core.ir.shot import ShotIR
from studio_core.ir.story import DialogueLine, StoryIR
from studio_core.logging import get_logger
from studio_core.perception.speech import Word, speech_spans
from studio_core.post.captions import Caption, Spoken, captions, place, srt
from studio_core.post.render import Film, Opening, Renderer
from studio_core.post.timeline import (
    Cut,
    Source,
    SourceShot,
    Timeline,
    edit,
    media_name,
    to_otio,
    write_otio,
)
from studio_core.production.perceive import words_of
from studio_core.production.script import episode_row, story_of
from studio_core.production.state import BuildState, Release, progress

if TYPE_CHECKING:
    from studio_core.config import PostConfig
    from studio_core.deps import StudioDeps

log = get_logger("production.montage")
OpeningKey = Literal["direct", "close", "moment"]
FileKey = Literal["direct", "close", "moment", "clean", "subtitles", "timeline"]
OPENINGS: tuple[OpeningKey, ...] = ("direct", "close", "moment")
# The beats that hold a strong moment, the best first.
STRONG = ("turn", "payoff", "cliffhanger")
_FILE_NAMES: dict[FileKey, str] = {
    "direct": "ouverture-directe.mp4",
    "close": "autre-cadrage.mp4",
    "moment": "moment-fort.mp4",
    "clean": "sans-sous-titres.mp4",
    "subtitles": "sous-titres.srt",
    "timeline": "montage.zip",
}


@dataclass(frozen=True)
class Kept:
    """The clip of a unit a person kept, and its shots."""

    unit: models.GenerationUnit
    take: models.Take
    clip: models.Asset
    shots: tuple[tuple[UUID, ShotIR], ...]
    cuts: tuple[float, ...] = ()  # when each shot starts, as the checks of the clip read it

    def lines(self) -> list[DialogueLine]:
        return [line for _, shot in self.shots for line in shot.dialogue]


@dataclass(frozen=True)
class FileNode:
    """A file to make: a video in a profile with an opening, or what goes with it."""

    key: FileKey
    node: Node
    name: str


@dataclass(frozen=True)
class MontagePlan:
    episode_id: UUID
    universe_id: UUID
    number: int
    title: str
    aspect: str
    kept: tuple[Kept, ...]
    complete: bool  # every clip is chosen
    node: Node  # the timeline and the subtitles
    moment: UUID | None  # the shot of the strong moment
    chosen: bool  # by a person
    previews: tuple[FileNode, ...]
    files: tuple[FileNode, ...]

    @property
    def shown(self) -> list[Shown]:
        """What each shot of the film shows, in its order: its clip."""
        return [
            Shown(shot=ir.shot_id, sha256=k.clip.sha256) for k in self.kept for _, ir in k.shots
        ]


@dataclass(frozen=True)
class Montage:
    """The timeline and the subtitles of a plan, once made."""

    timeline: Timeline
    captions: tuple[Caption, ...]
    clip_seconds: dict[UUID, float]


@dataclass(frozen=True)
class MontageView:
    """The montage as it is to be watched: what is made so far, or what was published."""

    plan: MontagePlan
    montage: Montage | None
    moment: UUID | None
    previews: dict[str, UUID]
    files: dict[str, UUID]
    released: bool


def strong_moment(
    story: StoryIR | None, shots: Sequence[tuple[UUID, ShotIR]], chosen: UUID | None
) -> UUID | None:
    """The shot a film may open on: the one a person chose, else that of the beat where the
    story turns, else the longest. The first shot opens the film anyway: another one if there is
    one."""
    if not shots:
        return None
    if chosen in {shot_id for shot_id, _ in shots}:
        return chosen
    others = list(shots[1:]) or list(shots)
    purposes = {
        beat.beat_id: beat.purpose
        for scene in (story.scenes if story else [])
        for beat in scene.beats
    }
    for wanted in STRONG:
        for shot_id, shot in others:
            t = shot.time
            if purposes.get(f"ep{t.episode}.s{t.scene}.b{t.beat}") == wanted:
                return shot_id
    return max(others, key=lambda s: s[1].duration_s)[0]


class MontageService:
    def __init__(self, deps: StudioDeps) -> None:
        if deps.production is None or deps.qc is None:
            raise ConfigError("the production's configuration was not given to this process")
        self.deps = deps
        self.config: PostConfig = deps.production.post
        self.speech = deps.qc.speech

    # ------------------------------------------------------------------ what there is
    async def _kept(self, s: AsyncSession, episode_id: UUID) -> tuple[list[Kept], bool]:
        units = await self.deps.compiler(s).units(episode_id)
        takes = self.deps.takes(s)
        known = await takes.of_units([u.id for u in units])
        found: list[Kept] = []
        for unit in units:
            take = next((t for t in known[unit.id] if t.status == "accepted"), None)
            clip = await takes.clip(take) if take is not None else None
            if unit.status != "approved" or take is None or clip is None:
                continue
            ir = GenerationUnitIR.model_validate(unit.unit_ir)
            shots = tuple(zip(unit.shot_ids, ir.shots, strict=True))
            cuts = await takes.cuts(take, unit.shot_ids)
            found.append(Kept(unit, take, clip, shots, cuts))
        return found, bool(units) and len(found) == len(units)

    async def plan(self, s: AsyncSession, episode_id: UUID) -> MontagePlan:
        row = await episode_row(s, episode_id)
        state = BuildState.read(row.episode)
        story = story_of(row.episode)
        kept, complete = await self._kept(s, episode_id)
        heard = await BuildGraph(s).transcripts([k.clip.sha256 for k in kept])
        c = self.config
        aspect = story.aspect if story else "9:16"
        node = Node(
            "montage",
            {
                "episode": str(episode_id),
                "aspect": aspect,
                "fps": c.fps,
                "tail_s": c.tail_s,
                "captions": c.captions.model_dump(mode="json"),
                "clips": [
                    {
                        "video": k.clip.sha256,
                        "words": str(heard[k.clip.sha256]) if k.clip.sha256 in heard else None,
                        "shots": [
                            [str(i), shot.duration_s, [[x.line_id, x.text] for x in shot.dialogue]]
                            for i, shot in k.shots
                        ],
                        **({"cuts": list(k.cuts)} if k.cuts else {}),
                    }
                    for k in kept
                ],
            },
        )
        shots = [shot for k in kept for shot in k.shots]
        moment = strong_moment(story, shots, state.moment)
        prefix = f"ep{row.episode.number:02d}"

        def video(key: FileKey, profile: str, opening: OpeningKey) -> FileNode:
            inputs: dict[str, Any] = {
                "montage": node.key,
                "episode": str(episode_id),
                "file": key,
                "profile": getattr(c.profiles, profile).model_dump(mode="json"),
                "loudness": c.loudness.model_dump(mode="json"),
                "working": c.working.model_dump(mode="json"),
                "fade_ms": c.fade_ms,
                "opening": {**c.openings.model_dump(mode="json"), "kind": opening},
            }
            if opening == "moment":
                inputs["moment"] = str(moment)
            name = f"{prefix}-{_FILE_NAMES[key]}"
            return FileNode(key, Node("export", inputs), name)

        def aside(key: FileKey) -> FileNode:
            inputs = {
                "montage": node.key,
                "episode": str(episode_id),
                "file": key,
                "title": row.episode.title,
            }
            name = f"{prefix}-{_FILE_NAMES[key]}"
            return FileNode(key, Node("export", inputs), name)

        return MontagePlan(
            episode_id=episode_id,
            universe_id=row.universe.id,
            number=row.episode.number,
            title=row.episode.title,
            aspect=aspect,
            kept=tuple(kept),
            complete=complete,
            node=node,
            moment=moment,
            chosen=moment is not None and moment == state.moment,
            previews=tuple(video(k, "review_proxy", k) for k in OPENINGS),
            files=(
                *(video(k, "vertical_master", k) for k in OPENINGS),
                video("clean", "vertical_clean", "direct"),
                aside("subtitles"),
                aside("timeline"),
            ),
        )

    async def found(self, s: AsyncSession, files: Sequence[FileNode]) -> dict[str, UUID]:
        """The files of a plan already made: their assets."""
        known = await BuildGraph(s).lookup([f.node.key for f in files])
        return {f.key: known[f.node.key] for f in files if f.node.key in known}

    async def assembled(self, s: AsyncSession, plan: MontagePlan) -> bool:
        """There is something to watch: the film as it is now, with each of its openings."""
        return plan.complete and len(await self.found(s, plan.previews)) == len(plan.previews)

    async def exported(self, s: AsyncSession, plan: MontagePlan) -> bool:
        return plan.complete and len(await self.found(s, plan.files)) == len(plan.files)

    async def read(self, s: AsyncSession, plan: MontagePlan) -> Montage | None:
        """The timeline and the subtitles, once made."""
        known = (await BuildGraph(s).lookup([plan.node.key])).get(plan.node.key)
        return None if known is None else await self._open(s, known)

    async def _open(self, s: AsyncSession, asset_id: UUID) -> Montage:
        asset = await self.deps.assets(s).get(asset_id)
        return _load(await self.deps.store.get_bytes(asset.storage_key))

    async def view(self, s: AsyncSession, episode_id: UUID) -> MontageView:
        plan = await self.plan(s, episode_id)
        out = BuildState.read((await episode_row(s, episode_id)).episode).release
        if out is not None:
            published = await self._open(s, out.montage)
            return MontageView(plan, published, out.moment, out.previews, out.files, True)
        previews, files = await self.found(s, plan.previews), await self.found(s, plan.files)
        montage = await self.read(s, plan) if plan.complete else None
        return MontageView(plan, montage, plan.moment, previews, files, False)

    async def release(self, s: AsyncSession, episode_id: UUID) -> Release:
        """The files of an episode about to be published, to be found whatever changes later."""
        plan = await self.plan(s, episode_id)
        montage = (await BuildGraph(s).lookup([plan.node.key])).get(plan.node.key)
        if montage is None or not await self.exported(s, plan):
            raise InvalidStateTransition("Les fichiers de l’épisode ne sont pas prêts")
        return Release(
            montage=montage,
            moment=plan.moment,
            previews=await self.found(s, plan.previews),
            files=await self.found(s, plan.files),
        )

    # ------------------------------------------------------------------ making
    async def assemble(self, episode_id: UUID) -> None:
        await self._make(episode_id, final=False)

    async def export(self, episode_id: UUID) -> None:
        await self._make(episode_id, final=True)

    async def _make(self, episode_id: UUID, *, final: bool) -> None:
        media = self.deps.media
        if media is None:
            raise ConfigError("FFmpeg is not available in this process")
        async with self.deps.db.session() as s:
            plan = await self.plan(s, episode_id)
            files = plan.files if final else plan.previews
            known = await self.found(s, files)
            montage = await self.read(s, plan)
            words = await words_of(s, self.deps.store, [k.clip.sha256 for k in plan.kept])
        missing = [f for f in files if f.key not in known]
        if not missing:
            return
        if not plan.complete:
            raise InvalidStateTransition("Il manque des clips pour monter l’épisode")
        with tempfile.TemporaryDirectory(prefix="montage-") as tmp:
            work = Path(tmp)
            clips: dict[str, Path] = {}
            for n, k in enumerate(plan.kept):
                if k.clip.sha256 not in clips:
                    clips[k.clip.sha256] = work / f"clip-{n:02d}.mp4"
                    await self.deps.store.download(k.clip.storage_key, clips[k.clip.sha256])
            if montage is None:
                montage = await self._cut(plan, clips, words)
                await self._store(
                    plan, plan.node, _dump(montage), mime="application/json", name=None
                )
            videos = [f for f in missing if f.name.endswith(".mp4")]
            if videos:
                renderer = Renderer(media, self.config)
                film = await renderer.film(montage.timeline, clips, work)
                await self._videos(plan, montage, film, renderer, videos, work, final=final)
            for file in missing:
                if file.key == "subtitles":
                    text = srt(montage.captions).encode()
                    await self._store(plan, file.node, text, "application/x-subrip", file.name)
                elif file.key == "timeline":
                    packed = await self._pack(plan, montage, clips, work)
                    await self._store(plan, file.node, packed, "application/zip", file.name)
        log.info(
            "montage.made",
            episode_id=str(episode_id),
            final=final,
            files=len(missing),
            seconds=round(montage.timeline.seconds, 2),
        )

    async def _cut(
        self, plan: MontagePlan, clips: dict[str, Path], words: dict[str, list[Word]]
    ) -> Montage:
        """The timeline, then the subtitles at the time the lines are really said."""
        sources, spoken = [], []
        for k in plan.kept:
            seconds = (k.clip.duration_ms or 0) / 1000 or sum(x.duration_s for _, x in k.shots)
            said = await self._said(k, clips[k.clip.sha256], words.get(k.clip.sha256), seconds)
            heard = [line.end_s for line in said if line.heard]
            sources.append(
                Source(
                    unit_key=k.unit.key,
                    take_id=k.take.id,
                    asset_id=k.clip.id,
                    sha256=k.clip.sha256,
                    seconds=seconds,
                    shots=tuple(
                        SourceShot(i, shot.shot_id, shot.duration_s, tuple(shot.dialogue))
                        for i, shot in k.shots
                    ),
                    speech_end_s=max(heard, default=None),
                    cuts=k.cuts,
                )
            )
            spoken.append((k.clip.id, said))
        timeline = edit(sources, fps=self.config.fps, aspect=plan.aspect, tail_s=self.config.tail_s)
        in_film = [
            moved
            for asset_id, said in spoken
            for line in said
            if (moved := _in_film(timeline, asset_id, line)) is not None
        ]
        return Montage(
            timeline,
            tuple(captions(in_film, self.config.captions)),
            {source.asset_id: source.seconds for source in sources},
        )

    async def _said(
        self, k: Kept, clip: Path, words: list[Word] | None, seconds: float
    ) -> list[Spoken]:
        """When the lines of a clip are said, in the time of the clip."""
        if not k.lines():
            return []
        windows, at = [], 0.0
        for _, shot in k.shots:
            windows += [(at, at + shot.duration_s)] * len(shot.dialogue)
            at += shot.duration_s
        speaking: list[tuple[float, float]] = []
        if words is None:
            assert self.deps.media is not None
            if (await self.deps.media.probe(clip)).has_audio:
                quiet = await self.deps.media.silences(
                    clip, under_db=self.speech.silence_db, at_least_s=self.speech.silence_s
                )
                speaking = speech_spans(quiet, seconds)
        return place([(x.line_id, x.text) for x in k.lines()], words or [], windows, speaking)

    # ------------------------------------------------------------------ the files
    def _openings(self, plan: MontagePlan, timeline: Timeline) -> dict[OpeningKey, Opening]:
        head = min(round(self.config.openings.seconds * timeline.fps), timeline.frames)
        cut = next((c for c in timeline.cuts if c.shot_id == plan.moment), timeline.cuts[-1])
        at = timeline.start_of(cut.shot_id) or 0
        # The heart of the shot rather than its first image, and never past the end of the film.
        start = min(at + max((cut.frames - head) // 2, 0), timeline.frames - head)
        return {
            "direct": Opening(),
            "close": Opening(frames=head, zoom=self.config.openings.zoom),
            "moment": Opening(frames=head, teaser=start),
        }

    async def _videos(
        self,
        plan: MontagePlan,
        montage: Montage,
        film: Film,
        renderer: Renderer,
        files: Sequence[FileNode],
        work: Path,
        *,
        final: bool,
    ) -> None:
        profiles, openings = self.config.profiles, self._openings(plan, montage.timeline)
        for file in files:  # each one is kept as soon as it is ready
            profile = profiles.review_proxy
            if final:
                clean = file.key == "clean"
                profile = profiles.vertical_clean if clean else profiles.vertical_master
            opening = openings["direct" if file.key == "clean" else file.key]  # type: ignore[index]
            made = await renderer.render(
                film, profile, {file.key: opening}, montage.captions, work, head=openings["close"]
            )
            data = await asyncio.to_thread(made[file.key].read_bytes)
            await self._store(plan, file.node, data, "video/mp4", file.name)
            await asyncio.to_thread(made[file.key].unlink)

    async def _pack(
        self, plan: MontagePlan, montage: Montage, clips: dict[str, Path], work: Path
    ) -> bytes:
        """What an editing program opens: the timeline, the clips it names, the subtitles."""
        name = f"ep{plan.number:02d}"
        film = to_otio(
            montage.timeline, title=plan.title or name, clip_seconds=montage.clip_seconds
        )
        texts = {
            f"{name}.otio": write_otio(film),
            f"{name}.srt": srt(montage.captions),
        }

        def write() -> bytes:
            target = work / "montage.zip"
            with zipfile.ZipFile(target, "w", zipfile.ZIP_STORED) as pack:
                for path, text in texts.items():
                    pack.writestr(zipfile.ZipInfo(path), text)
                for k in plan.kept:
                    entry = zipfile.ZipInfo(media_name(k.unit.key))
                    pack.writestr(entry, clips[k.clip.sha256].read_bytes())
            return target.read_bytes()

        return await asyncio.to_thread(write)

    async def _store(
        self, plan: MontagePlan, node: Node, data: bytes, mime: str, name: str | None
    ) -> None:
        async with self.deps.db.session() as s:
            meta = {"export_of": str(plan.episode_id)} | ({"filename": name} if name else {})
            stored = await self.deps.assets(s).put(data, mime=mime, meta=meta)
            graph = BuildGraph(s)
            await graph.made(node, stored.asset.id)
            episode = await s.get_one(models.Episode, plan.episode_id)
            await progress(s, episode, plan.universe_id)


def _in_film(timeline: Timeline, asset_id: UUID, line: Spoken) -> Spoken | None:
    """A line in the time of the film; None: all of it was cut off."""
    words = []
    for w in line.words:
        start = timeline.film_time(asset_id, w.start_s)
        if start is not None:
            words.append(replace(w, start_s=start, end_s=start + w.end_s - w.start_s))
    return replace(line, words=tuple(words)) if words else None


# ---------------------------------------------------------------- as a file
def _dump(montage: Montage) -> bytes:
    t = montage.timeline
    body = {
        "fps": t.fps,
        "aspect": t.aspect,
        "cuts": [
            {
                "shot_id": str(c.shot_id),
                "key": c.key,
                "unit_key": c.unit_key,
                "take_id": str(c.take_id),
                "asset_id": str(c.asset_id),
                "sha256": c.sha256,
                "start": c.start,
                "frames": c.frames,
                "lines": [line.model_dump(mode="json") for line in c.lines],
            }
            for c in t.cuts
        ],
        "captions": [[c.start_s, c.end_s, list(c.lines), c.line_id] for c in montage.captions],
        "clip_seconds": {str(k): v for k, v in montage.clip_seconds.items()},
    }
    return json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode()


def _load(data: bytes) -> Montage:
    body = json.loads(data)
    cuts = tuple(
        Cut(
            shot_id=UUID(c["shot_id"]),
            key=c["key"],
            unit_key=c["unit_key"],
            take_id=UUID(c["take_id"]),
            asset_id=UUID(c["asset_id"]),
            sha256=c["sha256"],
            start=c["start"],
            frames=c["frames"],
            lines=tuple(DialogueLine.model_validate(line) for line in c["lines"]),
        )
        for c in body["cuts"]
    )
    return Montage(
        Timeline(body["fps"], body["aspect"], cuts),
        tuple(Caption(a, b, tuple(rows), line) for a, b, rows, line in body["captions"]),
        {UUID(k): v for k, v in body["clip_seconds"].items()},
    )


__all__ = [
    "OPENINGS",
    "FileKey",
    "FileNode",
    "Montage",
    "MontagePlan",
    "MontageService",
    "OpeningKey",
    "strong_moment",
]
