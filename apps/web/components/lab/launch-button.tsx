"use client";

import { Sparkles } from "lucide-react";
import { CostChip } from "@/components/studio/cost-chip";
import { Button } from "@/components/ui/button";
import { NextButton } from "./journey/next-slot";
import { formatUsd } from "@/lib/format";
import type { Estimate as GenerationEstimate } from "@/lib/lab";

/** What a paid button reads from an estimate (generation, Claude action or sheet). */
export type Estimate = Pick<
  GenerationEstimate,
  "estimated_usd" | "blocking" | "requires_confirmation"
>;

const CAP_NAMES: Record<NonNullable<Estimate["blocking"]>, string> = {
  lab: "du Lab",
  daily: "du jour",
  episode: "de l’épisode",
};

/** Why a launch cannot happen with this estimate, else null. */
export function blockedReason(estimate: Estimate | undefined): string | null {
  if (!estimate?.blocking) return null;
  return `Plafond ${CAP_NAMES[estimate.blocking]} atteint : cette génération ne peut pas partir.`;
}

/**
 * A paid button (docs/plan.md 17.4, rule 12): the estimate before launch, and above
 * `confirm_above_usd` an explicit confirmation of that amount. A cap the cost would overshoot
 * disables it and says which.
 */
export function LaunchButton({
  label,
  estimate,
  estimating,
  disabledReason,
  launching,
  confirming,
  onRequest,
  onConfirm,
  onCancel,
  testId,
  quiet = false,
  free = false,
}: {
  label: string;
  estimate: Estimate | undefined;
  estimating: boolean;
  /** Why nothing can be launched yet (empty prompt, blocking problem…); null when ready. */
  disabledReason: string | null;
  launching: boolean;
  /** The confirmation of the amount is asked. */
  confirming: boolean;
  onRequest: () => void;
  onConfirm: (usd: number) => void;
  onCancel: () => void;
  testId?: string;
  /** Not the main action of the screen: an outlined button. */
  quiet?: boolean;
  /** No provider is called: it says so rather than « ≈ 0,00 $ » (ST-24). */
  free?: boolean;
}) {
  const blocked = blockedReason(estimate);
  const reason = disabledReason ?? blocked;
  const ready = !reason && Boolean(estimate) && !estimating && !launching;
  if (confirming && estimate) {
    return (
      <div
        role="alertdialog"
        aria-label="Confirmer la dépense"
        className="flex items-center gap-2 rounded-chip border border-cost/50 bg-cost-soft px-2 py-1"
        data-testid={testId ? `${testId}-confirm` : undefined}
      >
        <span className="text-xs text-cost">
          Dépenser jusqu’à {formatUsd(estimate.estimated_usd)} ?
        </span>
        <Button size="sm" onClick={() => onConfirm(estimate.estimated_usd)} disabled={launching}>
          Confirmer
        </Button>
        <Button size="sm" variant="ghost" onClick={onCancel}>
          Annuler
        </Button>
      </div>
    );
  }
  return (
    <div className="flex flex-col items-end gap-1">
      <div className="flex items-center gap-2">
        <span data-testid={testId ? `${testId}-cost` : undefined}>
          {free ? (
            <span className="text-xs text-ink-muted">Gratuit</span>
          ) : (
            <CostChip
              usd={estimate?.estimated_usd}
              state={estimating || !estimate ? "pending" : "estimate"}
            />
          )}
        </span>
        <NextButton
          variant={quiet ? "outline" : undefined}
          onClick={onRequest}
          disabled={!ready}
          title={reason ?? undefined}
          data-testid={testId}
          aria-describedby={reason && testId ? `${testId}-why` : undefined}
        >
          <Sparkles aria-hidden="true" />
          {launching ? "Lancement…" : label}
        </NextButton>
      </div>
      {reason && (
        <span id={testId ? `${testId}-why` : undefined} className="text-[0.6875rem] text-ink-muted">
          {reason}
        </span>
      )}
    </div>
  );
}
