"""The image kept for each cell of a sheet (ST-14, ADR 0008).

A cell (`views.front`, `expressions.joy`...) gets its images from its own generations, one image
each. A person keeps one (`sheet_choices`), replaces it with any other image of the exploration,
or regenerates the cell; a kept cell stays as it is when the rest of the sheet is made again.
Giving an image a cell copies the cell's metadata onto it (its angle, its expression), so the
capsule and the reference planner read the right tag.

Before that, the image is checked (`scores["composition"]`, written when it was stored): several
silhouettes, a grid of panels or a near copy of another image need the person's confirmation,
and so does an image of an old sheet (one generation for a whole set, before ADR 0008), whose
proposed cell is only a guess from its rank.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.config import LabPresetsConfig
from studio_core.db import models
from studio_core.errors import CellCheckRequired, InvalidInput, NotFound
from studio_core.ir.lab import ReferenceAttrs
from studio_core.lab.generations import merge_attrs
from studio_core.lab.sheets import SheetCell, SheetSetRequest, expand_set, sheet_sets

IssueCode = Literal["grid", "several", "duplicate", "old_sheet"]

ISSUE_TEXT: dict[IssueCode, str] = {
    "grid": "L’image ressemble à une grille de plusieurs vues.",
    "several": "L’image semble montrer plusieurs silhouettes.",
    "duplicate": "L’image est presque identique à une autre image de la planche.",
    "old_sheet": (
        "Ancienne planche : l’image vient d’un appel qui faisait tout l’ensemble ; "
        "sa case n’est qu’une proposition."
    ),
}


@dataclass(frozen=True)
class CellIssue:
    code: IssueCode
    message: str
    other_output_id: UUID | None = None

    def to_json(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "other_output_id": None if self.other_output_id is None else str(self.other_output_id),
        }


def is_old_sheet(generation: models.Generation) -> bool:
    """A generation made for several cells at once (before ADR 0008)."""
    return len((generation.sheet or {}).get("cells", [])) > 1


def output_issues(
    output: models.GenerationOutput, generation: models.Generation
) -> list[CellIssue]:
    """What a person must look at before this image takes a cell."""
    issues: list[CellIssue] = []
    if is_old_sheet(generation):
        issues.append(CellIssue("old_sheet", ISSUE_TEXT["old_sheet"]))
    found = (output.scores or {}).get("composition") or {}
    suspect = found.get("suspect")
    if suspect in ("grid", "several"):
        issues.append(CellIssue(suspect, ISSUE_TEXT[suspect]))
    other = found.get("duplicate_of")
    if other and other != str(output.id):
        issues.append(CellIssue("duplicate", ISSUE_TEXT["duplicate"], UUID(str(other))))
    return issues


class SheetCellService:
    def __init__(self, session: AsyncSession, presets: LabPresetsConfig) -> None:
        self.session = session
        self.presets = presets

    async def choices(self, exploration: models.Exploration) -> Sequence[models.SheetChoice]:
        c = models.SheetChoice
        rows = await self.session.scalars(
            select(c).where(c.exploration_id == exploration.id).order_by(c.set_key, c.chosen_at)
        )
        return rows.all()

    async def cell(self, exploration: models.Exploration, set_key: str, cell_key: str) -> SheetCell:
        """A preset cell, or a cell a person added to an earlier sheet of this exploration."""
        if set_key not in sheet_sets(self.presets, exploration.kind):
            raise InvalidInput(f"no sheet set {set_key!r} for a {exploration.kind}", field="set")
        preset = expand_set(self.presets, exploration.kind, SheetSetRequest(set=set_key))
        for cell in preset.cells:
            if cell.key == cell_key:
                return cell
        g = models.Generation
        made = await self.session.scalars(
            select(g.sheet).where(
                g.exploration_id == exploration.id, g.sheet["set"].astext == set_key
            )
        )
        for sheet in made:
            for cell in (sheet or {}).get("cells", []):
                if cell.get("key") == cell_key:
                    return SheetCell(
                        key=cell_key,
                        label=str(cell.get("label") or cell_key),
                        prompt="",
                        attrs=ReferenceAttrs.model_validate(cell.get("attrs") or {}),
                    )
        raise NotFound(f"no cell {cell_key!r} in the set {set_key!r} of this exploration")

    async def choose(
        self,
        exploration: models.Exploration,
        set_key: str,
        cell_key: str,
        output_id: UUID,
        *,
        chosen_by: str,
        confirm: bool,
    ) -> models.SheetChoice:
        """Keep an image for a cell: its metadata becomes the cell's, it is kept. A suspicious
        image needs `confirm` (409 `cell_check_required` with the issues otherwise)."""
        cell = await self.cell(exploration, set_key, cell_key)
        o, g = models.GenerationOutput, models.Generation
        row = (
            await self.session.execute(
                select(o, g).join(g, g.id == o.generation_id).where(o.id == output_id)
            )
        ).first()
        if row is None or row[1].exploration_id != exploration.id:
            raise NotFound(f"output {output_id} is not an image of this exploration")
        output, generation = row
        if generation.media != "image":
            raise InvalidInput("a sheet cell takes an image", field="output_id")
        if output.state == "rejected":
            raise InvalidInput("a rejected image cannot take a cell", field="output_id")
        issues = output_issues(output, generation)
        if issues and not confirm:
            raise CellCheckRequired(
                " ".join(i.message for i in issues),
                issues=[i.to_json() for i in issues],
            )
        a = cell.attrs  # every field of a cell is given, so a former angle is cleared
        change = ReferenceAttrs(
            view_yaw=a.view_yaw,
            expression=a.expression,
            pose=a.pose,
            framing=a.framing,
            preset=a.preset,
        )
        output.attrs = merge_attrs(output.attrs or {}, change)
        if output.state == "new":
            output.state = "kept"
        c = models.SheetChoice
        choice = await self.session.scalar(
            select(c).where(
                c.exploration_id == exploration.id, c.set_key == set_key, c.cell_key == cell_key
            )
        )
        if choice is None:
            choice = models.SheetChoice(
                exploration_id=exploration.id, set_key=set_key, cell_key=cell_key
            )
            self.session.add(choice)
        choice.output_id, choice.chosen_by = output.id, chosen_by
        await self.session.flush()
        await self.session.refresh(choice)
        return choice

    async def clear(self, exploration: models.Exploration, set_key: str, cell_key: str) -> bool:
        c = models.SheetChoice
        result = await self.session.execute(
            delete(c).where(
                c.exploration_id == exploration.id, c.set_key == set_key, c.cell_key == cell_key
            )
        )
        return bool(getattr(result, "rowcount", 0))
