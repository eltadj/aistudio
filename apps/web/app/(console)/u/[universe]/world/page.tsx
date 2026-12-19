import { Placeholder } from "@/components/placeholder";

const TABS: Record<string, string> = {
  story: "Carte de l'histoire",
  timeline: "Chronologie du canon",
  rules: "Règles",
  bible: "Bible et direction artistique",
};

/** S12 World (docs/plan.md 17.5): story map, canon timeline, rules, bible. */
export default async function WorldPage({
  searchParams,
}: {
  searchParams: Promise<{ tab?: string }>;
}) {
  const { tab } = await searchParams;
  const current = tab && tab in TABS ? tab : "story";
  return (
    <Placeholder title="Univers" milestone="les jalons L2 et M7">
      <p data-testid="world-tab" data-tab={current}>
        Onglet : {TABS[current]}.
      </p>
    </Placeholder>
  );
}
