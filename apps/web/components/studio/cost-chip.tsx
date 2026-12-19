import { EqualApproximately } from "lucide-react";
import { formatUsd } from "@/lib/format";
import { cn } from "@/lib/utils";

export type CostState = "estimate" | "pending" | "settled";

/**
 * Cost chip (docs/plan.md 17.4): amber "≈ 0,16 $" before spending, neutral "0,16 $" once
 * settled. `pending` is an estimate still being computed. The "≈" is an icon: the embedded
 * font has no glyph for it, and a fallback font would change from one machine to the next.
 */
export function CostChip({
  usd,
  state,
  className,
}: {
  usd?: number | null;
  state: CostState;
  className?: string;
}) {
  const before = state !== "settled";
  const amount = usd == null ? null : formatUsd(usd);
  if (state === "settled" && amount == null) throw new Error("a settled cost needs an amount");
  return (
    <span
      data-slot="cost-chip"
      data-state={state}
      aria-busy={state === "pending" || undefined}
      title={before ? "Estimation avant lancement" : "Montant réglé"}
      className={cn(
        "inline-flex h-5 shrink-0 items-center gap-0.5 rounded-chip border px-1.5 text-xs leading-none font-medium tabular-nums",
        before ? "border-cost/40 bg-cost-soft text-cost" : "border-line bg-raised text-ink",
        className,
      )}
    >
      {before && (
        <>
          <EqualApproximately aria-hidden="true" className="size-3" strokeWidth={2.5} />
          <span className="sr-only">environ </span>
        </>
      )}
      {state === "pending" || amount == null ? (
        <>
          <span aria-hidden="true" className="h-2 w-7 rounded-sm bg-cost/30" />
          <span className="sr-only">estimation en cours</span>
        </>
      ) : (
        amount
      )}
    </span>
  );
}
