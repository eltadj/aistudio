"use client";

import { assetContentUrl } from "@/lib/browser-api";
import { ROLE_LABELS, type CapsuleItem } from "@/lib/canon";

function preview(item: CapsuleItem): string | null {
  if (item.asset.thumbnail_asset_id) return assetContentUrl(item.asset.thumbnail_asset_id);
  return item.asset.kind === "image" ? assetContentUrl(item.asset.id) : null;
}

/** Capsule references, anchors first and marked. */
export function CapsuleGrid({ items }: { items: CapsuleItem[] }) {
  if (items.length === 0) {
    return (
      <p className="text-sm text-neutral-500">
        Capsule vide : aucune référence pour l&apos;instant.
      </p>
    );
  }
  const sorted = [...items].sort((a, b) => Number(b.is_anchor) - Number(a.is_anchor));
  return (
    <ul data-testid="capsule-grid" className="grid grid-cols-3 gap-3 xl:grid-cols-4">
      {sorted.map((item) => {
        const src = preview(item);
        return (
          <li
            key={item.id}
            data-testid="capsule-item"
            data-anchor={item.is_anchor}
            className={`overflow-hidden rounded-lg border ${item.is_anchor ? "border-amber-400" : "border-neutral-800"}`}
          >
            <div className="relative aspect-[3/4] bg-neutral-900">
              {src ? (
                // Plain <img>: the source is a redirect to a presigned URL, which the Next.js
                // image optimiser could not fetch with the user's session.
                // eslint-disable-next-line @next/next/no-img-element
                <img
                  src={src}
                  alt={`${ROLE_LABELS[item.role]} ${item.tags.join(" ")}`}
                  className="h-full w-full object-cover"
                  loading="lazy"
                />
              ) : (
                <span className="flex h-full items-center justify-center text-xs text-neutral-500">
                  {item.asset.kind}
                </span>
              )}
              {item.is_anchor && (
                <span className="absolute left-1 top-1 rounded bg-amber-400 px-1.5 py-0.5 text-[10px] font-semibold uppercase text-neutral-950">
                  Ancre
                </span>
              )}
              {item.status === "candidate" && (
                <span className="absolute right-1 top-1 rounded bg-neutral-800/90 px-1.5 py-0.5 text-[10px] text-neutral-300">
                  candidate
                </span>
              )}
            </div>
            <div className="px-2 py-1.5 text-xs text-neutral-400">
              {ROLE_LABELS[item.role]}
              {item.view_yaw !== null && ` · ${item.view_yaw}°`}
              {item.outfit_slug && ` · ${item.outfit_slug}`}
            </div>
          </li>
        );
      })}
    </ul>
  );
}
