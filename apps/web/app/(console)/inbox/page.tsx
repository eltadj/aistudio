import Link from "next/link";
import { CanonInbox } from "@/components/canon/canon-inbox";
import { InboxReferences } from "@/components/capsule/inbox-references";
import { InboxStops } from "@/components/lab/autopilot/inbox-stops";
import { cn } from "@/lib/utils";

const TABS = {
  references: "Images",
  canon: "Canon",
  autopilot: "Autopilot",
} as const;

/** S16 « À valider » (docs/plan.md 17.5): what waits for a person, keyboard first; the tab is
 * `?tab=`. Takes and gates come with the production; until then they are not offered (ST-21). */
export default async function InboxPage({
  searchParams,
}: {
  searchParams: Promise<{ tab?: string }>;
}) {
  const { tab } = await searchParams;
  const current = tab === "canon" || tab === "autopilot" ? tab : "references";
  return (
    <div className="space-y-4 p-8">
      <h1 className="text-2xl font-semibold">À valider</h1>
      <nav aria-label="À valider" className="flex flex-wrap gap-1">
        {Object.entries(TABS).map(([id, label]) => (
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
            {label}
          </Link>
        ))}
      </nav>
      <div data-testid="inbox-tab" data-tab={current}>
        {current === "canon" ? (
          <CanonInbox />
        ) : current === "autopilot" ? (
          <InboxStops />
        ) : (
          <InboxReferences />
        )}
      </div>
    </div>
  );
}
