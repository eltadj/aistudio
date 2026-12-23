"use client";

import type { components } from "@studio/ts-types/api";
import { Zoomable } from "@/components/media/zoomable";
import { assetContentUrl } from "@/lib/browser-api";
import { assetMedia } from "@/lib/versions";
import { useViewer } from "@/lib/viewer";
import { cn } from "@/lib/utils";

type Asset = components["schemas"]["AssetOut"];

/** The references a version of someone adds, then those it leaves out; one opens the viewer. */
export function VersionImages({
  added,
  removed,
  srcOf = assetContentUrl,
}: {
  added: readonly Asset[];
  removed: readonly Asset[];
  srcOf?: (assetId: string) => string;
}) {
  const all = [
    ...added.map((asset) => ({ asset, sign: "added" as const, label: "Référence ajoutée" })),
    ...removed.map((asset) => ({ asset, sign: "removed" as const, label: "Référence retirée" })),
  ].filter((r) => r.asset.kind === "image");
  const open = useViewer(all.map((r) => assetMedia(r.asset, r.label)));
  if (all.length === 0) return null;
  return (
    <ul className="mt-1 flex flex-wrap items-end gap-3" data-testid="version-images">
      {all.map(({ asset, sign, label }, i) => (
        <li
          key={asset.id}
          data-sign={sign}
          data-asset-id={asset.id}
          className="flex flex-col gap-1"
        >
          <Zoomable label={label} onOpen={() => open(i)}>
            {/* eslint-disable-next-line @next/next/no-img-element -- presigned media URLs */}
            <img
              src={srcOf(asset.thumbnail_asset_id ?? asset.id)}
              alt={label}
              className={cn(
                "h-32 w-auto rounded-chip ring-2",
                sign === "added" ? "ring-approved" : "opacity-70 ring-danger",
              )}
            />
          </Zoomable>
          <span className="text-xs text-ink-muted">{sign === "added" ? "Ajoutée" : "Retirée"}</span>
        </li>
      ))}
    </ul>
  );
}
