"use client";

import { Thumb } from "@/components/studio/thumb";
import { Zoomable } from "@/components/media/zoomable";
import { assetContentUrl } from "@/lib/browser-api";
import { cn } from "@/lib/utils";
import { assetMedia, type Lineage, lineageLayout, nodeCaption } from "@/lib/versions";
import { useLineage } from "@/lib/versions-queries";
import { useViewer } from "@/lib/viewer";

/** Size of a cell of the drawing, in pixels: the picture, its caption and the gap for lines. */
const CELL = { width: 184, height: 128 };
const PICTURE = 84;

/**
 * Where a media comes from (left) and what came of it (right), each at its real ratio
 * (L2-05). A plain line: it was a reference; a thick one: the image was edited. A picture opens
 * the viewer, with the rest of the graph around it.
 */
export function LineageGraph({
  graph,
  srcOf = assetContentUrl,
}: {
  graph: Lineage;
  srcOf?: (assetId: string) => string;
}) {
  const layout = lineageLayout(graph);
  const place = new Map(layout.nodes.map((p) => [p.node.asset.id, p]));
  const ordered = [...layout.nodes].sort((a, b) => a.column - b.column || a.row - b.row);
  const open = useViewer(ordered.map((p) => assetMedia(p.node.asset, nodeCaption(p.node))));
  const middle = (row: number) => row * CELL.height + PICTURE / 2;
  if (graph.nodes.length === 1) {
    return (
      <p className="text-sm text-ink-muted" data-testid="lineage-alone">
        Créée sans référence, et rien n’en a encore été tiré.
      </p>
    );
  }
  return (
    <div className="overflow-x-auto pb-2">
      <div
        data-testid="lineage-graph"
        role="group"
        aria-label="Origine et suites de l’image"
        className="relative"
        style={{ width: layout.columns * CELL.width, height: layout.rows * CELL.height }}
      >
        <svg aria-hidden="true" className="absolute inset-0 size-full text-line-strong">
          {graph.edges.map((e) => {
            const [a, b] = [place.get(e.source), place.get(e.target)];
            if (!a || !b) return null;
            const [x1, x2] = [
              a.column * CELL.width + CELL.width / 2,
              b.column * CELL.width + CELL.width / 2,
            ];
            const [y1, y2] = [middle(a.row), middle(b.row)];
            const bend = (x2 - x1) / 2;
            return (
              <path
                key={`${e.source}-${e.target}`}
                d={`M ${x1} ${y1} C ${x1 + bend} ${y1}, ${x2 - bend} ${y2}, ${x2} ${y2}`}
                fill="none"
                stroke="currentColor"
                strokeWidth={e.kind === "edited" ? 3 : 1.25}
              />
            );
          })}
        </svg>
        {ordered.map(({ node, column, row }, index) => {
          const caption = nodeCaption(node);
          const focus = node.asset.id === graph.focus;
          const ratio = (node.asset.width ?? 1) / (node.asset.height ?? 1);
          return (
            <div
              key={node.asset.id}
              data-testid="lineage-node"
              data-asset-id={node.asset.id}
              data-depth={node.depth}
              className="absolute flex flex-col items-center gap-1 text-xs"
              style={{ left: column * CELL.width, top: row * CELL.height, width: CELL.width }}
            >
              <span className="flex items-center justify-center" style={{ height: PICTURE }}>
                <Zoomable label={caption} onOpen={() => open(index)}>
                  <Thumb
                    src={
                      node.asset.kind === "audio"
                        ? null
                        : srcOf(node.asset.thumbnail_asset_id ?? node.asset.id)
                    }
                    alt={caption}
                    seed={node.asset.id}
                    ratio={String(ratio)}
                    className={cn(
                      "max-w-32 bg-canvas",
                      ratio > 128 / PICTURE ? "w-32" : "h-[84px]",
                      focus && "ring-2 ring-ink",
                    )}
                  />
                </Zoomable>
              </span>
              <span
                className={cn("max-w-36 truncate", focus ? "font-medium" : "text-ink-muted")}
                title={node.prompt ?? caption}
              >
                {focus ? "Cette image" : caption}
              </span>
            </div>
          );
        })}
      </div>
      <p className="mt-1 text-xs text-ink-muted">
        À gauche, ce qui a servi ; à droite, ce qui en a été tiré. Trait épais : image retouchée.
        {graph.truncated && " Seules les étapes les plus proches sont montrées."}
      </p>
    </div>
  );
}

/** The graph of one output, read when its fold opens. */
export function OutputLineage({ outputId }: { outputId: string }) {
  const lineage = useLineage(outputId);
  if (lineage.isPending) {
    return <div aria-busy="true" className="h-24 animate-pulse rounded-chip bg-raised" />;
  }
  if (lineage.isError) {
    return (
      <p role="alert" className="text-xs text-danger">
        {lineage.error.message}
      </p>
    );
  }
  return <LineageGraph graph={lineage.data} />;
}
