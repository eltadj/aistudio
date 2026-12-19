import { Placeholder } from "@/components/placeholder";

const TABS: Record<string, string> = {
  references: "Références",
  canon: "Canon",
  takes: "Prises",
  gates: "Portes",
  autopilot: "Arrêts Autopilot",
};

/** S16 Validation (docs/plan.md 17.5): one queue, keyboard first. */
export default async function InboxPage({
  searchParams,
}: {
  searchParams: Promise<{ tab?: string }>;
}) {
  const { tab } = await searchParams;
  const current = tab && tab in TABS ? tab : "references";
  return (
    <Placeholder title="Validation" milestone="L1-08 (références) puis M7-01">
      <p data-testid="inbox-tab" data-tab={current}>
        Onglet : {TABS[current]}.
      </p>
    </Placeholder>
  );
}
