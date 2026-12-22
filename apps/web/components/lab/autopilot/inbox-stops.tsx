"use client";

import Link from "next/link";
import { useFrame } from "@/components/frame/frame-provider";
import { CostChip } from "@/components/studio/cost-chip";
import { type AutopilotRun, runHref, waitingFor } from "@/lib/autopilot";
import { useAutopilotRuns } from "@/lib/autopilot-queries";
import { useUniverses } from "@/lib/queries";
import { formatAgo } from "@/lib/format";
import { useNow } from "@/lib/use-now";

export function InboxStopsView({
  runs,
  now,
  hrefOf,
}: {
  runs: readonly AutopilotRun[];
  now: number;
  hrefOf: (run: AutopilotRun) => string | null;
}) {
  if (runs.length === 0)
    return (
      <p
        data-testid="inbox-empty"
        className="rounded-card border border-dashed border-line p-8 text-center text-sm text-ink-muted"
      >
        L’Autopilot n’attend rien de vous.
      </p>
    );
  return (
    <ul className="flex max-w-3xl flex-col gap-3">
      {runs.map((run) => {
        const href = hrefOf(run);
        return (
          <li
            key={run.id}
            data-testid="inbox-stop"
            data-reason={run.stop?.reason}
            className="flex flex-wrap items-center gap-4 rounded-card border border-line bg-panel p-4"
          >
            <div className="min-w-64 flex-1">
              <p className="text-xs text-ink-muted">
                {run.exploration_title}
                {run.stop && ` · ${formatAgo(run.stop.at, now)}`}
              </p>
              <p className="text-sm font-semibold">{run.stop?.title}</p>
              <p className="text-sm text-ink-muted">
                {run.ready
                  ? "C’est fait : il peut continuer."
                  : (waitingFor(run) ?? run.stop?.detail)}
              </p>
            </div>
            <CostChip state="settled" usd={run.budget.spent_usd} />
            {href && (
              <Link
                href={href}
                className="inline-flex h-8 items-center rounded-chip border border-line-strong px-3 text-sm hover:bg-raised"
              >
                Ouvrir
              </Link>
            )}
          </li>
        );
      })}
    </ul>
  );
}

/** S16, Autopilot (docs/plan.md 17.10; L2-09): the journeys that wait for a person. */
export function InboxStops() {
  const { universeId } = useFrame();
  const universes = useUniverses();
  const runs = useAutopilotRuns(null, ["stopped"]);
  const now = useNow();
  if (!runs.data) return null;
  const slugs = new Map((universes.data ?? []).map((u) => [u.id, u.slug]));
  // The universe at work first.
  const ordered = [...runs.data].sort(
    (a, b) => Number(b.universe_id === universeId) - Number(a.universe_id === universeId),
  );
  return (
    <InboxStopsView
      runs={ordered}
      now={now}
      hrefOf={(run) => {
        const slug = slugs.get(run.universe_id);
        return slug ? runHref(slug, run) : null;
      }}
    />
  );
}
