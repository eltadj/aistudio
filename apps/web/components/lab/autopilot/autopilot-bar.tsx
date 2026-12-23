"use client";

import { type ReactNode, useEffect, useRef } from "react";
import { STEP_VIEWS, currentStep, isConducting } from "@/lib/autopilot";
import {
  useAutopilot,
  useAutopilotEstimate,
  useContinueAutopilot,
  useStartAutopilot,
  useWorkflowSignal,
} from "@/lib/autopilot-queries";
import { ImageModelButton } from "@/components/lab/image-model";
import { EnvelopeBox } from "./envelope-box";
import { RunBar } from "./run-bar";

/**
 * The Autopilot of an exploration, from its envelope to its last stop. `view` is the step on
 * screen; the screen follows the work as long as the person looks at the step it does.
 */
export function AutopilotBar({
  explorationId,
  described,
  view,
  onStep,
  onLeave,
  children,
}: {
  explorationId: string;
  described: boolean;
  view: number;
  onStep: (step: number) => void;
  /** Back to Copilot: the run, if any, ends and what it made stays. */
  onLeave: () => void;
  /** What the step on screen adds to its bar (« Comparer »). */
  children?: ReactNode;
}) {
  const current = useAutopilot(explorationId);
  const run = current.data ?? null;
  // A run taken back is over: the envelope of the next one shows.
  const shown = run && run.status !== "cancelled" ? run : null;
  const estimate = useAutopilotEstimate(explorationId, current.isSuccess && !shown && described);
  const start = useStartAutopilot(explorationId);
  const resume = useContinueAutopilot();
  const signal = useWorkflowSignal();

  const working = shown && isConducting(shown) ? currentStep(shown) : null;
  const before = useRef(working);
  useEffect(() => {
    const last = before.current;
    before.current = working;
    if (working === null || working === last) return;
    const from = last === null ? null : STEP_VIEWS[last];
    // Phases of several screens (concepts, comparison) count as the step's.
    if (from === null || view === from || view === from + 1) onStep(STEP_VIEWS[working]);
  }, [working, view, onStep]);

  if (current.isPending) return null;
  if (!shown) {
    const failed = start.error ?? estimate.error;
    return (
      <EnvelopeBox
        imageModel={<ImageModelButton />}
        estimate={estimate.data}
        error={failed ? failed.message : null}
        described={described}
        starting={start.isPending}
        onStart={(envelope) => start.mutate(envelope)}
        onLeave={onLeave}
      />
    );
  }
  const failed = resume.error ?? signal.error;
  const workflowId = shown.workflow_id;
  return (
    <RunBar
      run={shown}
      view={view}
      pending={resume.isPending || signal.isPending}
      error={failed ? failed.message : null}
      onStep={onStep}
      onPause={(paused) => signal.mutate({ workflowId, signal: paused ? "pause" : "resume" })}
      onAmend={(instruction) => signal.mutate({ workflowId, signal: "amend", instruction })}
      onContinue={(body) => resume.mutate({ runId: shown.id, ...body })}
      onTakeBack={onLeave}
    >
      {children}
    </RunBar>
  );
}
