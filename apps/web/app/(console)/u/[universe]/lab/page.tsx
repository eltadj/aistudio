import { Suspense } from "react";
import { Explorations } from "@/components/lab/explorations";

/** S3 Creative Lab (docs/plan.md 17.5): the explorations, filtered from the URL's query. */
export default async function LabPage({ params }: { params: Promise<{ universe: string }> }) {
  const { universe } = await params;
  return (
    <Suspense>
      <Explorations universeSlug={universe} />
    </Suspense>
  );
}
