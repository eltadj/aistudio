"""The build graph in the database: `artifacts` and `artifact_edges`."""

from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from studio_core.buildgraph.keys import ArtifactKind, Graph, Node
from studio_core.db import models


class BuildGraph:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def record(self, graph: Graph) -> None:
        """Write what is not known yet. An artifact already made keeps its file."""
        if not graph.nodes:
            return
        a, e = models.Artifact, models.ArtifactEdge
        # Sorted, so that two writers of the same rows never wait for each other in circle.
        rows = [
            {"cache_key": key, "kind": node.kind, "inputs": dict(node.inputs)}
            for key, node in sorted(graph.nodes.items())
        ]
        await self.session.execute(insert(a).values(rows).on_conflict_do_nothing())
        edges = sorted(
            (parent, key)
            for key, node in graph.nodes.items()
            for parent in node.parents
            if parent in graph.nodes
        )
        if edges:
            await self.session.execute(
                insert(e)
                .values([{"parent_key": p, "child_key": c} for p, c in edges])
                .on_conflict_do_nothing()
            )

    async def made(self, node: Node, asset_id: UUID) -> None:
        """The file an artifact turned out to be. A later file for the same inputs (another
        take the person prefers) replaces it."""
        a = models.Artifact
        stmt = insert(a).values(
            cache_key=node.key, kind=node.kind, inputs=dict(node.inputs), asset_id=asset_id
        )
        await self.session.execute(
            stmt.on_conflict_do_update(index_elements=[a.cache_key], set_={"asset_id": asset_id})
        )

    async def fill(self, key: str, asset_id: UUID) -> None:
        """`made`, for an artifact already recorded."""
        found = await self.session.get(models.Artifact, key)
        if found is not None:
            found.asset_id = asset_id

    async def forget(self, key: str) -> None:
        """The file of an artifact is no longer good (its take was refused)."""
        found = await self.session.get(models.Artifact, key)
        if found is not None:
            found.asset_id = None

    async def lookup(self, keys: Sequence[str]) -> dict[str, UUID]:
        """`cache_lookup`: the files already made for these keys."""
        a = models.Artifact
        rows = await self.session.execute(
            select(a.cache_key, a.asset_id).where(
                a.cache_key.in_(list(keys)), a.asset_id.is_not(None)
            )
        )
        return {key: asset_id for key, asset_id in rows if asset_id is not None}

    async def transcripts(self, videos: Sequence[str]) -> dict[str, UUID]:
        """The words known of these clips (their sha256), whoever wrote them down."""
        a = models.Artifact
        video = a.inputs["video"].astext
        rows = await self.session.execute(
            select(video, a.asset_id)
            .where(a.kind == "transcript", video.in_(list(videos)), a.asset_id.is_not(None))
            .order_by(a.created_at, a.cache_key)
        )
        return {sha256: asset_id for sha256, asset_id in rows.all() if asset_id is not None}

    async def invalidate(
        self, key: str, kinds: Sequence[ArtifactKind] = ()
    ) -> list[models.Artifact]:
        """What has to be made again if this artifact changes: all that comes from it, the
        nearest kinds first (unit, shot, episode…)."""
        a, e = models.Artifact, models.ArtifactEdge
        below = select(e.child_key).where(e.parent_key == key).cte("below", recursive=True)
        below = below.union(select(e.child_key).join(below, e.parent_key == below.c.child_key))
        stmt = select(a).where(a.cache_key.in_(select(below.c.child_key)))
        if kinds:
            stmt = stmt.where(a.kind.in_(kinds))
        order: dict[str, int] = {k: n for n, k in enumerate(ORDER)}
        found = await self.session.scalars(stmt)
        return sorted(found, key=lambda x: (order.get(x.kind, len(order)), x.cache_key))


ORDER: tuple[ArtifactKind, ...] = (
    "line",
    "audio",
    "keyframe",
    "last_frame",
    "transcript",
    "unit",
    "shot",
    "animatic",
    "montage",
    "episode",
    "export",
)

__all__ = ["BuildGraph"]
