import { Suspense } from "react";
import { GalleryScreen } from "@/components/library/gallery-screen";

/** S11 Gallery (docs/plan.md 17.5): every output of the universe, filtered from the URL. */
export default async function GalleryPage({ params }: { params: Promise<{ universe: string }> }) {
  const { universe } = await params;
  return (
    <Suspense>
      <GalleryScreen universeSlug={universe} />
    </Suspense>
  );
}
