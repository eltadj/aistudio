"use client";

import { CostChip } from "@/components/studio/cost-chip";
import type { AutopilotRun } from "@/lib/autopilot";
import { useAutopilotRun } from "@/lib/autopilot-queries";
import type { ChatCard } from "@/lib/chat";

/** Where a stop stands now: the message is of the moment, the run may have gone on since. */
export function stopState(run: AutopilotRun, reason: string): string {
  if (run.status === "stopped" && run.stop?.reason === reason)
    return run.ready ? "Vous pouvez continuer" : "Vous attend";
  if (run.status === "completed") return "Terminé";
  if (run.status === "cancelled") return "Vous avez repris la main";
  return "Reparti depuis";
}

export function AutopilotCardBody({ run, reason }: { run: AutopilotRun; reason: string }) {
  return (
    <section
      aria-label="Arrêt de l’Autopilot"
      data-testid="chat-card"
      data-kind="autopilot"
      data-status={run.status}
      className="flex flex-wrap items-center gap-2 rounded-card border border-line bg-canvas p-2 text-sm"
    >
      <span className="min-w-0 flex-1 truncate font-medium">{run.exploration_title}</span>
      <span className="text-xs text-ink-muted">{stopState(run, reason)}</span>
      <CostChip state="settled" usd={run.budget.spent_usd} />
    </section>
  );
}

/** A stop of the Autopilot in the conversation of its exploration (docs/plan.md 17.10). */
export function AutopilotCardView({ card }: { card: Extract<ChatCard, { kind: "autopilot" }> }) {
  const run = useAutopilotRun(card.run_id).data;
  return run ? <AutopilotCardBody run={run} reason={card.reason} /> : null;
}
