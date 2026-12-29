import { Suspense } from "react";
import { CuttingTable } from "@/components/cutting/cutting-table";

/** S14, « Table de montage » (docs/plan.md 17.5, ADR 0026): the film in a person's hands. */
export default async function MontagePage({ params }: { params: Promise<{ episode: string }> }) {
  const { episode } = await params;
  return (
    <Suspense>
      <CuttingTable key={episode} episodeId={episode} />
    </Suspense>
  );
}
