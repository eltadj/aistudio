"use client";

import { ShieldCheck, Sparkles } from "lucide-react";
import { type ReactNode, useId, useState } from "react";
import { CostChip } from "@/components/studio/cost-chip";
import { Button } from "@/components/ui/button";
import {
  type AutopilotEstimate,
  type AutopilotStepKey,
  type Envelope,
  STEP_LABELS,
  envelopeBlocked,
  parseBudget,
  pickedCost,
} from "@/lib/autopilot";
import { formatPercent, formatUsd } from "@/lib/format";
import { cn } from "@/lib/utils";

const FIELD =
  "h-9 rounded-chip border border-line bg-raised px-2 text-sm text-ink tabular-nums focus-visible:border-line-strong";

/**
 * « Avant de démarrer » (docs/plan.md 17.10; L2-09): what the Autopilot may do in this journey,
 * the most it may spend and when it stops. What always stays the person's is said before the
 * start: validating the references, choosing the official one, entering the canon.
 */
export function EnvelopeBox({
  estimate,
  error,
  described,
  starting,
  imageModel,
  onStart,
  onLeave,
}: {
  estimate: AutopilotEstimate | undefined;
  /** Why the estimate or the start failed, in words. */
  error: string | null;
  /** The journey has a description or an image to start from. */
  described: boolean;
  starting: boolean;
  /** What makes the images, changed here too (`ImageModelButton`). */
  imageModel?: ReactNode;
  onStart: (envelope: Envelope) => void;
  /** « Continuer moi-même » : back to Copilot. */
  onLeave: () => void;
}) {
  const id = useId();
  const [skipped, setSkipped] = useState<ReadonlySet<AutopilotStepKey>>(new Set());
  const [budgetText, setBudgetText] = useState<string | null>(null);
  const [chooseMyself, setChooseMyself] = useState(false);
  const [onDoubt, setOnDoubt] = useState(true);

  const todo = estimate?.steps.filter((s) => s.needed) ?? [];
  const picked = new Set(todo.map((s) => s.key).filter((k) => !skipped.has(k)));
  const cost = estimate ? pickedCost(estimate, picked) : null;
  const budgetShown = budgetText ?? (estimate ? String(estimate.suggested_budget_usd) : "");
  const budget = parseBudget(budgetShown.replace(/[^\d.,]/g, ""));
  const reason = !described
    ? "Décrivez d’abord ce que vous voulez créer."
    : estimate && cost
      ? envelopeBlocked({
          budget,
          needed: cost.usd,
          stopAt: estimate.stop_at,
          picked: picked.size,
        })
      : null;
  const toggle = (key: AutopilotStepKey) =>
    setSkipped((s) => {
      const next = new Set(s);
      if (!next.delete(key)) next.add(key);
      return next;
    });

  return (
    <section
      aria-label="Avant de démarrer l’Autopilot"
      data-testid="autopilot-envelope"
      className="shrink-0 border-t border-claude/40 bg-panel px-6 py-4"
    >
      <div className="flex flex-wrap items-start justify-between gap-x-8 gap-y-4">
        <div className="max-w-md min-w-64 flex-1">
          <h2 className="flex items-center gap-2 text-sm font-semibold">
            <Sparkles aria-hidden="true" className="size-4 text-claude-ink" />
            L’Autopilot avance à votre place
          </h2>
          <p className="mt-1 text-sm text-ink-muted">
            Il enchaîne les étapes cochées, sans dépasser le budget, et s’arrête dès qu’il a besoin
            de vous.
          </p>
          <p className="mt-2 flex items-start gap-1.5 text-xs text-ink-muted">
            <ShieldCheck aria-hidden="true" className="mt-0.5 size-3.5 shrink-0" />
            Vous seul validez les références, choisissez l’image officielle et faites entrer au
            canon.
          </p>
        </div>

        <fieldset className="min-w-56">
          <legend className="text-xs font-medium text-ink-muted">Étapes</legend>
          <ul className="mt-1.5 flex flex-col gap-1">
            {(estimate?.steps ?? []).map((step) => (
              <li key={step.key}>
                <label
                  className={cn(
                    "flex h-7 items-center gap-2 text-sm",
                    step.needed ? "cursor-pointer" : "text-ink-muted",
                  )}
                >
                  <input
                    type="checkbox"
                    className="size-4 accent-claude"
                    checked={step.needed ? picked.has(step.key) : true}
                    disabled={!step.needed}
                    onChange={() => toggle(step.key)}
                  />
                  <span className="flex-1">{STEP_LABELS[step.key]}</span>
                  {step.needed ? (
                    <CostChip state="estimate" usd={step.usd} />
                  ) : (
                    <span className="text-xs">Déjà faite</span>
                  )}
                </label>
              </li>
            ))}
            {!estimate && !error && described && (
              <li aria-busy="true" className="h-24 w-56 animate-pulse rounded-card bg-raised">
                <span className="sr-only">Estimation en cours</span>
              </li>
            )}
          </ul>
        </fieldset>

        <fieldset className="min-w-64">
          <legend className="text-xs font-medium text-ink-muted">Limites et modèle</legend>
          <div className="mt-1.5 flex flex-col gap-2">
            <label htmlFor={`${id}-budget`} className="flex items-center gap-2 text-sm">
              Budget maximum
              <input
                id={`${id}-budget`}
                inputMode="decimal"
                className={cn(FIELD, "w-20 text-right")}
                value={budgetShown.replace(".", ",")}
                onChange={(e) => setBudgetText(e.target.value)}
              />
              $
            </label>
            {estimate && budget !== null && (
              <p className="text-xs text-ink-muted" data-testid="envelope-stop-at">
                Il s’arrête à {formatPercent(estimate.stop_at)} :{" "}
                {formatUsd(budget * estimate.stop_at)}.
              </p>
            )}
            <label className="flex cursor-pointer items-center gap-2 text-sm">
              <input
                type="checkbox"
                className="size-4 accent-claude"
                checked={onDoubt}
                onChange={(e) => setOnDoubt(e.target.checked)}
              />
              S’arrêter si une image est douteuse
            </label>
            {imageModel}
            {picked.has("concepts") && (
              <label className="flex cursor-pointer items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  className="size-4 accent-claude"
                  checked={chooseMyself}
                  onChange={(e) => setChooseMyself(e.target.checked)}
                />
                Me laisser choisir le concept
              </label>
            )}
          </div>
        </fieldset>
      </div>

      <div className="mt-3 flex flex-wrap items-center justify-end gap-3">
        <p
          className={cn("flex-1 text-sm", error ? "text-danger" : "text-ink-muted")}
          role={error ? "alert" : undefined}
          data-testid="envelope-reason"
        >
          {error ?? reason}
        </p>
        <Button variant="ghost" onClick={onLeave}>
          Continuer moi-même
        </Button>
        {cost && <CostChip state="estimate" usd={cost.usd} />}
        <Button
          size="lg"
          data-testid="autopilot-start"
          disabled={starting || !estimate || !described || budget === null || picked.size === 0}
          onClick={() =>
            estimate &&
            budget !== null &&
            onStart({
              budget_usd: budget,
              max_steps: estimate.max_steps,
              // Steps already done are kept: the run checks them and goes on.
              steps: estimate.steps.map((s) => s.key).filter((k) => !skipped.has(k)),
              stop_on: [
                ...(chooseMyself && picked.has("concepts") ? (["concept"] as const) : []),
                ...(onDoubt ? (["doubt"] as const) : []),
              ],
            })
          }
        >
          {starting ? "Démarrage…" : "Démarrer l’Autopilot"}
        </Button>
      </div>
    </section>
  );
}
