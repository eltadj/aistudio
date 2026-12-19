"use client";

import { useMemo } from "react";
import { useSelectableGrid } from "@/components/selection-provider";
import { SELECTED_OUTLINE, SelectedMark } from "@/components/studio/selected-mark";
import { assetContentUrl } from "@/lib/browser-api";
import { ROLE_LABELS, type CapsuleItem } from "@/lib/canon";
import type { SelectedItem } from "@/lib/selection";
import { cn } from "@/lib/utils";

function preview(item: CapsuleItem): string | null {
  if (item.asset.thumbnail_asset_id) return assetContentUrl(item.asset.thumbnail_asset_id);
  return item.asset.kind === "image" ? assetContentUrl(item.asset.id) : null;
}

/** The card's caption: role, view angle, outfit. */
function label(item: CapsuleItem): string {
  return [
    ROLE_LABELS[item.role],
    item.view_yaw !== null ? `${item.view_yaw}°` : null,
    item.outfit_slug,
  ]
    .filter(Boolean)
    .join(" · ");
}

function selectable(item: CapsuleItem): SelectedItem {
  const { width, height } = item.asset;
  return {
    kind: "reference",
    id: item.id,
    label: label(item),
    thumbUrl: preview(item),
    ratio: width && height ? width / height : null,
  };
}

/** Capsule references, anchors first and marked; selectable as Claude's context. */
export function CapsuleGrid({ items }: { items: CapsuleItem[] }) {
  const sorted = useMemo(
    () => [...items].sort((a, b) => Number(b.is_anchor) - Number(a.is_anchor)),
    [items],
  );
  const choices = useMemo(() => sorted.map(selectable), [sorted]);
  const { listProps, itemProps, isSelected } = useSelectableGrid(choices);
  if (items.length === 0) {
    return (
      <p className="text-sm text-ink-muted">Capsule vide : aucune référence pour l&apos;instant.</p>
    );
  }
  return (
    <ul
      {...listProps}
      aria-label="Références de la capsule"
      data-testid="capsule-grid"
      className="grid grid-cols-3 gap-3 xl:grid-cols-4"
    >
      {sorted.map((item, index) => {
        const src = choices[index]!.thumbUrl;
        const selected = isSelected(item.id);
        return (
          <li
            key={item.id}
            {...itemProps(choices[index]!, index)}
            data-testid="capsule-item"
            data-anchor={item.is_anchor}
            className={cn(
              "relative cursor-pointer overflow-hidden rounded-card border select-none",
              item.is_anchor ? "border-amber-400" : "border-line",
              selected && SELECTED_OUTLINE,
            )}
          >
            <div className="relative aspect-[3/4] bg-raised">
              {src ? (
                // Plain <img>: the source is a redirect to a presigned URL, which the Next.js
                // image optimiser could not fetch with the user's session.
                // eslint-disable-next-line @next/next/no-img-element
                <img
                  src={src}
                  alt=""
                  className="h-full w-full object-cover"
                  loading="lazy"
                  draggable={false}
                />
              ) : (
                <span className="flex h-full items-center justify-center text-xs text-ink-muted">
                  {item.asset.kind}
                </span>
              )}
              {item.is_anchor && (
                <span className="absolute left-1 top-1 rounded bg-amber-400 px-1.5 py-0.5 text-[10px] font-semibold uppercase text-neutral-950">
                  Ancre
                </span>
              )}
              {selected && <SelectedMark />}
              {item.status === "candidate" && (
                <span className="absolute right-1 top-1 rounded bg-neutral-800/90 px-1.5 py-0.5 text-[10px] text-neutral-300">
                  candidate
                </span>
              )}
            </div>
            <div className="px-2 py-1.5 text-xs text-ink-muted">{choices[index]!.label}</div>
          </li>
        );
      })}
    </ul>
  );
}
