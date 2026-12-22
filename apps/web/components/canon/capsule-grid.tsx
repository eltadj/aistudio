"use client";

import type { InfiniteData, UseInfiniteQueryResult } from "@tanstack/react-query";
import { useMemo } from "react";
import { Gallery } from "@/components/media/gallery";
import { assetContentUrl } from "@/lib/browser-api";
import { ROLE_LABELS, type CapsuleItem } from "@/lib/canon";
import type { MediaItem } from "@/lib/media";

type CapsulePage = { items: CapsuleItem[]; next_cursor?: string | null };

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

function media(item: CapsuleItem): MediaItem {
  const { asset } = item;
  return {
    id: item.id,
    assetId: asset.id,
    kind: asset.kind === "video" || asset.kind === "audio" ? asset.kind : "image",
    label: label(item),
    src: assetContentUrl(asset.id),
    thumbSrc: asset.thumbnail_asset_id ? assetContentUrl(asset.thumbnail_asset_id) : null,
    width: asset.width ?? null,
    height: asset.height ?? null,
    durationMs: asset.duration_ms ?? null,
    fps: asset.fps ?? null,
    mime: asset.mime,
    bytes: asset.bytes,
    sha256: asset.sha256,
  };
}

/** Capsule references in a gallery, anchors first and marked; selectable as Claude's context. */
export function CapsuleGrid({
  query,
}: {
  query: UseInfiniteQueryResult<InfiniteData<CapsulePage>>;
}) {
  const loaded = useMemo(() => query.data?.pages.flatMap((p) => p.items) ?? [], [query.data]);
  // Anchors first among the loaded references (the API lists the oldest first).
  const sorted = useMemo(
    () => [...loaded].sort((a, b) => Number(b.is_anchor) - Number(a.is_anchor)),
    [loaded],
  );
  const items = useMemo(() => sorted.map(media), [sorted]);
  const byId = useMemo(() => new Map(sorted.map((c) => [c.id, c])), [sorted]);

  if (query.isPending) return <p className="text-sm text-ink-muted">Chargement des références…</p>;
  if (query.isError) {
    return (
      <p role="alert" className="text-sm text-danger">
        Impossible de charger les références : {query.error.message}
      </p>
    );
  }
  if (items.length === 0) {
    return (
      <p className="text-sm text-ink-muted">Capsule vide : aucune référence pour l&apos;instant.</p>
    );
  }
  return (
    <Gallery
      items={items}
      label="Références de la capsule"
      kind="reference"
      hasMore={query.hasNextPage}
      loadingMore={query.isFetchingNextPage}
      onLoadMore={() => void query.fetchNextPage()}
      overlay={(item) => {
        const capsule = byId.get(item.id);
        return (
          <>
            {capsule?.is_anchor && (
              <span className="absolute top-1 left-1 rounded-chip bg-candidate px-1.5 py-0.5 text-[10px] font-semibold text-canvas uppercase">
                Officielle
              </span>
            )}
            {capsule?.status === "candidate" && (
              <span className="absolute top-1 right-1 rounded-chip bg-overlay/90 px-1.5 py-0.5 text-[10px] text-ink">
                candidate
              </span>
            )}
          </>
        );
      }}
    />
  );
}
