import { cn } from "@/lib/utils";

export type StreamState = "connecting" | "open" | "closed";

const STATES: Record<StreamState, { label: string; title: string; dot: string }> = {
  open: {
    label: "En direct",
    title: "Les mises à jour arrivent en direct",
    dot: "bg-approved",
  },
  connecting: {
    label: "Connexion…",
    title: "Connexion au flux des mises à jour…",
    dot: "bg-ink-faint motion-safe:animate-pulse",
  },
  closed: {
    label: "Hors ligne",
    title: "Le flux des mises à jour est coupé : rechargez la page",
    dot: "bg-danger",
  },
};

/** State of the live updates stream (docs/plan.md 17.13), shown in the jobs drawer. */
export function StreamStatus({ state, className }: { state: StreamState; className?: string }) {
  const { label, title, dot } = STATES[state];
  return (
    <span
      data-testid="stream-status"
      data-state={state}
      title={title}
      className={cn("inline-flex items-center gap-1.5 text-xs text-ink-muted", className)}
    >
      <span aria-hidden="true" className={cn("size-2 rounded-full", dot)} />
      {label}
    </span>
  );
}
