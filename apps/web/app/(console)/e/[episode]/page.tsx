import { Suspense } from "react";
import { EpisodeScreen } from "@/components/production/episode-screen";

/** S14 Episode (docs/plan.md 17.5): script, storyboard, clips; the tab in the URL's query. */
export default async function EpisodePage({ params }: { params: Promise<{ episode: string }> }) {
  const { episode } = await params;
  return (
    <Suspense>
      <EpisodeScreen key={episode} episodeId={episode} />
    </Suspense>
  );
}
