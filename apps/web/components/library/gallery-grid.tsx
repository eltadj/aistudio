"use client";

import { Bookmark, Check, X } from "lucide-react";
import { useCallback, useMemo } from "react";
import { useSelection } from "@/components/selection-provider";
import { Gallery } from "@/components/media/gallery";
import { formatUsd } from "@/lib/format";
import { type GalleryItem, galleryMedia, selectedOutputs } from "@/lib/gallery";
import type { MediaItem } from "@/lib/media";
import { useViewer } from "@/lib/viewer";
import { type GalleryActions, GallerySelectionBar, GalleryViewerActions } from "./gallery-actions";

const MARK = "flex items-center gap-1 rounded-chip px-1.5 py-0.5 text-[0.6875rem] font-medium";

/** What one sees of an output without opening it: kept, rejected, a reference, how close. */
function Marks({ item, compared }: { item: GalleryItem; compared: boolean }) {
  const { state } = item.output;
  return (
    <span className="absolute top-1 left-1 flex flex-wrap gap-1">
      {state === "kept" && (
        <span className={`${MARK} bg-approved text-canvas`}>
          <Check aria-hidden="true" className="size-3" />
          Gardée
        </span>
      )}
      {state === "rejected" && (
        <span className={`${MARK} bg-overlay/90 text-danger`}>
          <X aria-hidden="true" className="size-3" />
          Rejetée
        </span>
      )}
      {item.use !== "free" && (
        <span className={`${MARK} bg-overlay/90 text-ink`}>
          <Bookmark aria-hidden="true" className="size-3" />
          {item.use === "reference" ? "Référence" : "Proposée"}
        </span>
      )}
      {compared && item.likeness !== null && (
        <span className={`${MARK} bg-overlay/90 text-ink tabular-nums`}>
          {Math.max(0, Math.round(item.likeness * 100))} %
        </span>
      )}
    </span>
  );
}

/**
 * Outputs as a grid one picks from (S11): click, ⌘/Ctrl click, ⇧ click; `Espace` or a double
 * click opens the studio's viewer with the actions of the gallery. What is picked is Claude's
 * context, and gets the bar of grouped actions.
 */
export function GalleryGrid({
  items,
  label,
  universeSlug,
  actions,
  hasMore = false,
  loadingMore = false,
  onLoadMore,
  status,
  compared = false,
  srcOf,
  className,
}: {
  items: readonly GalleryItem[];
  label: string;
  universeSlug: string;
  actions: Omit<GalleryActions, "onCompare">;
  hasMore?: boolean;
  loadingMore?: boolean;
  onLoadMore?: () => void;
  status?: string;
  /** Closest first: how close each one is, when images were compared. */
  compared?: boolean;
  /** Where an item's file is, when not in the studio (the /dev/ui gallery). */
  srcOf?: (item: GalleryItem) => string;
  className?: string;
}) {
  const picked = useSelection((s) => s.items);
  const clear = useSelection((s) => s.unpick);
  const media = useMemo<MediaItem[]>(
    () =>
      items.map((item) => {
        const shown = galleryMedia(item);
        const own = srcOf?.(item);
        return own ? { ...shown, src: own, thumbSrc: own } : shown;
      }),
    [items, srcOf],
  );
  const byId = useMemo(() => new Map(items.map((i) => [i.output.id, i])), [items]);
  const chosen = useMemo(
    () =>
      selectedOutputs(picked).flatMap((id) => {
        const item = byId.get(id);
        return item ? [item] : [];
      }),
    [picked, byId],
  );

  // The viewer's actions need `open` (to compare), and `open` its actions: compare from the grid.
  const open = useViewer(media, (shown, close) => {
    const item = byId.get(shown.id);
    return item ? (
      <GalleryViewerActions
        item={item}
        universeSlug={universeSlug}
        actions={{ ...actions, onCompare: () => {} }}
        close={close}
      />
    ) : null;
  });
  const onCompare = useCallback(
    (a: GalleryItem, b: GalleryItem) =>
      open(
        media.findIndex((m) => m.id === b.output.id),
        { compareWith: a.output.id },
      ),
    [open, media],
  );

  return (
    <div className="space-y-3">
      <Gallery
        items={media}
        label={label}
        kind="output"
        hasMore={hasMore}
        loadingMore={loadingMore}
        onLoadMore={onLoadMore}
        onOpen={open}
        status={status}
        minCell={196}
        cellRatio={1}
        className={className ?? "h-[calc(100dvh-19rem)] min-h-96"}
        overlay={(shown) => {
          const item = byId.get(shown.id);
          return item ? <Marks item={item} compared={compared} /> : null;
        }}
        caption={(shown) => {
          const item = byId.get(shown.id);
          if (!item) return shown.label;
          return (
            <span className="flex gap-2" title={shown.label}>
              <span className="min-w-0 flex-1 truncate">
                {item.exploration_title ?? item.prompt}
              </span>
              <span className="tabular-nums">{formatUsd(item.cost_usd)}</span>
            </span>
          );
        }}
      />
      {chosen.length > 0 && (
        <GallerySelectionBar
          items={chosen}
          universeSlug={universeSlug}
          actions={{ ...actions, onCompare }}
          onClear={clear}
        />
      )}
    </div>
  );
}
