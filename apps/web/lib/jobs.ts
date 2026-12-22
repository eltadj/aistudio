/** Generation jobs as the drawer shows them (generations.status, docs/plan.md 7). */

export const JOB_STATUSES = [
  "queued",
  "submitted",
  "running",
  "completed",
  "failed",
  "cancelled",
  "budget_blocked",
] as const;
export type JobStatus = (typeof JOB_STATUSES)[number];

/** One look per phase (docs/plan.md 17.4): skeleton, animated bar, thumbnail, red, amber. */
export type JobPhase = "waiting" | "running" | "done" | "failed" | "budget" | "cancelled";

export function jobPhase(status: JobStatus): JobPhase {
  switch (status) {
    case "queued":
    case "submitted":
      return "waiting";
    case "running":
      return "running";
    case "completed":
      return "done";
    case "failed":
      return "failed";
    case "budget_blocked":
      return "budget";
    case "cancelled":
      return "cancelled";
  }
}

export const JOB_STATUS_LABELS: Record<JobStatus, string> = {
  queued: "En file",
  submitted: "Envoyé",
  running: "En cours",
  completed: "Terminé",
  failed: "Échec",
  cancelled: "Annulé",
  budget_blocked: "Bloqué par le budget",
};

/** A job can be paused or cancelled until the provider has answered. */
export function jobIsActive(status: JobStatus): boolean {
  const phase = jobPhase(status);
  return phase === "waiting" || phase === "running";
}

/** Jobs launched together that still have something to do: one card pauses them all (L2-09). */
export interface JobSet {
  workflowId: string;
  /** « Vues, Expressions », as the sheet names them. */
  label: string;
  done: number;
  total: number;
}

interface GroupedJob {
  status: JobStatus;
  workflowId?: string | null;
  group?: string | null;
}

/** The sets under way among the drawer's jobs, in their order. The Autopilot has its own card. */
export function runningSets(jobs: readonly GroupedJob[]): JobSet[] {
  const sets = new Map<string, JobSet & { active: boolean }>();
  for (const job of jobs) {
    const id = job.workflowId;
    if (!id?.startsWith("character-sheet-")) continue;
    const set = sets.get(id) ?? {
      workflowId: id,
      label: "",
      done: 0,
      total: 0,
      active: false,
    };
    // Newest first in the drawer: the first set launched is named first.
    if (job.group && !set.label.split(", ").includes(job.group))
      set.label = set.label ? `${job.group}, ${set.label}` : job.group;
    set.total += 1;
    if (jobIsActive(job.status)) set.active = true;
    else set.done += 1;
    sets.set(id, set);
  }
  return [...sets.values()]
    .filter((s) => s.active && s.total > 1)
    .map(({ workflowId, label, done, total }) => ({ workflowId, label, done, total }));
}
