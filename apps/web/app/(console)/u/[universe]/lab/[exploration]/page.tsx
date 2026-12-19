import { Suspense } from "react";
import { ExplorationScreen } from "@/components/lab/exploration";

/** S4 Exploration (docs/plan.md 17.5): composer, gallery and inspector; the gallery filter and
 * the selected output are the URL's query. */
export default async function ExplorationPage({
  params,
}: {
  params: Promise<{ universe: string; exploration: string }>;
}) {
  const { universe, exploration } = await params;
  return (
    <Suspense>
      <ExplorationScreen universeSlug={universe} explorationId={exploration} />
    </Suspense>
  );
}
