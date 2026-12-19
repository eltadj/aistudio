import { EntityCanon } from "@/components/canon/entity-canon";

/** S9 Entity sheet (docs/plan.md 17.5); tabs arrive with U1-07. */
export default async function EntityPage({
  params,
}: {
  params: Promise<{ universe: string; entity: string }>;
}) {
  const { universe, entity } = await params;
  return <EntityCanon universeSlug={universe} entitySlug={entity} />;
}
