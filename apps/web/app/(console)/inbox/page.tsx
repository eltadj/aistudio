import Link from "next/link";
import { InboxReferences } from "@/components/capsule/inbox-references";
import { cn } from "@/lib/utils";

const TABS: Record<string, { label: string; milestone: string | null }> = {
  references: { label: "Références", milestone: null },
  canon: { label: "Canon", milestone: "L1-10 puis M7-01" },
  takes: { label: "Prises", milestone: "M7-01" },
  gates: { label: "Portes", milestone: "M7-01" },
  autopilot: { label: "Arrêts Autopilot", milestone: "M7-01" },
};

/** S16 Validation (docs/plan.md 17.5): one queue, keyboard first; the tab is `?tab=`. The
 * references arrive first (L1-08), the other queues with M7-01. */
export default async function InboxPage({
  searchParams,
}: {
  searchParams: Promise<{ tab?: string }>;
}) {
  const { tab } = await searchParams;
  const current = tab && tab in TABS ? tab : "references";
  const milestone = TABS[current]!.milestone;
  return (
    <div className="space-y-4 p-8">
      <h1 className="text-2xl font-semibold">Validation</h1>
      <nav aria-label="Files de validation" className="flex flex-wrap gap-1">
        {Object.entries(TABS).map(([id, t]) => (
          <Link
            key={id}
            href={id === "references" ? "/inbox" : `/inbox?tab=${id}`}
            aria-current={id === current ? "page" : undefined}
            className={cn(
              "inline-flex h-8 items-center rounded-chip border px-3 text-sm transition-colors",
              id === current
                ? "border-line-strong bg-overlay text-ink"
                : "border-transparent text-ink-muted hover:bg-raised hover:text-ink",
            )}
          >
            {t.label}
          </Link>
        ))}
      </nav>
      <div data-testid="inbox-tab" data-tab={current}>
        {milestone === null ? (
          <InboxReferences />
        ) : (
          <p className="text-sm text-ink-muted">
            La file « {TABS[current]!.label} » arrive avec {milestone}.
          </p>
        )}
      </div>
    </div>
  );
}
