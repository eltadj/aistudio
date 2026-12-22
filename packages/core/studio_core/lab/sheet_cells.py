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

Approving a cell (ST-15) does it all in one gesture: the image is kept for the cell, becomes a
reference of the exploration's entity with the cell's role and metadata, and is approved. The
reference the cell held before, if any and not an anchor, is retired: a cell holds one
reference. Clearing the cell undoes both: no image is kept and its reference is retired
(ST-25). Only a person approves.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.assets import Actor, CapsuleService
from studio_core.config import LabPresetsConfig
from studio_core.db import models
from studio_core.errors import CellCheckRequired, Forbidden, InvalidInput, NotFound
from studio_core.ir.lab import ReferenceAttrs
from studio_core.lab.capsule_build import PromotionService
from studio_core.lab.generations import merge_attrs, split_attrs
from studio_core.lab.sheet_checks import doubts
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
    suspect, other = doubts(found)
    if suspect is not None:
        issues.append(CellIssue(suspect, ISSUE_TEXT[suspect]))
    if other and other != str(output.id):
        issues.append(CellIssue("duplicate", ISSUE_TEXT["duplicate"], UUID(str(other))))
    return issues


@dataclass(frozen=True)
class CellApproval:
    choice: models.SheetChoice
    item: models.CapsuleItem
    retired: list[models.CapsuleItem]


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
        preset = sheet_sets(self.presets, exploration.kind)[set_key]
        if generation.media != preset.media:
            raise InvalidInput(f"this sheet cell takes a {preset.media}", field="output_id")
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
        # Also when the image stays the same: « Garder l’ancienne » answers a newer version.
        choice.output_id, choice.chosen_by = output.id, chosen_by
        choice.chosen_at = func.now()
        await self.session.flush()
        await self.session.refresh(choice)
        return choice

    async def clear(
        self, exploration: models.Exploration, set_key: str, cell_key: str, *, actor: Actor
    ) -> bool:
        """« Ne plus valider »: the cell keeps no image any more, and the reference that image
        gave the character is retired with it (ST-25), never an anchor."""
        c = models.SheetChoice
        choice = await self.session.scalar(
            select(c).where(
                c.exploration_id == exploration.id, c.set_key == set_key, c.cell_key == cell_key
            )
        )
        if choice is None:
            return False
        if exploration.entity_id is not None:
            cell = await self.cell(exploration, set_key, cell_key)
            await self._retire_former(
                exploration.entity_id,
                {choice.output_id},
                sheet_sets(self.presets, exploration.kind)[set_key].role,
                actor=actor,
                reason=f"n’est plus validée dans la case {cell.label}",
            )
        await self.session.delete(choice)
        await self.session.flush()
        return True

    async def _made_for(self, exploration_id: UUID, set_key: str, cell_key: str) -> set[UUID]:
        """The images made for this cell (one per generation, ADR 0008)."""
        o, g = models.GenerationOutput, models.Generation
        rows = await self.session.scalars(
            select(o.id)
            .join(g, g.id == o.generation_id)
            .where(
                g.exploration_id == exploration_id,
                g.sheet["set"].astext == set_key,
                g.sheet["cells"][0]["key"].astext == cell_key,
                func.jsonb_array_length(g.sheet["cells"]) == 1,
            )
        )
        return set(rows.all())

    async def _retire_former(
        self,
        entity_id: UUID,
        output_ids: set[UUID],
        role: str,
        *,
        actor: Actor,
        reason: str,
        keep: UUID | None = None,
    ) -> list[models.CapsuleItem]:
        """The references the entity got from these images in this role; an anchor stays, and so
        does the image in `keep`: two versions may be the same picture."""
        ci, o = models.CapsuleItem, models.GenerationOutput
        assets = set(
            (await self.session.scalars(select(o.asset_id).where(o.id.in_(output_ids)))).all()
        )
        former = await self.session.scalars(
            select(ci).where(
                ci.entity_id == entity_id,
                ci.asset_id.in_(assets - {keep}),
                ci.role == role,
                ci.status != "retired",
                ci.is_anchor.is_(False),
            )
        )
        capsules = CapsuleService(self.session)
        return [await capsules.retire(old.id, actor=actor, reason=reason) for old in former.all()]

    async def approve(
        self,
        exploration: models.Exploration,
        set_key: str,
        cell_key: str,
        output_id: UUID,
        *,
        actor: Actor,
        confirm: bool,
    ) -> CellApproval:
        """Keep the image for the cell and make it an approved reference of the entity, in
        one gesture; the cell's former reference (not an anchor) is retired."""
        if not actor.is_human:
            raise Forbidden("only a person approves a reference")
        if exploration.entity_id is None:
            raise InvalidInput("this exploration works on no entity", field="entity_id")
        c = models.SheetChoice
        before = await self.session.scalar(
            select(c.output_id).where(
                c.exploration_id == exploration.id, c.set_key == set_key, c.cell_key == cell_key
            )
        )
        cell = await self.cell(exploration, set_key, cell_key)
        choice = await self.choose(
            exploration, set_key, cell_key, output_id, chosen_by=actor.name, confirm=confirm
        )
        output = await self.session.get(models.GenerationOutput, output_id)
        assert output is not None  # chosen above
        role = sheet_sets(self.presets, exploration.kind)[set_key].role
        capsules = CapsuleService(self.session)
        ci = models.CapsuleItem
        item = await self.session.scalar(
            select(ci).where(
                ci.entity_id == exploration.entity_id,
                ci.asset_id == output.asset_id,
                ci.role == role,
                ci.status != "retired",
            )
        )
        if item is None:
            item = await PromotionService(self.session, self.presets).promote(
                output.id, actor=actor, entity_id=exploration.entity_id, role=role
            )
        else:  # proposed earlier, maybe for another cell: it takes this cell's metadata
            known, _ = split_attrs(output.attrs or {})
            clean = known.model_dump(mode="json", exclude_none=True, exclude={"ir_version"})
            item = await capsules.update(item.id, actor=actor, attrs=clean)
        preset = sheet_sets(self.presets, exploration.kind)[set_key]
        if preset.tag_cells and cell.label.casefold() not in {t.casefold() for t in item.tags}:
            # A perspective or a named fixed element of a place: the reference says which.
            item = await capsules.update(item.id, actor=actor, tags=[*item.tags, cell.label])
        if item.status == "candidate":
            item = await capsules.approve(item.id, actor=actor, note=f"case {cell.label}")
        # The reference it had: from the image kept until now, or from another image made for
        # this cell (approved among the references, without being kept here).
        former = await self._made_for(exploration.id, set_key, cell_key)
        if before is not None:
            former.add(before)
        retired = await self._retire_former(
            exploration.entity_id,
            former - {output.id},
            role,
            actor=actor,
            reason=f"remplacée dans la case {cell.label}",
            keep=output.asset_id,
        )
        return CellApproval(choice=choice, item=item, retired=retired)
