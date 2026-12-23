import Link from "next/link";
import { CostChip } from "@/components/studio/cost-chip";
import { Thumb } from "@/components/studio/thumb";
import { assetContentUrl } from "@/lib/browser-api";
import { initials } from "@/lib/entity";
import { phaseLabel } from "@/lib/journey";
import { isJourneyKind } from "@/lib/journey-words";
import {
  EXPLORATION_KIND_LABELS,
  type Exploration,
  coverOf,
  formatDay,
  generationCount,
} from "@/lib/lab";
import { cn } from "@/lib/utils";

/**
 * An exploration in the Lab's grid (docs/plan.md 17.5, S3): its cover (latest kept output),
 * kind, number of generations, settled cost and date. The whole card opens it.
 */
export function ExplorationCard({
  exploration,
  href,
  coverSrc,
  className,
}: {
  exploration: Exploration;
  href: string;
  /** The cover's URL, when not the stored asset (the /dev/ui gallery). */
  coverSrc?: string;
  className?: string;
}) {
  const e = exploration;
  const cover = coverOf({ cover_asset_id: e.cover_asset_id, brief: e.brief });
  const src = coverSrc ?? (cover ? assetContentUrl(cover) : null);
  const archived = e.status === "archived";
  return (
    <Link
      href={href}
      data-testid="exploration-card"
      data-exploration-id={e.id}
      data-kind={e.kind}
      className={cn(
        "group flex h-full flex-col overflow-hidden rounded-card border border-line bg-panel transition-colors hover:border-line-strong hover:bg-raised",
        className,
      )}
    >
      <div className={cn("relative aspect-[4/3] bg-canvas", archived && "opacity-50 grayscale")}>
        {src ? (
          // eslint-disable-next-line @next/next/no-img-element -- presigned media URLs
          <img
            src={src}
            alt={`Couverture de ${e.title}`}
            data-testid="exploration-cover"
            loading="lazy"
            decoding="async"
            draggable={false}
            className="absolute inset-0 h-full w-full object-contain"
          />
        ) : (
          <Thumb
            alt=""
            seed={e.id}
            label={initials(e.title)}
            ratio="4 / 3"
            rounded="rounded-none"
            className="h-full w-full text-3xl"
          />
        )}
      </div>
      <div className="flex min-w-0 flex-1 flex-col gap-1.5 p-3">
        <div className="flex min-w-0 items-center justify-between gap-2">
          <span className="truncate text-sm font-semibold" data-slot="exploration-title">
            {e.title}
          </span>
          <span className="shrink-0 rounded-chip border border-line px-1.5 text-[0.6875rem] leading-5 text-ink-muted">
            {EXPLORATION_KIND_LABELS[e.kind]}
          </span>
        </div>
        <div className="flex min-w-0 items-center justify-between gap-2 text-xs text-ink-muted">
          <span className="truncate" data-slot="exploration-count">
            {isJourneyKind(e.kind) && e.step ? `${phaseLabel(e.step, e.kind)} · ` : ""}
            {generationCount(e.generations)} · {formatDay(e.updated_at)}
            {archived && " · archivée"}
          </span>
          {e.generations > 0 && <CostChip usd={e.cost_usd} state="settled" />}
        </div>
      </div>
    </Link>
  );
}

export function ExplorationCardSkeleton() {
  return (
    <div className="flex flex-col overflow-hidden rounded-card border border-line bg-panel">
      <div className="aspect-[4/3] animate-pulse bg-raised" />
      <div className="space-y-2 p-3">
        <div className="h-4 w-2/3 rounded bg-raised" />
        <div className="h-3 w-1/2 rounded bg-raised" />
      </div>
    </div>
  );
}
