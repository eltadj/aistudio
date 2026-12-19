import { EntityCanon } from "@/components/canon/entity-canon";

export default async function EntityPage({
  params,
}: {
  params: Promise<{ universe: string; entity: string }>;
}) {
  const { universe, entity } = await params;
  return <EntityCanon universeSlug={universe} entitySlug={entity} />;
}
