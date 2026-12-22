import { Ban, CircleAlert, Pause, Wallet, X } from "lucide-react";
import Link from "next/link";
import { Button } from "@/components/ui/button";
import { formatPercent } from "@/lib/format";
import { JOB_STATUS_LABELS, type JobStatus, jobIsActive, jobPhase } from "@/lib/jobs";
import { cn } from "@/lib/utils";
import { CostChip } from "./cost-chip";
import { Thumb } from "./thumb";

export interface JobView {
  id: string;
  label: string;
  status: JobStatus;
  /** 0..1; unknown while running gives an indeterminate bar. */
  progress?: number | null;
  /** Outputs done out of total ("7/10"), for multi-output jobs. */
  done?: number | null;
  total?: number | null;
  estimateUsd?: number | null;
  settledUsd?: number | null;
  /** Readable reason of a failure or a budget stop. */
  reason?: string | null;
  thumbnailUrl?: string | null;
  resultHref?: string | null;
  /** When it was launched (ISO). */
  createdAt?: string | null;
  /** What pauses, amends or cancels it (L2-09). */
  workflowId?: string | null;
  /** The set it belongs to (« Vues »), when it was launched with others. */
  group?: string | null;
}

export interface JobAction {
  label: string;
  onClick: () => void;
}

/**
 * A job in the drawer (docs/plan.md 17.3 and 17.4): skeleton while queued, animated bar and
 * percentage while running, thumbnail when done, red with the reason on failure, amber when
 * the budget stopped it. Estimated cost first, settled cost once known; what ended without a
 * result says that nothing was paid.
 */
export function JobProgress({
  job,
  onPause,
  onCancel,
  actions = [],
  when,
  className,
}: {
  job: JobView;
  onPause?: () => void;
  onCancel?: () => void;
  /** Ways out of a failure or a budget stop ("Reformuler", "Changer de modèle"). */
  actions?: JobAction[];
  /** How long ago it was launched, in words. */
  when?: string | null;
  className?: string;
}) {
  const phase = jobPhase(job.status);
  const active = jobIsActive(job.status);
  const counts = job.total ? `${job.done ?? 0}/${job.total}` : null;
  const known = job.progress != null;
  return (
    <article
      aria-label={`${job.label} : ${JOB_STATUS_LABELS[job.status]}`}
      data-slot="job-progress"
      data-job-id={job.id}
      data-status={job.status}
      className={cn(
        "w-80 rounded-card border bg-panel p-2.5 text-sm",
        phase === "failed" && "border-danger/60 bg-danger-soft/40",
        phase === "budget" && "border-cost/60 bg-cost-soft/40",
        (phase === "waiting" || phase === "running" || phase === "done" || phase === "cancelled") &&
          "border-line",
        className,
      )}
    >
      <div className="flex items-center gap-2.5">
        <JobVisual job={job} />
        <div className="min-w-0 flex-1">
          <p className="truncate font-medium text-ink">{job.label}</p>
          <p
            className={cn(
              "text-xs tabular-nums",
              phase === "failed"
                ? "text-danger"
                : phase === "budget"
                  ? "text-cost"
                  : "text-ink-muted",
            )}
          >
            {JOB_STATUS_LABELS[job.status]}
            {counts && ` · ${counts}`}
            {when && (
              <span data-testid="job-when" className="text-ink-muted">
                {" "}
                · {when}
              </span>
            )}
          </p>
        </div>
        {job.settledUsd != null ? (
          <CostChip state="settled" usd={job.settledUsd} />
        ) : phase === "failed" || phase === "budget" || phase === "cancelled" ? (
          <span data-testid="job-unpaid" className="shrink-0 text-xs text-ink-muted">
            Rien de réglé
          </span>
        ) : job.estimateUsd != null ? (
          <CostChip state="estimate" usd={job.estimateUsd} />
        ) : null}
        {active && (onPause || onCancel) && (
          <span className="flex">
            {onPause && (
              <Button
                variant="ghost"
                size="icon"
                aria-label={`Mettre en pause ${job.label}`}
                onClick={onPause}
              >
                <Pause aria-hidden="true" />
              </Button>
            )}
            {onCancel && (
              <Button
                variant="ghost"
                size="icon"
                aria-label={`Annuler ${job.label}`}
                onClick={onCancel}
              >
                <X aria-hidden="true" />
              </Button>
            )}
          </span>
        )}
      </div>
      {phase === "running" && (
        <div className="mt-2 flex items-center gap-2">
          <div
            role="progressbar"
            aria-label={`Progression de ${job.label}`}
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={known ? Math.round(clampRatio(job.progress!) * 100) : undefined}
            className="relative h-1.5 flex-1 overflow-hidden rounded-full bg-overlay"
          >
            {known ? (
              <div
                className="h-full rounded-full bg-ink transition-[width]"
                style={{ width: `${Math.round(clampRatio(job.progress!) * 100)}%` }}
              />
            ) : (
              <div className="absolute inset-y-0 w-2/5 rounded-full bg-ink motion-safe:animate-indeterminate" />
            )}
          </div>
          {known && (
            <span className="w-10 text-right text-xs text-ink-muted tabular-nums">
              {formatPercent(job.progress!)}
            </span>
          )}
        </div>
      )}
      {phase === "waiting" && (
        <div aria-hidden="true" className="mt-2 h-1.5 rounded-full bg-overlay" />
      )}
      {(phase === "failed" || phase === "budget") && (job.reason || actions.length > 0) && (
        <div className="mt-2 space-y-2">
          {job.reason && (
            <p className={cn("text-xs", phase === "failed" ? "text-danger" : "text-cost")}>
              {job.reason}
            </p>
          )}
          {actions.length > 0 && (
            <div className="flex flex-wrap gap-1.5">
              {actions.map((action) => (
                <Button key={action.label} variant="outline" size="sm" onClick={action.onClick}>
                  {action.label}
                </Button>
              ))}
            </div>
          )}
        </div>
      )}
      {phase === "done" && job.resultHref && (
        <Link
          href={job.resultHref}
          className="mt-1.5 inline-block text-xs text-ink underline underline-offset-2 hover:text-white"
        >
          Voir le résultat
        </Link>
      )}
    </article>
  );
}

function clampRatio(ratio: number): number {
  return Math.min(1, Math.max(0, ratio));
}

function JobVisual({ job }: { job: JobView }) {
  const phase = jobPhase(job.status);
  const box = "flex size-10 shrink-0 items-center justify-center rounded-chip";
  if (phase === "done") {
    return (
      <Thumb
        src={job.thumbnailUrl}
        alt={`Résultat de ${job.label}`}
        seed={job.id}
        className="size-10 text-xs"
      />
    );
  }
  if (phase === "failed") {
    return (
      <span className={cn(box, "bg-danger-soft text-danger")}>
        <CircleAlert aria-hidden="true" className="size-5" />
      </span>
    );
  }
  if (phase === "cancelled") {
    return (
      <span className={cn(box, "bg-overlay text-ink-muted")}>
        <Ban aria-hidden="true" className="size-5" />
      </span>
    );
  }
  if (phase === "budget") {
    return (
      <span className={cn(box, "bg-cost-soft text-cost")}>
        <Wallet aria-hidden="true" className="size-5" />
      </span>
    );
  }
  // Skeleton while waiting; a softly pulsing one while running.
  return (
    <span
      aria-hidden="true"
      className={cn(box, "bg-overlay", phase === "running" && "motion-safe:animate-pulse")}
    />
  );
}
