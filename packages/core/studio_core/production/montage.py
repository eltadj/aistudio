"""The montage of an episode and its files (docs/plan.md 18, ADR 0015; tickets M8-01 to M8-04).

    plan      read from the database: the clip a person kept for each shot, and every file that
              can be made of them, each under the key of what it is made from
    assemble  before the last gate: the timeline, the subtitles, one light video per opening
    export    after it: the videos to publish, the subtitles, the timeline and its media

Everything is made by FFmpeg, on our machine: it costs nothing. A file made once is found again
by its key; changing one shot, one line or the strong moment makes only what depends on it.
Nothing is held in the database while FFmpeg works.

A person may make the montage themselves on the editing table (`production/editing.py`, ADR 0026):
the last version they put in use is then the film, and the rest is the same.
"""

from __future__ import annotations

import asyncio
import json
import tempfile
import zipfile
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.assets.service import extension
from studio_core.buildgraph import BuildGraph, Node
from studio_core.compiler.comparing import Shown
from studio_core.db import models
from studio_core.errors import ConfigError, InvalidInput, InvalidStateTransition
from studio_core.ir.edit import FilmEdit, Piece, Sound, Title
from studio_core.ir.generation import GenerationUnitIR
from studio_core.ir.shot import ShotIR
from studio_core.ir.story import DialogueLine, StoryIR
from studio_core.logging import get_logger
from studio_core.perception.speech import Word, speech_spans
from studio_core.post.captions import Caption, Chunk, Spoken, captions, chunks, place, srt
from studio_core.post.cutting import (
    FilmedShot,
    Stock,
    document,
    refreshed,
    timeline_of,
    told,
    without_ids,
)
from studio_core.post.render import Film, Opening, Renderer
from studio_core.post.timeline import (
    Cut,
    Laid,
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
Profile = Literal["vertical_master", "vertical_clean", "review_proxy"]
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
    """The clip of a take, with the shots of its unit: the one a person kept, or another one they
    put in the film."""

    unit: models.GenerationUnit
    take: models.Take
    clip: models.Asset
    shots: tuple[tuple[UUID, ShotIR], ...]
    cuts: tuple[float, ...] = ()  # when each shot starts, as the checks of the clip read it
    action_end_s: float | None = None  # when the gesture of its last shot is over, if any

    def lines(self) -> list[DialogueLine]:
        return [line for _, shot in self.shots for line in shot.dialogue]


@dataclass(frozen=True)
class FileNode:
    """A file to make: a video in a profile with an opening, or what goes with it."""

    key: FileKey
    node: Node
    name: str
    profile: Profile | None = None  # none: no video


@dataclass(frozen=True)
class Edited:
    """The montage a person made, and the files it uses."""

    number: int  # the version
    edit: FilmEdit
    media: dict[UUID, models.Asset]
    filmed: tuple[Kept, ...]  # the takes it shows, kept or not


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
    edited: Edited | None = None  # none: the montage the studio makes by itself

    @property
    def media(self) -> dict[UUID, models.Asset]:
        """Every file the film is made of."""
        return self.edited.media if self.edited else {k.clip.id: k.clip for k in self.kept}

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
        whole = bool(units) and len(found) == len(units)
        return await self._until(s, found), whole

    async def _until(self, s: AsyncSession, clips: Sequence[Kept]) -> list[Kept]:
        """The same clips, with the moment the gesture of their last shot is over."""
        ends = await self.deps.takes(s).action_ends([k.take.id for k in clips])
        return [replace(k, action_end_s=ends.get((k.take.id, k.shots[-1][0]))) for k in clips]

    async def plan(
        self, s: AsyncSession, episode_id: UUID, *, edited: Edited | Literal["last"] | None = "last"
    ) -> MontagePlan:
        """`edited`: the version a person put in use last, unless another one is given; None is
        the montage the studio makes by itself."""
        row = await episode_row(s, episode_id)
        state = BuildState.read(row.episode)
        story = story_of(row.episode)
        kept, complete = await self._kept(s, episode_id)
        if edited == "last":
            edited = await self.in_use(s, episode_id, kept) if complete else None
        filmed = edited.filmed if edited else tuple(kept)
        heard = await BuildGraph(s).transcripts([k.clip.sha256 for k in filmed])
        c = self.config
        aspect = story.aspect if story else "9:16"
        inputs: dict[str, Any] = {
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
                    # A clip checked before this was asked keeps its montage.
                    **({} if k.action_end_s is None else {"action": [k.action_end_s, c.hold_s]}),
                }
                for k in filmed
            ],
        }
        if edited is not None:
            inputs |= {
                "edit": without_ids(edited.edit),
                "media": {str(i): a.sha256 for i, a in sorted(edited.media.items())},
                "table": c.table.model_dump(mode="json"),
            }
        node = Node("montage", inputs)
        shots = [shot for k in kept for shot in k.shots]
        if edited is not None:
            there = {p.shot_id for p in edited.edit.pieces}
            shots = [shot for shot in shots if shot[0] in there]
        moment = strong_moment(story, shots, state.moment)
        prefix = f"ep{row.episode.number:02d}"

        def video(key: FileKey, profile: Profile, opening: OpeningKey) -> FileNode:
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
            return FileNode(key, Node("export", inputs), name, profile)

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
            edited=edited,
        )

    # ------------------------------------------------------------------ a person's montage
    async def in_use(
        self, s: AsyncSession, episode_id: UUID, kept: Sequence[Kept]
    ) -> Edited | None:
        """The last version a person put in use; None: the studio's own montage."""
        v = models.FilmEditVersion
        last = await s.scalar(
            select(v).where(v.episode_id == episode_id, v.number > 0).order_by(v.number.desc())
        )
        if last is None or last.content is None:
            return None
        return await self.edited(s, last.number, FilmEdit.model_validate(last.content), kept)

    async def edited(
        self, s: AsyncSession, number: int, edit: FilmEdit, kept: Sequence[Kept]
    ) -> Edited:
        """A montage with the takes kept today, and every file it uses."""
        lengths = {k.clip.id: _seconds(k) for k in kept}
        edit = refreshed(edit, document(self._as_filmed(kept)), lengths)
        a = models.Asset
        ids = {
            *(p.asset_id for p in edit.pieces if p.asset_id is not None),
            *(x.asset_id for x in edit.sounds),
        }
        media = {x.id: x for x in await s.scalars(select(a).where(a.id.in_(ids)))}
        if missing := ids - set(media):
            raise InvalidInput(
                "Un fichier de ce montage n’existe plus", asset_id=str(sorted(missing)[0])
            )
        by_take = {k.take.id: k for k in kept}
        wanted = {p.take_id for p in edit.pieces if p.take_id is not None}
        others = await self.takes(s, wanted - set(by_take))
        filmed = [k for k in (*kept, *others) if k.take.id in wanted and k.clip.id in media]
        return Edited(number, edit, media, tuple(filmed))

    async def takes(self, s: AsyncSession, take_ids: Collection[UUID]) -> list[Kept]:
        """These takes, kept or not, when their clip is there."""
        if not take_ids:
            return []
        t, u = models.Take, models.GenerationUnit
        rows = await s.execute(
            select(t, u).join(u, u.id == t.unit_id).where(t.id.in_(take_ids)).order_by(t.id)
        )
        found = [(take, unit) for take, unit in rows]
        takes = self.deps.takes(s)
        clips = await takes.clips([take for take, _ in found])
        out = []
        for take, unit in found:
            if take.id not in clips:
                continue
            ir = GenerationUnitIR.model_validate(unit.unit_ir)
            shots = tuple(zip(unit.shot_ids, ir.shots, strict=True))
            cuts = await takes.cuts(take, unit.shot_ids)
            out.append(Kept(unit, take, clips[take.id], shots, cuts))
        return await self._until(s, out)

    def _as_filmed(
        self, kept: Sequence[Kept], said: Mapping[UUID, Sequence[Spoken]] | None = None
    ) -> Timeline:
        """The studio's own montage. `said`: the lines of each clip, when they are known: it is
        not cut while somebody speaks."""
        sources = []
        for k in kept:
            heard = [x.end_s for x in (said or {}).get(k.clip.id, ()) if x.heard]
            sources.append(
                Source(
                    unit_key=k.unit.key,
                    take_id=k.take.id,
                    asset_id=k.clip.id,
                    sha256=k.clip.sha256,
                    seconds=_seconds(k),
                    shots=tuple(
                        SourceShot(i, shot.shot_id, shot.duration_s, tuple(shot.dialogue))
                        for i, shot in k.shots
                    ),
                    speech_end_s=max(heard, default=None),
                    action_end_s=k.action_end_s,
                    cuts=k.cuts,
                )
            )
        c = self.config
        return edit(sources, fps=c.fps, aspect="", tail_s=c.tail_s, hold_s=c.hold_s)

    async def automatic(self, s: AsyncSession, episode_id: UUID) -> FilmEdit:
        """The studio's own montage, as something a person can change."""
        plan = await self.plan(s, episode_id, edited=None)
        if not plan.complete:
            raise InvalidStateTransition("Il manque des clips pour monter l’épisode")
        made = await self.read(s, plan)
        if made is not None:
            return document(made.timeline)
        # Not made since a clip changed: the same, from the words already written down.
        said = await self.said(s, plan.kept)
        return document(self._as_filmed(plan.kept, said))

    async def said(self, s: AsyncSession, clips: Sequence[Kept]) -> dict[UUID, list[Spoken]]:
        """When the lines of these clips are said, without listening to anything again."""
        words = await words_of(s, self.deps.store, [k.clip.sha256 for k in clips])
        return {k.clip.id: _placed(k, words.get(k.clip.sha256), ()) for k in clips}

    def chunks(self, said: Sequence[Spoken]) -> list[Chunk]:
        return chunks(said, self.config.captions)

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
        """`final`: the files to publish. Those of a film already out are watched in the studio
        too: its light copies are made with them."""
        media = self.deps.media
        if media is None:
            raise ConfigError("FFmpeg is not available in this process")
        async with self.deps.db.session() as s:
            plan = await self.plan(s, episode_id)
            out = (await episode_row(s, episode_id)).episode.status == "published"
            missing = []
            if not final or out:
                known = await self.found(s, plan.previews)
                missing += [f for f in plan.previews if f.key not in known]
            if final:
                known = await self.found(s, plan.files)
                missing += [f for f in plan.files if f.key not in known]
            montage = await self.read(s, plan)
            filmed = plan.edited.filmed if plan.edited else plan.kept
            words = await words_of(s, self.deps.store, [k.clip.sha256 for k in filmed])
        if not missing:
            return
        if not plan.complete:
            raise InvalidStateTransition("Il manque des clips pour monter l’épisode")
        with tempfile.TemporaryDirectory(prefix="montage-") as tmp:
            work = Path(tmp)
            clips: dict[str, Path] = {}
            for n, file in enumerate(plan.media.values()):
                if file.sha256 not in clips:
                    clips[file.sha256] = work / f"clip-{n:02d}.{extension(file.mime)}"
                    await self.deps.store.download(file.storage_key, clips[file.sha256])
            if montage is None:
                montage = await self._cut(plan, clips, words)
                await self._store(
                    plan, plan.node, _dump(montage), mime="application/json", name=None
                )
            videos = [f for f in missing if f.profile is not None]
            if videos:
                renderer = Renderer(media, self.config)
                film = await renderer.film(montage.timeline, clips, work, montage.captions)
                await self._videos(plan, montage, film, renderer, videos, work)
            for aside in missing:
                if aside.key == "subtitles":
                    text = srt(montage.captions).encode()
                    await self._store(plan, aside.node, text, "application/x-subrip", aside.name)
                elif aside.key == "timeline":
                    packed = await self._pack(plan, montage, clips, work)
                    await self._store(plan, aside.node, packed, "application/zip", aside.name)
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
        filmed = plan.edited.filmed if plan.edited else plan.kept
        said = {
            k.clip.id: await self._said(k, clips[k.clip.sha256], words.get(k.clip.sha256))
            for k in filmed
        }
        if plan.edited is not None:
            timeline = self.timeline(plan.edited, plan.aspect)
            heard = {k.clip.sha256: self.chunks(said[k.clip.id]) for k in filmed}
            return Montage(timeline, tuple(told(timeline, heard, self.config)))
        timeline = replace(self._as_filmed(plan.kept, said), aspect=plan.aspect)
        in_film = [
            moved
            for asset_id, lines in said.items()
            for line in lines
            if (moved := _in_film(timeline, asset_id, line)) is not None
        ]
        return Montage(timeline, tuple(captions(in_film, self.config.captions)))

    def timeline(self, edited: Edited, aspect: str) -> Timeline:
        """The film of a person's montage."""
        shots = {
            i: FilmedShot(shot.shot_id, k.unit.key, tuple(shot.dialogue))
            for k in edited.filmed
            for i, shot in k.shots
        }
        return timeline_of(
            edited.edit,
            aspect=aspect,
            stock={i: stock_of(a) for i, a in edited.media.items()},
            shots=shots,
        )

    async def _said(self, k: Kept, clip: Path, words: list[Word] | None) -> list[Spoken]:
        """When the lines of a clip are said, in the time of the clip."""
        speaking: list[tuple[float, float]] = []
        if words is None and k.lines():
            assert self.deps.media is not None
            if (await self.deps.media.probe(clip)).has_audio:
                quiet = await self.deps.media.silences(
                    clip, under_db=self.speech.silence_db, at_least_s=self.speech.silence_s
                )
                speaking = speech_spans(quiet, _seconds(k))
        return _placed(k, words, speaking)

    # ------------------------------------------------------------------ the files
    def _openings(self, plan: MontagePlan, timeline: Timeline) -> dict[OpeningKey, Opening]:
        head = min(round(self.config.openings.seconds * timeline.fps), timeline.frames)
        rows = list(zip(timeline.cuts, timeline.starts(), strict=True))
        cut, at = next((r for r in rows if plan.moment and r[0].shot_id == plan.moment), rows[-1])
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
    ) -> None:
        openings = self._openings(plan, montage.timeline)
        for file in files:  # each one is kept as soon as it is ready
            assert file.profile is not None
            profile = getattr(self.config.profiles, file.profile)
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
        """What an editing program opens: the timeline, the files it names, the subtitles."""
        name = f"ep{plan.number:02d}"
        filmed = plan.edited.filmed if plan.edited else plan.kept
        names: dict[str, str] = {}
        for k in filmed:  # another take of the same clip has a name of its own
            wanted = media_name(k.unit.key)
            again = wanted in names.values()
            names[k.clip.sha256] = f"medias/{k.clip.sha256[:12]}.mp4" if again else wanted
        for file in plan.media.values():
            names.setdefault(file.sha256, f"medias/{file.sha256[:12]}.{extension(file.mime)}")
        film = to_otio(montage.timeline, title=plan.title or name, names=names)
        texts = {
            f"{name}.otio": write_otio(film),
            f"{name}.srt": srt(montage.captions),
        }

        def write() -> bytes:
            target = work / "montage.zip"
            with zipfile.ZipFile(target, "w", zipfile.ZIP_STORED) as pack:
                for path, text in texts.items():
                    pack.writestr(zipfile.ZipInfo(path), text)
                for sha256, path in names.items():
                    pack.writestr(zipfile.ZipInfo(path), clips[sha256].read_bytes())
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


