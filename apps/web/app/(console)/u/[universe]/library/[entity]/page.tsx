import { Suspense } from "react";
import { EntitySheet } from "@/components/library/entity-sheet";

/** S9 Entity sheet (docs/plan.md 17.5): header and tabs, the tab in the URL's query. */
export default async function EntityPage({
  params,
}: {
  params: Promise<{ universe: string; entity: string }>;
}) {
  const { universe, entity } = await params;
  return (
    <Suspense>
      <EntitySheet universeSlug={universe} entitySlug={entity} />
    </Suspense>
  );
}
