"use client";

import { ArrowRight, Check } from "lucide-react";
import { Button } from "@/components/ui/button";
import { journeyRail, nextEntry, railEntry } from "@/lib/journey";
import { cn } from "@/lib/utils";

/**
 * The step rail of the journey (docs/plan.md 17.7, S5): every entry is clickable, the
 * journey is not linear. Entries whose ticket has not landed show, disabled, with when they
 * arrive. Entries before the current one carry a check.
 */
export function JourneyRail({
  step,
  kind = "character",
  reached,
  onStep,
}: {
  step: number;
  /** The exploration's kind: a place has no voice step (ST-20). */
  kind?: string;
  /** The furthest step recorded: entries up to it are marked done. */
  reached: number;
  onStep: (step: number) => void;
}) {
  const current = railEntry(step, kind);
  return (
    <nav aria-label="Étapes du parcours" data-testid="journey-rail">
      <ol className="flex flex-wrap items-center gap-1">
        {journeyRail(kind).map((entry, i) => {
          const active = entry.key === current.key;
          const done = !active && entry.available && entry.last < Math.max(reached, step);
          return (
            <li key={entry.key} className="flex items-center gap-1">
              {i > 0 && (
                <span aria-hidden="true" className="text-ink-muted">
                  ·
                </span>
              )}
              <button
                type="button"
                disabled={!entry.available}
                aria-current={active ? "step" : undefined}
                data-step={entry.step}
                data-key={entry.key}
                title={
                  entry.available
                    ? `Étape ${entry.step}${entry.last > entry.step ? ` à ${entry.last}` : ""}`
                    : "Disponible prochainement"
                }
                onClick={() => onStep(entry.step)}
                className={cn(
                  "inline-flex h-7 items-center gap-1 rounded-chip border px-2 text-xs transition-colors",
                  active
                    ? "border-line-strong bg-overlay font-medium text-ink"
                    : "border-transparent text-ink-muted hover:bg-raised hover:text-ink",
                  !entry.available && "cursor-not-allowed opacity-50 hover:bg-transparent",
                )}
              >
                {done && <Check aria-hidden="true" className="size-3 text-approved" />}
                <span className="tabular-nums">{entry.step}</span>
                {entry.label}
              </button>
            </li>
          );
        })}
      </ol>
    </nav>
  );
}

/** « Étape suivante » under every step (ST-20): the journey always says what comes next. */
export function JourneyNext({
  step,
  kind = "character",
  onStep,
}: {
  step: number;
  kind?: string;
  onStep: (step: number) => void;
}) {
  const next = nextEntry(step, kind);
  if (!next) return null;
  return (
    <div className="flex justify-end border-t border-line pt-3">
      <Button
        variant="ghost"
        size="sm"
        data-testid="journey-next"
        data-step={next.step}
        onClick={() => onStep(next.step)}
      >
        Étape suivante : {next.step} · {next.label}
        <ArrowRight aria-hidden="true" />
      </Button>
    </div>
  );
}
