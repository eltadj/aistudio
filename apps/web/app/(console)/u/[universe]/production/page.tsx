import { EpisodesScreen } from "@/components/production/episodes-screen";

/** S13 Production (docs/plan.md 17.5): the episodes of the universe, and « Nouvel épisode ». */
export default async function ProductionPage({
  params,
}: {
  params: Promise<{ universe: string }>;
}) {
  const { universe } = await params;
  return <EpisodesScreen universeSlug={decodeURIComponent(universe)} />;
}
