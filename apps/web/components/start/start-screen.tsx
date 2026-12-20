"use client";

import { Download } from "lucide-react";
import { useRouter } from "next/navigation";
import { useFrame } from "@/components/frame/frame-provider";
import { Button } from "@/components/ui/button";
import { useCreateUniverse, useImportDemo } from "@/lib/start-queries";
import { uploadFile } from "@/lib/upload";
import { UniverseForm } from "./universe-form";

/** « Importer l'univers de démo » (S2): Moon Laundromat, seeded once. */
export function DemoCard({
  pending = false,
  error = null,
  onImport,
}: {
  pending?: boolean;
  error?: string | null;
  onImport: () => void;
}) {
  return (
    <section
      aria-labelledby="demo-title"
      className="flex flex-col gap-3 rounded-card border border-line bg-panel p-5"
    >
      <h2 id="demo-title" className="text-lg font-medium">
        Univers de démonstration
      </h2>
      <p className="text-sm text-ink-muted">
        « Moon Laundromat » : une laverie automatique la nuit, Mira, Gus et leurs voisins, les
        règles du monde et quelques épisodes d’histoire. De quoi essayer le Lab tout de suite.
      </p>
      {error && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
      <div>
        <Button variant="outline" onClick={onImport} disabled={pending} data-testid="import-demo">
          <Download aria-hidden="true" />
          {pending ? "Import…" : "Importer la démo"}
        </Button>
      </div>
    </section>
  );
}

/** S2 Start (docs/plan.md 17.5): create a universe or import the demo one, then go home
 * with it chosen. */
export function StartScreen() {
  const router = useRouter();
  const { chooseUniverse } = useFrame();
  const create = useCreateUniverse();
  const demo = useImportDemo();
  const open = (slug: string) => {
    chooseUniverse(slug);
    router.push("/");
  };
  return (
    <div className="mx-auto flex max-w-5xl flex-col gap-6 p-8">
      <header>
        <h1 className="text-2xl font-semibold">Nouvel univers</h1>
        <p className="text-sm text-ink-muted">
          Un univers rassemble une série : ses personnages, ses lieux, ses règles et son style.
        </p>
      </header>
      <div className="grid gap-6 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <section
          aria-labelledby="create-title"
          className="rounded-card border border-line bg-panel p-5"
        >
          <h2 id="create-title" className="mb-4 text-lg font-medium">
            Créer un univers
          </h2>
          <UniverseForm
            pending={create.isPending}
            error={create.error?.message ?? null}
            upload={async (file) => {
              const asset = await uploadFile(file);
              return {
                asset_id: asset.id,
                sha256: asset.sha256,
                width: asset.width ?? null,
                height: asset.height ?? null,
              };
            }}
            onSubmit={(form) => create.mutate(form, { onSuccess: (u) => open(u.slug) })}
          />
        </section>
        <DemoCard
          pending={demo.isPending}
          error={demo.error?.message ?? null}
          onImport={() => demo.mutate(undefined, { onSuccess: (d) => open(d.universe.slug) })}
        />
      </div>
    </div>
  );
}
