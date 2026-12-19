import { EntityTable } from "@/components/canon/entity-table";

export default async function CanonPage({ params }: { params: Promise<{ universe: string }> }) {
  const { universe } = await params;
  return <EntityTable universeSlug={universe} />;
}
