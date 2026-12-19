"use client";

import { ChevronDown, ChevronUp } from "lucide-react";
import { JobProgress } from "@/components/studio/job-progress";
import { StreamStatus } from "@/components/studio/stream-status";
import { jobIsActive } from "@/lib/jobs";
import { useFrame } from "./frame-provider";

/**
 * Jobs drawer (docs/plan.md 17.3): live progress, estimated then settled cost, pause and
 * cancel, link to the result. Fed by the event stream (`LiveUpdates`).
 */
export function JobsDrawer() {
  const { frame, toggleDrawer, jobs, stream } = useFrame();
  const active = jobs.filter((j) => jobIsActive(j.status)).length;
  const summary =
    jobs.length === 0
      ? "Aucun job en cours"
      : `${active} en cours · ${jobs.length - active} terminé${jobs.length - active > 1 ? "s" : ""}`;
  return (
    <section
      id="jobs-drawer"
      aria-label="Jobs"
      data-open={frame.drawerOpen}
      data-stream={stream}
      className="col-span-3 border-t border-line bg-panel"
    >
      <div className="flex h-9 items-center gap-3 px-3 text-xs">
        <h2 className="font-semibold text-ink">Jobs</h2>
        <p className="flex-1 truncate text-ink-muted" data-testid="jobs-summary">
          {summary}
        </p>
        <StreamStatus state={stream} />
        <button
          type="button"
          onClick={toggleDrawer}
          aria-expanded={frame.drawerOpen}
          aria-controls="jobs-drawer-list"
          className="flex h-7 items-center gap-1 rounded-chip px-2 text-ink-muted hover:bg-raised hover:text-ink"
        >
          {frame.drawerOpen ? (
            <ChevronDown aria-hidden="true" className="size-4" />
          ) : (
            <ChevronUp aria-hidden="true" className="size-4" />
          )}
          {frame.drawerOpen ? "Réduire" : "Afficher"}
          <span className="sr-only"> les jobs</span>
        </button>
      </div>
      <div
        id="jobs-drawer-list"
        hidden={!frame.drawerOpen}
        className="h-44 gap-3 overflow-x-auto px-3 pb-3 [&:not([hidden])]:flex"
      >
        {jobs.length === 0 ? (
          <p className="m-auto text-sm text-ink-muted">
            Les générations lancées apparaissent ici, avec leur progression et leur coût.
          </p>
        ) : (
          jobs.map((job) => <JobProgress key={job.id} job={job} className="shrink-0" />)
        )}
      </div>
    </section>
  );
}
