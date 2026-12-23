"use client";

import {
  CircleCheck,
  CircleDollarSign,
  Clapperboard,
  FlaskConical,
  Gauge,
  House,
  LayoutGrid,
  type LucideIcon,
  Orbit,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  FOOT_SPACES,
  SPACES,
  type Space,
  type SpaceId,
  activeSpace,
  spaceHref,
} from "@/lib/spaces";
import { waitingCount } from "@/lib/review";
import { useReviewCounts } from "@/lib/review-queries";
import { cn } from "@/lib/utils";
import { useFrame } from "./frame-provider";

const ICONS: Record<SpaceId, LucideIcon> = {
  home: House,
  lab: FlaskConical,
  library: LayoutGrid,
  world: Orbit,
  production: Clapperboard,
  inbox: CircleCheck,
  quality: Gauge,
  costs: CircleDollarSign,
};

/**
 * Left rail (docs/plan.md 17.3, ST-21): the workspaces, each an icon over its name, then at
 * the foot what waits for a person, what it is worth and what it costs. `G` then the letter goes there too.
 */
export function Rail() {
  const { universe, universeId } = useFrame();
  const active = activeSpace(usePathname());
  const counts = useReviewCounts(universeId, Boolean(universeId));
  const waiting = counts.data ? waitingCount(counts.data) : 0;
  const item = (space: Space) => {
    const Icon = ICONS[space.id];
    const href = spaceHref(space, universe);
    const count = space.id === "inbox" ? waiting : 0;
    const box =
      "relative flex h-14 flex-col items-center justify-center gap-1 rounded-card text-[0.6875rem] leading-none";
    const body = (
      <>
        <Icon aria-hidden="true" className="size-5 shrink-0" />
        <span>{space.label}</span>
        {count > 0 && (
          <span
            aria-hidden="true"
            data-testid="inbox-count"
            className="absolute top-1 right-3.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-candidate px-1 text-[0.6875rem] font-bold text-canvas tabular-nums"
          >
            {count}
          </span>
        )}
      </>
    );
    return (
      <li key={space.id}>
        {href ? (
          <Link
            href={href}
            data-space={space.id}
            aria-current={active === space.id ? "page" : undefined}
            title={
              count > 0 ? `${count} à valider (G puis V)` : `G puis ${space.key.toUpperCase()}`
            }
            className={cn(
              box,
              active === space.id
                ? "bg-overlay font-semibold text-ink"
                : "font-medium text-ink-muted hover:bg-raised hover:text-ink",
            )}
          >
            {body}
          </Link>
        ) : (
          <span
            aria-disabled="true"
            data-space={space.id}
            title="Choisissez d’abord un univers"
            className={cn(box, "cursor-not-allowed text-ink-faint")}
          >
            {body}
          </span>
        )}
      </li>
    );
  };
  const foot = (space: Space) => FOOT_SPACES.includes(space.id);
  return (
    <nav
      aria-label="Navigation principale"
      className="flex min-h-0 flex-col justify-between gap-2 overflow-y-auto border-r border-line bg-panel p-2"
    >
      <ul className="space-y-1">{SPACES.filter((s) => !foot(s)).map(item)}</ul>
      <ul className="space-y-1">{SPACES.filter(foot).map(item)}</ul>
    </nav>
  );
}
