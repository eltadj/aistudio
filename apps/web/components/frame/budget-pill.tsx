"use client";

import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { formatUsd, formatUsdShort } from "@/lib/format";
import { capLevel } from "@/lib/frame";
import { useBudget } from "@/lib/queries";
import { cn } from "@/lib/utils";

interface Cap {
  cap_usd: number;
  spent_usd: number;
  reserved_usd: number;
  remaining_usd: number;
}

const used = (cap: Cap) => cap.spent_usd + cap.reserved_usd;

const LEVEL = {
  ok: "text-ink",
  warn: "text-cost",
  full: "text-danger",
} as const;

/** Today's budget, always visible (docs/plan.md 17.1 and 17.3); a click details it. */
export function BudgetPill() {
  const budget = useBudget();
  if (!budget.data) {
    return (
      <span
        data-testid="budget-pill"
        aria-busy={budget.isPending || undefined}
        className="h-8 w-40 rounded-chip border border-line bg-raised"
      >
        <span className="sr-only">
          {budget.isError ? "Budget indisponible" : "Chargement du budget"}
        </span>
      </span>
    );
  }
  const { lab, daily, episode } = budget.data;
  return (
    <Popover>
      <PopoverTrigger
        data-testid="budget-pill"
        className="flex h-8 items-center gap-2 rounded-chip border border-line bg-raised px-2.5 text-xs whitespace-nowrap tabular-nums hover:border-line-strong"
      >
        <span className="sr-only">Budget du jour : </span>
        <CapText label="Lab" cap={lab} />
        <span aria-hidden="true" className="text-ink-faint">
          ·
        </span>
        <CapText label="Jour" cap={daily} />
      </PopoverTrigger>
      <PopoverContent aria-label="Détail du budget">
        <p className="mb-2 font-medium">Budget du jour</p>
        <dl className="space-y-3">
          <CapDetail label="Creative Lab" cap={lab} />
          <CapDetail label="Toutes dépenses" cap={daily} />
          {episode && <CapDetail label="Épisode" cap={episode} />}
        </dl>
        <p className="mt-3 text-xs text-ink-muted">
          Au-delà de {formatUsd(budget.data.confirm_above_usd)}, une action payante demande une
          confirmation.
        </p>
      </PopoverContent>
    </Popover>
  );
}

function CapText({ label, cap }: { label: string; cap: Cap }) {
  const level = capLevel(used(cap), cap.cap_usd);
  return (
    <span data-level={level} className={LEVEL[level]}>
      <span className="text-ink-muted">{label} </span>
      {formatUsd(used(cap)).replace(/\u202f\$$/, "")}/{formatUsdShort(cap.cap_usd)}
    </span>
  );
}

function CapDetail({ label, cap }: { label: string; cap: Cap }) {
  const level = capLevel(used(cap), cap.cap_usd);
  const ratio = cap.cap_usd > 0 ? Math.min(1, used(cap) / cap.cap_usd) : 1;
  return (
    <div>
      <dt className="flex justify-between text-xs">
        <span className="text-ink-muted">{label}</span>
        <span className={cn("tabular-nums", LEVEL[level])}>
          {formatUsd(used(cap))} / {formatUsdShort(cap.cap_usd)}
        </span>
      </dt>
      <dd className="mt-1 space-y-1">
        <div className="h-1.5 overflow-hidden rounded-full bg-overlay">
          <div
            className={cn(
              "h-full rounded-full",
              level === "ok" ? "bg-ink" : level === "warn" ? "bg-cost" : "bg-danger",
            )}
            style={{ width: `${Math.round(ratio * 100)}%` }}
          />
        </div>
        <p className="text-xs text-ink-muted tabular-nums">
          Réglé {formatUsd(cap.spent_usd)} · réservé {formatUsd(cap.reserved_usd)} · reste{" "}
          {formatUsd(cap.remaining_usd)}
        </p>
      </dd>
    </div>
  );
}
