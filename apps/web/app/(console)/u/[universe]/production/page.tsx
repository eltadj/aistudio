import { Clapperboard } from "lucide-react";
import Link from "next/link";
import { Button } from "@/components/ui/button";

/** S13 Production (docs/plan.md 17.5): says what it will do, and what can be done today. */
export default async function ProductionPage({
  params,
}: {
  params: Promise<{ universe: string }>;
}) {
  const { universe } = await params;
  return (
    <div className="flex flex-col gap-6 p-8">
      <h1 className="text-2xl font-semibold">Production</h1>
      <section className="flex max-w-2xl flex-col items-start gap-4 rounded-card bg-panel p-8">
        <Clapperboard aria-hidden="true" className="size-8 text-ink-muted" />
        <h2 className="text-lg font-semibold">Les épisodes ne sont pas encore ouverts</h2>
        <p className="text-sm text-ink-muted">
          C’est ici que vous écrirez un épisode, plan par plan, avec les personnages et les lieux du
          canon. Pour l’instant, préparez-les et essayez des scènes dans le Creative Lab.
        </p>
        <Button asChild variant="outline">
          <Link href={`/u/${universe}/lab`}>Aller au Creative Lab</Link>
        </Button>
      </section>
    </div>
  );
}
