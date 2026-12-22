"use client";

import { ArrowLeft } from "lucide-react";
import { PaidButton } from "@/components/lab/paid-button";
import { Button } from "@/components/ui/button";
import {
  type GalleryItem,
  type Similar,
  type SimilarEstimate,
  galleryLabel,
  galleryMedia,
} from "@/lib/gallery";
import { MediaCard } from "@/components/media/media-card";

/** How the others were compared, in one sentence. */
export function likeWords(method: Similar["method"]): string {
  return method === "image"
    ? "Comparées image par image, la plus proche d’abord."
    : "Comparées par qui est dessus et ce qui a été demandé, la plus proche d’abord.";
}

/**
 * « Plus comme celle-ci » (S11): the output the others are compared with, how, and, when images
 * have to be read first, what that costs.
 */
export function GalleryLike({
  source,
  estimate,
  found,
  pending,
  error,
  srcOf,
  onRead,
  onClose,
}: {
  source: GalleryItem | null;
  estimate: { data?: SimilarEstimate; isFetching: boolean; isError: boolean; error: Error | null };
  found: Similar | null;
  pending: boolean;
  error: string | null;
  srcOf?: (item: GalleryItem) => string;
  onRead: (usd: number | null) => void;
  onClose: () => void;
}) {
  const toRead = estimate.data?.to_read ?? 0;
  const shown = source && galleryMedia(source);
  const own = source && srcOf?.(source);
  return (
    <section
      aria-label="Plus comme celle-ci"
      data-testid="gallery-like-panel"
      data-method={found?.method ?? estimate.data?.method}
      className="flex flex-wrap items-center gap-4 rounded-card border border-line bg-panel p-3"
    >
      {shown && (
        <MediaCard
          item={own ? { ...shown, src: own, thumbSrc: own } : shown}
          width={96}
          height={96}
        />
      )}
      <div className="min-w-60 flex-1 space-y-1">
        <h2 className="font-semibold">Plus comme celle-ci</h2>
        {source && <p className="line-clamp-1 text-sm text-ink-muted">{galleryLabel(source)}</p>}
        <p className="text-sm text-ink-muted" role="status">
          {found
            ? likeWords(found.method)
            : pending
              ? "Comparaison en cours…"
              : toRead > 0
                ? `${toRead} image${toRead > 1 ? "s" : ""} à lire une première fois ; ensuite, comparer ne coûte plus rien.`
                : estimate.isError
                  ? null
                  : "Recherche…"}
        </p>
        {(error ?? (estimate.isError ? estimate.error?.message : null)) && (
          <p role="alert" className="text-sm text-danger">
            {error ?? estimate.error?.message}
          </p>
        )}
      </div>
      {!found && toRead > 0 && (
        <PaidButton
          label="Lire et comparer"
          testId="gallery-read"
          estimate={estimate as Parameters<typeof PaidButton>[0]["estimate"]}
          pending={pending}
          onLaunch={onRead}
        />
      )}
      <Button variant="ghost" size="sm" onClick={onClose} data-testid="gallery-like-close">
        <ArrowLeft aria-hidden="true" />
        Revenir à la galerie
      </Button>
    </section>
  );
}
