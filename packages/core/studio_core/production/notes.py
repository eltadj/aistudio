"""What a person sees wrong in a clip (docs/plan.md 13 and 16; ticket M7-02).

    add      a note on a moment and a zone of a take: a defect like those the studio finds,
             so it is priced and repaired the same way, on the person's words
    set      a defect that is none, or that counts again

A person's note is certain (confidence 1) and only a person says that its repair is right
(`TakeService.choose`). Nothing here makes a take or spends anything.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.config import RepairConfig
from studio_core.db import models
from studio_core.errors import InvalidInput, InvalidStateTransition, NotFound
from studio_core.ir.generation import GenerationUnitIR
from studio_core.ir.lab import Region
from studio_core.ir.qc import DefectCode
from studio_core.logging import get_logger
from studio_core.perception.cuts import ShotWindow
from studio_core.production.repairs import windows_of
from studio_core.production.take_state import TRANSITIONS
from studio_core.production.takes import TakeService

log = get_logger("production.notes")

About = Literal["image", "voice"]
Judgement = Literal["open", "wontfix"]


class TakeNotes:
    def __init__(self, session: AsyncSession, takes: TakeService, config: RepairConfig) -> None:
        self.session = session
        self.takes = takes
        self.config = config

    async def add(
        self, take_id: UUID, *, text: str, region: Region, about: About = "image", by: str
    ) -> models.Defect:
        """The defect a person's note makes."""
        said = " ".join(text.split())
        if not said:
            raise InvalidInput("Dites ce qui doit changer", field="text")
        if region.t_start_ms is None or region.t_end_ms is None:
            raise InvalidInput("Dites à quel moment du clip", field="region")
        take = await self.takes.get(take_id, lock=True)
        clip = await self.takes.clip(take)
        if clip is None or "repairing" not in TRANSITIONS[take.status]:
            raise InvalidStateTransition("Cette prise ne peut pas être réparée maintenant")
        unit = await self.session.get_one(models.GenerationUnit, take.unit_id)
        ir = GenerationUnitIR.model_validate(unit.unit_ir)
        seconds = (clip.duration_ms or 0) / 1000 or float(ir.duration_s)
        start, end = region.t_start_ms / 1000, min(region.t_end_ms / 1000, seconds)
        if start >= seconds:
            raise InvalidInput("Ce moment est après la fin du clip", field="region")
        shot: str | None
        if about == "voice":
            shot, line, start, end = await self._line(take, ir, start, end)
            code, evidence = DefectCode.DIALOGUE_MISMATCH, {"line_id": line}
        else:
            shot = _shot_at(await windows_of(self.session, take, ir), (start + end) / 2)
            code, evidence = DefectCode.INTENT_MISMATCH, {}
        start, end = self._wide(start, end, seconds)
        found = await self.session.scalar(
            select(models.Shot.id).where(
                models.Shot.episode_id == unit.episode_id, models.Shot.key == shot
            )
        )
        defect = models.Defect(
            take_id=take.id,
            shot_id=found,
            code=code.value,
            severity="high",
            confidence=1.0,
            t_start_ms=round(start * 1000),
            t_end_ms=round(end * 1000),
            description=said,
            evidence={**evidence, **({"box": list(region.box)} if region.box else {}), "by": by},
            origin="human",
            status="open",
        )
        self.session.add(defect)
        self.session.add(
            models.Review(
                item_type="take",
                item_id=take.id,
                verdict="fix",
                note=said,
                note_anchor=_anchor(region),
                reviewer=by,
            )
        )
        await self.session.flush()
        log.info("take.noted", take_id=str(take.id), about=about, by=by)
        return defect

    def _wide(self, start: float, end: float, seconds: float) -> tuple[float, float]:
        """A note on one image is about what is around it too."""
        if end - start >= self.config.note_s:
            return start, end
        middle, half = (start + end) / 2, self.config.note_s / 2
        first = max(0.0, min(middle - half, seconds - self.config.note_s))
        return first, min(seconds, first + self.config.note_s)

    async def _line(
        self, take: models.Take, ir: GenerationUnitIR, start: float, end: float
    ) -> tuple[str, str, float, float]:
        """The line said at this moment, and when: as it was heard, else as it was written."""
        said = {line.line_id: shot.shot_id for shot in ir.shots for line in shot.dialogue}
        c = models.QcCheck
        rows = await self.session.scalars(
            select(c).where(c.take_id == take.id, c.check_type == "dialogue")
        )
        heard = [
            (str(r.details.get("line_id")), (r.t_start_ms or 0) / 1000, (r.t_end_ms or 0) / 1000)
            for r in rows
        ]
        if not heard:
            windows = {w.shot_id: w for w in await windows_of(self.session, take, ir)}
            heard = [
                (line, windows[shot].start_s, windows[shot].end_s)
                for line, shot in said.items()
                if shot in windows
            ]
        heard = [h for h in heard if h[0] in said]
        if not heard:
            raise InvalidInput("Personne ne parle dans ce clip", field="about")
        line, first, last = min(heard, key=lambda h: max(h[1] - end, start - h[2], 0.0))
        return said[line], line, first, last

    async def set(self, defect_id: UUID, status: Judgement, *, by: str) -> models.Defect:
        """Not a defect after all (`wontfix`), or one that counts again (`open`)."""
        defect: models.Defect | None = await self.session.scalar(
            select(models.Defect).where(models.Defect.id == defect_id).with_for_update()
        )
        if defect is None:
            raise NotFound(f"defect {defect_id} not found")
        if defect.status not in ("open", "wontfix"):
            raise InvalidStateTransition("Ce défaut est en cours de réparation, ou réparé")
        defect.status = status
        await self.session.flush()
        log.info("defect.judged", defect_id=str(defect_id), status=status, by=by)
        return defect


def _shot_at(windows: Sequence[ShotWindow], at: float) -> str | None:
    """The shot on screen at this moment."""
    found = next((w for w in windows if w.start_s <= at < w.end_s), None)
    return (found or windows[-1]).shot_id if windows else None


def _anchor(region: Region) -> dict[str, float | int | None]:
    """docs/plan.md 7: `reviews.note_anchor`, the middle of the zone."""
    x, y, w, h = region.box or (0.0, 0.0, 1.0, 1.0)
    return {"t_ms": region.t_start_ms, "x": round(x + w / 2, 4), "y": round(y + h / 2, 4)}


__all__ = ["About", "Judgement", "TakeNotes"]
