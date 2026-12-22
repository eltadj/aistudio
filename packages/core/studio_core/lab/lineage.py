"""Where a media comes from and what came of it (docs/plan.md 17.5; ticket L2-05).

The graph is read from what is stored, never declared: a generation names the output it edits
and, in its spec, every reference it sent; a capsule reference names its asset, and a published
version the assets it holds. A node is an asset, so the same image used twice is one node.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
from typing import Literal
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.assets import AssetService
from studio_core.db import models
from studio_core.errors import NotFound
from studio_core.lab.manifests import read_manifest

EdgeKind = Literal["edited", "reference"]
MAX_DEPTH = 3
MAX_NODES = 60


@dataclass(frozen=True)
class Membership:
    """A media as a reference of an entity, and the published versions that hold it."""

    entity: models.Entity
    role: str
    status: str
    is_anchor: bool
    versions: list[int]


@dataclass
class LineageNode:
    asset: models.Asset
    depth: int  # negative before the media asked about, positive after
    output: models.GenerationOutput | None = None
    generation: models.Generation | None = None
    used_by: list[Membership] = field(default_factory=list)


@dataclass(frozen=True)
class LineageEdge:
    source: UUID  # assets
    target: UUID
    kind: EdgeKind


@dataclass(frozen=True)
class Lineage:
    focus: UUID
    nodes: list[LineageNode]
    edges: list[LineageEdge]
    truncated: bool  # more exists past the depth or the size shown


def spec_assets(generation: models.Generation) -> list[UUID]:
    """The media a generation was made from, in the order of its request."""
    spec = generation.spec
    found = [UUID(r["item"]["asset_id"]) for r in spec.get("references") or []]
    if spec.get("source_asset_id"):
        found.insert(0, UUID(spec["source_asset_id"]))
    return list(dict.fromkeys(found))


class LineageService:
    def __init__(self, session: AsyncSession, assets: AssetService) -> None:
        self.session = session
        self.assets = assets

    async def _made(
        self, asset_ids: Collection[UUID], universe_id: UUID
    ) -> dict[UUID, tuple[models.GenerationOutput, models.Generation]]:
        """How each asset was made here, the first time it was."""
        o, g = models.GenerationOutput, models.Generation
        rows = await self.session.execute(
            select(o, g)
            .join(g, g.id == o.generation_id)
            .where(o.asset_id.in_(asset_ids), g.universe_id == universe_id)
            .order_by(o.created_at.desc(), o.id.desc())
        )
        return {output.asset_id: (output, generation) for output, generation in rows}

    async def _derived(
        self, asset_id: UUID, output_ids: Collection[UUID], universe_id: UUID
    ) -> list[tuple[models.GenerationOutput, models.Generation]]:
        o, g = models.GenerationOutput, models.Generation
        rows = await self.session.execute(
            select(o, g)
            .join(g, g.id == o.generation_id)
            .where(
                g.universe_id == universe_id,
                or_(
                    g.source_output_id.in_(output_ids),
                    g.spec.contains({"source_asset_id": str(asset_id)}),
                    g.spec.contains({"references": [{"item": {"asset_id": str(asset_id)}}]}),
                ),
            )
            .order_by(g.created_at, o.index)
            .limit(MAX_NODES + 1)
        )
        return [(output, generation) for output, generation in rows]

    async def of(self, output_id: UUID, *, depth: int = MAX_DEPTH) -> Lineage:
        output = await self.session.get(models.GenerationOutput, output_id)
        if output is None:
            raise NotFound(f"output {output_id} does not exist", output_id=str(output_id))
        generation = await self.session.get(models.Generation, output.generation_id)
        assert generation is not None  # foreign key
        focus = await self.session.get(models.Asset, output.asset_id)
        assert focus is not None  # foreign key
        universe = generation.universe_id
        nodes = {focus.id: LineageNode(focus, 0, output, generation)}
        edges: dict[tuple[UUID, UUID], LineageEdge] = {}
        truncated = False

        # Before: what each was made from, back to the imports.
        level = [nodes[focus.id]]
        for step in range(1, depth + 2):
            wanted: dict[UUID, list[tuple[UUID, EdgeKind]]] = {}
            for node in level:
                if node.generation is None:
                    continue
                for source in spec_assets(node.generation):
                    edited = node.generation.spec.get("source_asset_id") == str(source)
                    kind: EdgeKind = "edited" if edited else "reference"
                    wanted.setdefault(source, []).append((node.asset.id, kind))
            fresh = [a for a in wanted if a not in nodes]
            if step > depth or len(nodes) + len(fresh) > MAX_NODES:
                truncated = truncated or bool(fresh)
                break
            made = await self._made(fresh, universe)
            level = []
            for asset in await self._assets(fresh):
                nodes[asset.id] = LineageNode(asset, -step, *made.get(asset.id, (None, None)))
                level.append(nodes[asset.id])
            for source, targets in wanted.items():
                for target, how in targets:
                    if source in nodes and source != target:
                        edges[source, target] = LineageEdge(source, target, how)
            if not level:
                break

        # After: what was made from it.
        level = [nodes[focus.id]]
        for step in range(1, depth + 2):
            following: list[LineageNode] = []
            for node in level:
                outputs = [node.output.id] if node.output else []
                for child, by in await self._derived(node.asset.id, outputs, universe):
                    if child.asset_id not in nodes:
                        if step > depth or len(nodes) >= MAX_NODES:
                            truncated = True
                            continue
                        [asset] = await self._assets([child.asset_id])
                        nodes[asset.id] = LineageNode(asset, step, child, by)
                        following.append(nodes[asset.id])
                    if child.asset_id != node.asset.id and nodes[child.asset_id].depth > node.depth:
                        edited = by.spec.get("source_asset_id") == str(node.asset.id) or (
                            node.output is not None and by.source_output_id == node.output.id
                        )
                        edges[node.asset.id, child.asset_id] = LineageEdge(
                            node.asset.id, child.asset_id, "edited" if edited else "reference"
                        )
            level = following
            if not level:
                break

        await self._memberships(nodes, universe)
        return Lineage(
            focus=focus.id,
            nodes=sorted(nodes.values(), key=lambda n: (n.depth, n.asset.created_at, n.asset.id)),
            edges=list(edges.values()),
            truncated=truncated,
        )

    async def _assets(self, ids: Sequence[UUID]) -> list[models.Asset]:
        if not ids:
            return []
        rows = await self.session.scalars(select(models.Asset).where(models.Asset.id.in_(ids)))
        found = {a.id: a for a in rows}
        return [found[i] for i in ids if i in found]

    async def _memberships(self, nodes: dict[UUID, LineageNode], universe_id: UUID) -> None:
        """Stored by content, the same image may also serve another universe: not shown here."""
        ci, entity = models.CapsuleItem, models.Entity
        rows = await self.session.execute(
            select(ci, entity)
            .join(entity, entity.id == ci.entity_id)
            .where(
                ci.asset_id.in_(nodes),
                ci.status != "retired",
                entity.universe_id == universe_id,
            )
            .order_by(ci.created_at, ci.id)
        )
        found = [(item, owner) for item, owner in rows]
        held = await self._versions({owner.id for _, owner in found})
        for item, owner in found:
            nodes[item.asset_id].used_by.append(
                Membership(
                    entity=owner,
                    role=item.role,
                    status=item.status,
                    is_anchor=item.is_anchor,
                    versions=[v for v, ids in held.get(owner.id, []) if item.asset_id in ids],
                )
            )

    async def _versions(
        self, entity_ids: Collection[UUID]
    ) -> dict[UUID, list[tuple[int, set[UUID]]]]:
        e = models.Event
        rows = await self.session.execute(
            select(e.subject_id, e.payload)
            .where(
                e.type == "CapsuleVersionPublished",
                e.subject_id.in_(entity_ids),
                e.superseded_by.is_(None),
            )
            .order_by(e.seq)
        )
        held: dict[UUID, list[tuple[int, set[UUID]]]] = {}
        for subject, payload in rows:
            manifest = await read_manifest(self.assets, str(payload["manifest_sha256"]))
            if subject is not None and manifest is not None:
                held.setdefault(subject, []).append(
                    (int(payload["version"]), {i.asset_id for i in manifest.items})
                )
        return held
