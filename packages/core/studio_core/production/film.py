"""The finished film watched as a whole, before it is published (ADR 0023; ticket ST-48).

    watch, record   Claude looks at a few images of every shot, in the order of the film, with the
                    official images, the continuity sheet and what the sound measures, and says what
                    does not follow. Each clip was already checked; here one shot is compared with
                    all the others: a face, a shoe, a dresser that changed side
    estimate        what that costs at most

An episode with a sheet is watched before its last gate, and a serious contradiction holds it until
a person films the shot again or says « c’est voulu ». An older one is watched when they ask. A shot
is watched again when its clip changes, or the one before it. No session is held while Claude looks.
"""

from __future__ import annotations

import asyncio
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.agents.continuity import ContinuityAgent, FilmBrief
from studio_core.agents.production import AgentEstimate
from studio_core.compiler.comparing import Moment, Reading
from studio_core.compiler.continuity import PERSONS, note
from studio_core.db import models
from studio_core.errors import ConfigError, InvalidStateTransition
from studio_core.ir.continuity import ContinuityNote
from studio_core.ir.shot import ShotIR
from studio_core.lab.style import style_facts
from studio_core.logging import get_logger
from studio_core.perception.cuts import ShotWindow, sample_times
from studio_core.post.timeline import Timeline
from studio_core.production.continuity import BoardState, ContinuityService, labelled, official
from studio_core.production.looking import pictures
from studio_core.production.montage import MontagePlan
from studio_core.production.script import episode_row
from studio_core.production.state import WATCHABLE, BuildState, progress
from studio_core.providers.llm import LLMImage

if TYPE_CHECKING:
    from studio_core.config import FilmLookConfig
    from studio_core.deps import StudioDeps

log = get_logger("production.film")
FILMING = ("generating", "final_review")  # the stages where the clips are made and chosen
QUIET = "sound-quiet"  # the remark worked out from the sound, always the same one


@dataclass(frozen=True)
class _Instant:
    """An image of the film: when it is seen, and where it is in its clip."""

    moment: Moment
    asset_id: UUID
    clip_s: float


