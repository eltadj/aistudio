import { WorldScreen } from "@/components/world/world-screen";

/** S12 World Engine (docs/plan.md 17.5): the canon, its story, rules and art direction. */
export default async function WorldPage({ params }: { params: Promise<{ universe: string }> }) {
  const { universe } = await params;
  return <WorldScreen universeSlug={decodeURIComponent(universe)} />;
}
