import { EntityTable } from "@/components/canon/entity-table";

/** S8 Library (docs/plan.md 17.5); the card grid replaces this table with U1-07. */
export default async function LibraryPage({ params }: { params: Promise<{ universe: string }> }) {
  const { universe } = await params;
  return <EntityTable universeSlug={universe} />;
}
