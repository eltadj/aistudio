"use client";

import { Pause, Play, X } from "lucide-react";
import Link from "next/link";
import { AmendButton } from "@/components/lab/autopilot/run-bar";
import { Button } from "@/components/ui/button";
import { type AutopilotRun, STEP_LABELS, currentStep } from "@/lib/autopilot";
import { useWorkflow, useWorkflowSignal } from "@/lib/autopilot-queries";
import { formatUsd } from "@/lib/format";
import type { JobSet } from "@/lib/jobs";

/**
 * What runs several jobs in a row, in « Activité » (docs/plan.md 17.10, Interruptions; L2-09):
 * one card pauses, resumes, amends or cancels all of them.
 */
export function ControlCard({
  title,
  detail,
  href,
  paused,
  pending,
  canAmend,
  instruction,
  cancelLabel,
  error,
  onPause,
  onAmend,
  onCancel,
}: {
  title: string;
  detail: string;
  href?: string | null;
  paused: boolean;
  pending: boolean;
  canAmend: boolean;
  instruction?: string;
  cancelLabel: string;
  error?: string | null;
  onPause: (paused: boolean) => void;
  onAmend: (instruction: string) => void;
  onCancel: () => void;
}) {
  return (
    <article
      aria-label={title}
      data-testid="job-control"
      data-paused={paused}
      className="w-72 shrink-0 self-start rounded-card border border-claude/50 bg-panel p-2.5 text-sm"
    >
      <p className="truncate font-medium">
        {href ? (
          <Link href={href} className="underline-offset-2 hover:underline">
            {title}
          </Link>
        ) : (
          title
        )}
      </p>
      <p className="truncate text-xs text-ink-muted tabular-nums" aria-live="polite">
        {paused ? "En pause · " : ""}
        {detail}
      </p>
      {error && (
        <p role="alert" className="mt-1 text-xs text-danger">
          {error}
        </p>
      )}
      <div className="mt-2 flex items-center gap-1">
        <Button
          variant="outline"
          size="sm"
          disabled={pending}
          onClick={() => onPause(!paused)}
          data-testid="job-control-pause"
        >
          {paused ? <Play aria-hidden="true" /> : <Pause aria-hidden="true" />}
          {paused ? "Reprendre" : "Pause"}
        </Button>
        {canAmend && (
          <AmendButton compact current={instruction} pending={pending} onAmend={onAmend} />
        )}
        <Button
          variant="ghost"
          size="icon"
          className="ml-auto"
          aria-label={cancelLabel}
          title={cancelLabel}
          disabled={pending}
          onClick={onCancel}
        >
          <X aria-hidden="true" />
        </Button>
      </div>
    </article>
  );
}

export function SetControl({ set }: { set: JobSet }) {
  const state = useWorkflow(set.workflowId).data;
  const signal = useWorkflowSignal();
  const { workflowId } = set;
  return (
    <ControlCard
      title={`Série : ${set.label}`}
      detail={`${set.done} sur ${set.total}`}
      paused={state?.paused ?? false}
      pending={signal.isPending}
      canAmend={state?.signals.includes("amend") ?? false}
      cancelLabel="Annuler ce qui n’est pas parti"
      error={signal.error?.message ?? null}
      onPause={(paused) => signal.mutate({ workflowId, signal: paused ? "pause" : "resume" })}
      onAmend={(instruction) => signal.mutate({ workflowId, signal: "amend", instruction })}
      onCancel={() => signal.mutate({ workflowId, signal: "cancel" })}
    />
  );
}

export function RunControl({ run, href }: { run: AutopilotRun; href: string | null }) {
  const signal = useWorkflowSignal();
  const workflowId = run.workflow_id;
  const step = currentStep(run);
  return (
    <ControlCard
      title={`Autopilot : ${run.exploration_title}`}
      detail={`${step ? `${STEP_LABELS[step]} · ` : ""}${formatUsd(run.budget.spent_usd)} sur ${formatUsd(run.budget.cap_usd)}`}
      href={href}
      paused={run.status === "paused"}
      pending={signal.isPending}
      canAmend
      instruction={run.instruction}
      cancelLabel="Arrêter l’Autopilot"
      error={signal.error?.message ?? null}
      onPause={(paused) => signal.mutate({ workflowId, signal: paused ? "pause" : "resume" })}
      onAmend={(instruction) => signal.mutate({ workflowId, signal: "amend", instruction })}
      onCancel={() => signal.mutate({ workflowId, signal: "cancel" })}
    />
  );
}