def _seconds(k: Kept) -> float:
    return (k.clip.duration_ms or 0) / 1000 or sum(x.duration_s for _, x in k.shots)


def _placed(
    k: Kept, words: list[Word] | None, speaking: Sequence[tuple[float, float]]
) -> list[Spoken]:
    if not k.lines():
        return []
    windows, at = [], 0.0
    for _, shot in k.shots:
        windows += [(at, at + shot.duration_s)] * len(shot.dialogue)
        at += shot.duration_s
    return place([(x.line_id, x.text) for x in k.lines()], words or [], windows, speaking)


def stock_of(asset: models.Asset) -> Stock:
    kind = asset.mime.split("/", 1)[0]
    if kind not in ("video", "image", "audio"):
        raise InvalidInput("Ce fichier ne se monte pas", asset_id=str(asset.id))
    return Stock(asset.id, asset.sha256, kind, (asset.duration_ms or 0) / 1000)  # type: ignore[arg-type]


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
                "shot_id": str(c.shot_id) if c.shot_id else None,
                "key": c.key,
                "unit_key": c.unit_key,
                "take_id": str(c.take_id) if c.take_id else None,
                "asset_id": str(c.asset_id) if c.asset_id else None,
                "sha256": c.sha256,
                "start": c.start,
                "frames": c.frames,
                "seconds": c.seconds,
                "lines": [line.model_dump(mode="json") for line in c.lines],
                **({"piece": c.piece.model_dump(mode="json")} if c.piece else {}),
            }
            for c in t.cuts
        ],
        "sounds": [[x.sound.model_dump(mode="json"), x.sha256, x.seconds] for x in t.sounds],
        "titles": [x.model_dump(mode="json") for x in t.titles],
        "ending": t.ending,
        "captions": [[c.start_s, c.end_s, list(c.lines), c.line_id] for c in montage.captions],
    }
    return json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode()


