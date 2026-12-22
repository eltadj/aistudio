"use client";

import { ArrowRight, Check, Sparkles } from "lucide-react";
import { Fragment, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { journeyPhases, phaseIndex, railEntry } from "@/lib/journey";
import { cn } from "@/lib/utils";
import { useNextSlot } from "./next-slot";

/**
 * The phases of the journey (docs/plan.md 17.7, S5; ST-21): four or five names, those already
 * done with a check. Every one is clickable: the journey is not linear.
 */
export function JourneyPhases({
  step,
  kind = "character",
  reached,
  onStep,
}: {
  step: number;
  /** The exploration's kind: a place has no voice phase (ST-20). */
  kind?: string;
  /** The furthest step recorded: phases before its own are marked done. */
  reached: number;
  onStep: (step: number) => void;
}) {
  const phases = journeyPhases(kind);
  const at = phaseIndex(step, kind);
  const far = phaseIndex(Math.max(reached, step), kind);
  return (
    <nav aria-label="Étapes du parcours" data-testid="journey-phases">
      <ol className="flex flex-wrap items-center gap-1">
        {phases.map((phase, i) => {
          const active = i === at;
          const done = !active && i < far;
          return (
            <Fragment key={phase.key}>
              {i > 0 && <li aria-hidden="true" className="h-px w-4 shrink-0 bg-line-strong" />}
              <li>
                <button
                  type="button"
                  data-phase={phase.key}
                  data-state={active ? "current" : done ? "done" : "todo"}
                  aria-current={active ? "step" : undefined}
                  onClick={() => onStep(phase.entries[0]!.step)}
                  className={cn(
                    "flex h-9 items-center gap-2 rounded-chip px-2 text-sm hover:bg-raised",
                    active ? "font-semibold text-ink" : "text-ink-muted hover:text-ink",
                  )}
                >
                  <span
                    aria-hidden="true"
                    className={cn(
                      "flex size-5 items-center justify-center rounded-full text-xs tabular-nums",
                      active
                        ? "bg-ink font-bold text-canvas"
                        : done
                          ? "bg-approved-soft text-approved"
                          : "ring-1 ring-line-strong ring-inset",
                    )}
                  >
                    {done ? <Check className="size-3" strokeWidth={3} /> : i + 1}
                  </span>
                  {phase.label}
                  {done && <span className="sr-only"> (fait)</span>}
                </button>
              </li>
            </Fragment>
          );
        })}
      </ol>
    </nav>
  );
}

/** The views of the current phase, and the controls of the one shown; nothing when the phase
 * has a single view and no control. */
export function JourneyViews({
  step,
  kind = "character",
  onStep,
  children,
}: {
  step: number;
  kind?: string;
  onStep: (step: number) => void;
  /** Controls of the view shown, at the end of the line. */
  children?: ReactNode;
}) {
  const current = railEntry(step, kind);
  const views = journeyPhases(kind)[phaseIndex(step, kind)]!.entries;
  return (
    <div
      data-testid="journey-rail"
      className={cn(
        "flex flex-wrap items-center justify-between gap-3",
        views.length === 1 && !children && "sr-only",
      )}
    >
      <ul className="flex rounded-chip bg-panel p-0.5">
        {views.map((entry) => (
          <li key={entry.key}>
            <button
              type="button"
              data-key={entry.key}
              data-step={entry.step}
              aria-current={entry.key === current.key ? "step" : undefined}
              onClick={() => onStep(entry.step)}
              className={cn(
                "h-8 rounded-[calc(var(--radius-chip)-2px)] px-3 text-sm",
                entry.key === current.key
                  ? "bg-overlay font-medium text-ink"
                  : "text-ink-muted hover:text-ink",
              )}
            >
              {entry.label}
            </button>
          </li>
        ))}
      </ul>
      {children}
    </div>
  );
}

/** What the next bar says and does; see `NextBar`. */
export interface NextAction {
  /** What is done: « 7 images validées sur 12 ». */
  done: string;
  /** What remains, or what the action will do. */
  left: string;
  /** What Claude offers at this step. */
  claude?: string;
  /** The one thing to do next; none at the end of the journey. */
  action?: {
    label: string;
    /** What it says when the step has something to do first: « Passer sans fiche ». */
    skipLabel?: string;
    /** Something else on the screen comes first (a question to answer). */
    quiet?: boolean;
    onClick: () => void;
    disabled?: boolean;
    testId?: string;
    /** The step it opens, when it only moves on. */
    step?: number;
  };
}

/**
 * The bar at the foot of every step (ST-21, audit #1 and #4): what is done, what remains, and
 * the one next action. It is always there, so the journey never leaves a person looking for a
 * button. When the step has something to do first (a paid launch, an approval), that action is
 * the main button, through `NextSlot`, and moving on steps back beside it (ST-23).
 */
export function NextBar({ next, children }: { next: NextAction; children?: ReactNode }) {
  const slot = useNextSlot();
  const later = Boolean(next.action && (slot?.claimed || next.action.quiet));
  return (
    <footer
      data-testid="next-bar"
      className="flex min-h-17 shrink-0 flex-wrap items-center gap-x-5 gap-y-2 border-t border-line bg-panel px-6 py-3"
    >
      <div className="min-w-0 flex-1" aria-live="polite">
        <p className="text-sm font-semibold" data-testid="next-done">
          {next.done}
        </p>
        <p className="text-sm text-ink-muted" data-testid="next-left">
          {next.left}
        </p>
        {next.claude && (
          <p
            className="mt-0.5 flex items-center gap-1 text-xs text-claude-ink"
            data-testid="next-claude"
          >
            <Sparkles aria-hidden="true" className="size-3 shrink-0" />
            {next.claude}
          </p>
        )}
      </div>
      {children}
      {next.action && !later && !next.action.disabled && (
        <span className="text-xs text-ink-muted" data-testid="next-cost">
          Gratuit
        </span>
      )}
      {next.action && (
        <Button
          size="lg"
          variant={later ? "ghost" : undefined}
          data-testid={next.action.testId ?? "journey-next"}
          data-step={next.action.step}
          disabled={next.action.disabled}
          onClick={next.action.onClick}
        >
          {(later && next.action.skipLabel) || next.action.label}
          {!later && <ArrowRight aria-hidden="true" />}
        </Button>
      )}
      <div ref={slot?.setNode} data-testid="next-slot" className="flex items-center empty:hidden" />
    </footer>
  );
}
