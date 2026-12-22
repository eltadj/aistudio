"use client";

import { ChevronDown } from "lucide-react";
import { useEffect, useState } from "react";
import { JobProgress, type JobView } from "@/components/studio/job-progress";
import { StreamStatus } from "@/components/studio/stream-status";
import { formatAgo } from "@/lib/format";
import { jobIsActive } from "@/lib/jobs";
import { useFrame } from "./frame-provider";

/**
 * Activity (docs/plan.md 17.3, ST-21): what is being made, live, with its estimated then
 * settled cost, pause and cancel, link to the result. Opened from the top bar and out of the
 * way otherwise. Fed by the event stream (`LiveUpdates`).
 */
export function JobsDrawer() {
  const { frame, toggleDrawer, jobs, stream } = useFrame();
  const active = jobs.filter((j) => jobIsActive(j.status)).length;
  const done = jobs.length - active;
  const summary =
    jobs.length === 0
      ? "Rien en cours"
      : `${active} en cours · ${done} terminé${done > 1 ? "s" : ""}`;
  return (
    <section
      id="jobs-drawer"
      aria-label="Activité"
      data-open={frame.drawerOpen}
      data-stream={stream}
      hidden={!frame.drawerOpen}
      className="col-span-3 border-t border-line bg-panel"
    >
      <div className="flex h-10 items-center gap-3 px-4 text-xs">
        <h2 className="text-sm font-semibold text-ink">Activité</h2>
        <p className="flex-1 truncate text-ink-muted" data-testid="jobs-summary">
          {summary}
        </p>
        <StreamStatus state={stream} />
        <button
          type="button"
          onClick={toggleDrawer}
          className="flex h-8 items-center gap-1 rounded-chip px-2 text-ink-muted hover:bg-raised hover:text-ink"
        >
          <ChevronDown aria-hidden="true" className="size-4" />
          Fermer
          <span className="sr-only"> l’activité</span>
        </button>
      </div>
      <div className="flex h-44 gap-3 overflow-x-auto px-4 pb-3">
        {jobs.length === 0 ? (
          <p className="m-auto text-sm text-ink-muted">
            Les générations lancées apparaissent ici, avec leur progression et leur coût.
          </p>
        ) : (
          // Opened again, it tells the time again.
          <Jobs key={String(frame.drawerOpen)} jobs={jobs} />
        )}
      </div>
    </section>
  );
}

function Jobs({ jobs }: { jobs: readonly JobView[] }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 30_000);
    return () => clearInterval(timer);
  }, []);
  return jobs.map((job) => (
    <JobProgress
      key={job.id}
      job={job}
      when={job.createdAt ? formatAgo(job.createdAt, now) : null}
      className="shrink-0"
    />
  ));
}
