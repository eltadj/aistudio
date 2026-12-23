import { Suspense } from "react";
import { ShotScreen } from "@/components/production/shot-screen";

/** S15 Shot (docs/plan.md 17.5; M7-03): its takes side by side; the one picked in `?take=`. */
export default async function ShotPage({
  params,
}: {
  params: Promise<{ episode: string; shot: string }>;
}) {
  const { episode, shot } = await params;
  return (
    <Suspense>
      <ShotScreen key={shot} episodeId={episode} shotId={shot} />
    </Suspense>
  );
}