class FilmCheck:
    def __init__(self, deps: StudioDeps) -> None:
        self.deps = deps
        self.continuity = ContinuityService(deps)
        self.config: FilmLookConfig = self.continuity.config.film

    @property
    def agent(self) -> ContinuityAgent:
        return self.continuity.agent

    def checks(self, episode: models.Episode) -> bool:
        """The film of this episode is watched before it is published."""
        sheet = BuildState.read(episode).continuity.sheet
        return sheet is not None and episode.status in FILMING

    async def _brief(
        self, session: AsyncSession, episode_id: UUID, shots: Sequence[ShotIR]
    ) -> tuple[FilmBrief, list[tuple[str, UUID]]]:
        """What Claude is told of the film, and the official images. Its own images, and what is
        new among them, are the caller's."""
        row, story, _ = await self.continuity.episode(session, episode_id)
        state = BuildState.read(row.episode).continuity
        seen = await self.continuity.seen(session, row, shots)
        people = {e.ref.slug for e in seen if e.kind in PERSONS}
        said = await self.continuity.all_notes(session, episode_id, state)
        every = [n for notes in said.values() for n in notes]
        # What the storyboard showed may have changed since: only what the film says is known.
        still = [*said.get("film", ()), *(n for n in said.get("sheet", ()) if n.topic == "rhythm")]
        brief = FilmBrief(
            series=row.series.name,
            story=story,
            shots=shots,
            people={
                s.shot_id: [
                    slug
                    for slug in dict.fromkeys(p.entity.slug for p in s.placements)
                    if slug in people
                ]
                for s in shots
            },
            moments=(),
            sheet=state.sheet,
            style=style_facts(row.universe.style),
            known=[n.said for n in still if n.note_id not in state.intended],
            meant=[n.said for n in every if n.note_id in state.intended],
        )
        return brief, official(seen, self.continuity.config.references)

    # ------------------------------------------------------------------ the price
    async def estimate(
        self, session: AsyncSession, episode_id: UUID, filmed: Sequence[UUID] | None = None
    ) -> AgentEstimate:
        """What watching the film costs at most; `filmed`: the shots about to be filmed. The
        lengths are those asked for: the clips are not all there yet."""
        rows = await self.deps.compiler(session).units(episode_id)
        shots = await self.deps.shot_lists().shots(session, episode_id)
        ids = [i for u in rows for i in u.shot_ids]
        plan = await self.deps.montage().plan(session, episode_id)
        state = BuildState.read((await episode_row(session, episode_id)).episode).continuity
        fresh = set(state.to_watch(plan.shown)) if plan.complete else {s.shot_id for s in shots}
        for shot_id, shot in zip(ids, shots, strict=False):
            if filmed is not None and shot_id in filmed:
                fresh.add(shot.shot_id)
        windows, at = [], 0.0
        for shot in shots:
            windows.append(ShotWindow(shot.shot_id, at, at + shot.duration_s, True))
            at += shot.duration_s
        moments = [Moment(shot, t) for shot, t in self._times(windows)]
        brief, shown = await self._brief(session, episode_id, shots)
        blank = [LLMImage(media_type="image/jpeg", data=b"", label=label) for label, _ in shown]
        frames = [LLMImage(media_type="image/jpeg", data=b"", label=m.shot) for m in moments]
        agent = self.agent
        return agent.agents.estimate(
            agent.film(
                replace(brief, moments=moments, pictures=blank, frames=frames, fresh=sorted(fresh))
            )
        )

    def _times(self, windows: Sequence[ShotWindow]) -> list[tuple[str, float]]:
        return sample_times(windows, self.config.per_s, self.config.images)

    # ------------------------------------------------------------------ watching
    async def watch(self, episode_id: UUID) -> Reading:
        """The film as it is now. Nothing is recorded."""
        montage = self.deps.montage()
        async with self.deps.db.session() as s:
            plan = await montage.plan(s, episode_id)
            cut = await montage.read(s, plan)
            if cut is None or not await montage.assembled(s, plan):
                raise InvalidStateTransition("Le montage se prépare encore : attendez-le")
            film_id = (await montage.found(s, plan.previews))["direct"]
            film = await self.deps.assets(s).get(film_id)
            # A person may have left a shot out of the film, or cut one in two.
            there = {c.shot_id for c in cut.timeline.cuts}
            shots = [shot for k in plan.kept for i, shot in k.shots if i in there]
            brief, shown = await self._brief(s, episode_id, shots)
            state = BuildState.read((await episode_row(s, episode_id)).episode).continuity
        instants = self._instants(cut.timeline)
        with tempfile.TemporaryDirectory(prefix="film-") as tmp:
            frames = await self._frames(plan, instants, Path(tmp))
            quiet = await self._quiet(film, cut.timeline, Path(tmp))
        images = await pictures(
            self.deps, [i for _, i in shown], side_px=self.continuity.config.reference_side_px
        )
        brief = replace(
            brief,
            moments=[i.moment for i in instants],
            pictures=labelled(images, shown),
            frames=frames,
            fresh=[k for k in state.to_watch(plan.shown) if k in {x.shot_id for x in shots}],
            sound=self._sound(quiet, cut.timeline.seconds),
        )
        agent = self.agent
        run = await agent.agents.run(agent.film(brief), episode_id=episode_id)
        kept = [n for n in state.of_film(plan.shown) if n.note_id != QUIET]
        heard = self._too_quiet(quiet, cut.timeline)
        return Reading(
            seen=plan.shown,
            notes=[*kept, *run.output.notes, *([heard] if heard else [])],
            viewer=run.output.viewer,
        )

    def _instants(self, film: Timeline) -> list[_Instant]:
        starts = [at / film.fps for at in film.starts()]
        # Its place names a cut: the same shot may be there twice.
        cuts = {
            str(n): (c, at)
            for n, (c, at) in enumerate(zip(film.cuts, starts, strict=True))
            if c.shot_id is not None and c.moves
        }
        windows = [
            ShotWindow(name, at, at + c.frames / film.fps, True) for name, (c, at) in cuts.items()
        ]
        found = []
        for name, t in self._times(windows):
            c, at = cuts[name]
            assert c.asset_id is not None
            clip_s = c.start / film.fps + (t - at) * c.speed
            if c.seconds:  # past its end, the film holds its last image
                clip_s = min(clip_s, c.seconds - 1 / film.fps)
            found.append(_Instant(Moment(c.key, t), c.asset_id, clip_s))
        return found

    async def _frames(
        self, plan: MontagePlan, instants: Sequence[_Instant], work: Path
    ) -> list[LLMImage]:
        """The images of the clips, without the subtitles, which hide the feet."""
        media = self.deps.media
        if media is None:
            raise ConfigError("FFmpeg is not available in this process")
        clips = plan.media
        there: dict[UUID, Path] = {}
        frames = []
        for n, i in enumerate(instants, start=1):
            if i.asset_id not in there:
                for old in there.values():
                    await asyncio.to_thread(old.unlink, missing_ok=True)
                there = {i.asset_id: work / f"clip-{n:03d}.mp4"}
                await self.deps.store.download(clips[i.asset_id].storage_key, there[i.asset_id])
            image = await media.still(
                there[i.asset_id],
                work / f"image-{n:03d}.jpg",
                at_s=i.clip_s,
                side_px=self.config.side_px,
            )
            frames.append(
                LLMImage(
                    media_type="image/jpeg",
                    data=await asyncio.to_thread(image.read_bytes),
                    label=f"image {n}: shot {i.moment.shot}, {i.moment.at_s:.1f} s",
                )
            )
        return frames

    # ------------------------------------------------------------------ the sound
    async def _quiet(
        self, film: models.Asset, cut: Timeline, work: Path
    ) -> list[tuple[float, float]] | None:
        """When there is next to nothing to hear; None: the film has no sound at all."""
        media, quiet = self.deps.media, self.config.quiet
        assert media is not None
        path = work / "film.mp4"
        await self.deps.store.download(film.storage_key, path)
        if not (await media.probe(path)).has_audio:
            return None
        found = await media.silences(path, under_db=quiet.under_db, at_least_s=quiet.at_least_s)
        return [(a, min(b, cut.seconds)) for a, b in found if a < cut.seconds]

    def _sound(self, quiet: list[tuple[float, float]] | None, seconds: float) -> list[str]:
        if quiet is None:
            return ["the film has no sound track"]
        if not quiet:
            return ["there is always something to hear"]
        times = ", ".join(f"{a:.1f} to {b:.1f} s" for a, b in quiet)
        part = sum(b - a for a, b in quiet) / seconds
        return [
            f"next to nothing to hear (under {self.config.quiet.under_db:g} dB) from {times}: "
            f"{part:.0%} of the film"
        ]

    def _too_quiet(
        self, quiet: list[tuple[float, float]] | None, film: Timeline
    ) -> ContinuityNote | None:
        """A film without a sound around the lines. Measured, so said whatever Claude says."""
        spans = [(0.0, film.seconds)] if quiet is None else quiet
        part = sum(b - a for a, b in spans) / film.seconds if film.seconds else 0.0
        if not spans or part < self.config.quiet.part:
            return None
        starts = [at / film.fps for at in film.starts()]
        shots = list(
            dict.fromkeys(
                c.key
                for c, at in zip(film.cuts, starts, strict=True)
                if c.shot_id is not None
                and any(a < at + c.frames / film.fps and b > at for a, b in spans)
            )
        )
        return note(
            "sound",
            shots,
            f"On n’entend presque rien pendant {part:.0%} du film : "
            "pas d’ambiance, pas de bruit de geste.".replace("%", " %"),
            severity="medium",
            fix="Ajouter une ambiance et les bruits des gestes.",
            at_s=max(spans, key=lambda s: s[1] - s[0])[0],
            note_id=QUIET,
        )

    # ------------------------------------------------------------------ what is kept
    async def record(self, session: AsyncSession, episode_id: UUID, read: Reading) -> None:
        row = await episode_row(session, episode_id, lock=True)
        state = BuildState.read(row.episode)
        state.continuity.film = read
        plan = await self.deps.montage().plan(session, episode_id)
        if plan.complete and not state.continuity.to_watch(plan.shown):
            state.done("film_check")  # else a clip changed meanwhile: watched again
        state.write(row.episode)
        await session.flush()
        await progress(session, row.episode, row.universe.id)
        log.info("film.watched", episode_id=str(episode_id), notes=len(read.notes))

    async def state(self, session: AsyncSession, episode_id: UUID) -> BoardState:
        """Whether the film there is now was watched."""
        episode = (await episode_row(session, episode_id)).episode
        montage = self.deps.montage()
        plan = await montage.plan(session, episode_id)
        state = BuildState.read(episode)
        if plan.complete and state.continuity.film and not state.continuity.to_watch(plan.shown):
            return "done"
        if episode.status not in WATCHABLE or not await montage.assembled(session, plan):
            return "none"
        return "running" if "film_check" in state.asked else "due"


__all__ = ["FILMING", "FilmCheck"]
