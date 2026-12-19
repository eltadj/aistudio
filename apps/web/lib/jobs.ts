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