def _load(data: bytes) -> Montage:
    body = json.loads(data)
    lengths = body.get("clip_seconds", {})  # how it was written before the editing table

    def uuid(value: str | None) -> UUID | None:
        return UUID(value) if value else None

    cuts = tuple(
        Cut(
            shot_id=uuid(c["shot_id"]),
            key=c["key"],
            unit_key=c["unit_key"],
            take_id=uuid(c["take_id"]),
            asset_id=uuid(c["asset_id"]),
            sha256=c["sha256"],
            start=c["start"],
            frames=c["frames"],
            lines=tuple(DialogueLine.model_validate(line) for line in c["lines"]),
            seconds=c["seconds"] if "seconds" in c else lengths.get(c["asset_id"], 0),
            piece=Piece.model_validate(c["piece"]) if "piece" in c else None,
        )
        for c in body["cuts"]
    )
    laid = tuple(Laid(Sound.model_validate(x), sha, s) for x, sha, s in body.get("sounds", ()))
    return Montage(
        Timeline(
            fps=body["fps"],
            aspect=body["aspect"],
            cuts=cuts,
            sounds=laid,
            titles=tuple(Title.model_validate(x) for x in body.get("titles", ())),
            ending=body.get("ending", 0),
        ),
        tuple(Caption(a, b, tuple(rows), line) for a, b, rows, line in body["captions"]),
    )


__all__ = [
    "OPENINGS",
    "Edited",
    "FileKey",
    "FileNode",
    "Kept",
    "Montage",
    "MontagePlan",
    "MontageService",
    "OpeningKey",
    "stock_of",
    "strong_moment",
]
