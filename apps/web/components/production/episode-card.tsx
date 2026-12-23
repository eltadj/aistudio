"use client";

import { Pause, TriangleAlert } from "lucide-react";
import Link from "next/link";
import { Thumb } from "@/components/studio/thumb";
import { assetContentUrl } from "@/lib/browser-api";
import { type EpisodeCard as Card, STATUS_LABELS, waitLabel } from "@/lib/episode";
import { formatUsd, formatUsdShort } from "@/lib/format";
import { cn } from "@/lib/utils";

/** An episode in a list (S13, S1): its first image, where it is, what it cost. */
export function EpisodeCard({
  episode,
  aspect = "9 / 16",
  imageSrc,
  compact = false,
}: {
  episode: Card;
  aspect?: string;
  /** The image's URL, when not the stored asset (the /dev/ui gallery). */
  imageSrc?: string;
  compact?: boolean;
}) {
  const e = episode;
  const src = imageSrc ?? (e.thumbnail_asset_id ? assetContentUrl(e.thumbnail_asset_id) : null);
  const waits = e.paused ? "En pause" : waitLabel(e.waits);
  return (
    <Link
      href={`/e/${e.id}`}
      data-testid="episode-card"
      data-episode-id={e.id}
      data-status={e.status}
      className={cn(
        "flex gap-4 rounded-card bg-panel p-3 pr-4 hover:bg-raised",
        e.status === "abandoned" && "opacity-60",
      )}
    >
      <Thumb
        src={src}
        alt=""
        seed={e.id}
        label={String(e.number)}
        ratio={aspect}
        className={cn("shrink-0 self-start text-2xl", compact ? "w-12" : "w-20")}
      />
      <span className="flex min-w-0 flex-1 flex-col gap-1">
        <span className="text-xs text-ink-muted">Épisode {e.number}</span>
        <span className={cn("font-semibold", compact ? "truncate text-sm" : "line-clamp-2")}>
          {e.title}
        </span>
        {!compact && <span className="line-clamp-2 text-sm text-ink-muted">{e.intent}</span>}
        <span className="mt-auto flex flex-wrap items-center gap-x-2 text-xs">
          <span className={e.status === "published" ? "text-canonical" : "text-ink"}>
            {STATUS_LABELS[e.status]}
          </span>
          {waits && (
            <span className="inline-flex items-center gap-1 text-candidate">
              {e.paused && <Pause aria-hidden="true" className="size-3" />}
              {waits}
            </span>
          )}
          {e.problem && (
            <span className="inline-flex items-center gap-1 text-danger">
              <TriangleAlert aria-hidden="true" className="size-3" />
              {e.problem.title ?? "Une étape s’est arrêtée"}
            </span>
          )}
          <span className="ml-auto text-ink-muted tabular-nums">
            {formatUsd(e.budget.spent_usd + e.budget.reserved_usd)} /{" "}
            {formatUsdShort(e.budget.cap_usd)}
          </span>
        </span>
      </span>
    </Link>
  );
}
