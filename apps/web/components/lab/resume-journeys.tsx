"use client";

import Link from "next/link";
import { CostChip } from "@/components/studio/cost-chip";
import { Thumb } from "@/components/studio/thumb";
import { assetContentUrl } from "@/lib/browser-api";
import { initials } from "@/lib/entity";
import { FIRST_STEP, phaseLabel } from "@/lib/journey";
import { isJourneyKind } from "@/lib/journey-words";
import { type Exploration, formatDay, generationCount } from "@/lib/lab";

/** A journey in progress: its concept, name, step and cost; the whole card reopens it. */
export function JourneyCard({
  exploration,
  slug,
  imageSrc,
}: {
  exploration: Exploration;
  slug: string;
  /** The image's URL, when not the stored asset (the /dev/ui gallery). */
  imageSrc?: string;
}) {
  const e = exploration;
  const step = e.step ?? FIRST_STEP;
  const stored = e.concept_asset_id ?? e.cover_asset_id;
  const image = imageSrc ?? (stored ? assetContentUrl(stored) : null);
  return (
    <Link
      href={`/u/${slug}/lab/${e.id}`}
      data-testid="resume-card"
      data-exploration-id={e.id}
      data-step={step}
      className="flex items-center gap-4 rounded-card bg-panel p-3 pr-4 hover:bg-raised"
    >
      <Thumb
        src={image}
        alt=""
        seed={e.id}
        label={initials(e.title)}
        ratio="3 / 4"
        className="w-14 shrink-0"
      />
      <span className="flex min-w-0 flex-1 flex-col">
        <span className="truncate text-sm font-medium">{e.title}</span>
        <span className="truncate text-xs text-ink-muted" data-slot="resume-step">
          {isJourneyKind(e.kind) ? phaseLabel(step, e.kind) : generationCount(e.generations)} ·{" "}
          {formatDay(e.updated_at)}
        </span>
      </span>
      {e.generations > 0 && <CostChip usd={e.cost_usd} state="settled" />}
    </Link>
  );
}
