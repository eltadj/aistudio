import { Suspense } from "react";
import { Library } from "@/components/library/library";

/** S8 Library (docs/plan.md 17.5): entity cards, filtered from the URL's query. */
export default async function LibraryPage({ params }: { params: Promise<{ universe: string }> }) {
  const { universe } = await params;
  return (
    <Suspense>
      <Library universeSlug={universe} />
    </Suspense>
  );
}
