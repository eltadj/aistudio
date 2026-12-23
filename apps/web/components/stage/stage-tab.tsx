"use client";

import { Box } from "lucide-react";
import dynamic from "next/dynamic";
import { usePathname, useSearchParams } from "next/navigation";
import { QueryState } from "@/components/canon/query-state";
import { Button } from "@/components/ui/button";
import { useCreateStage, useStage } from "@/lib/stage-queries";
import { replaceUrl } from "@/lib/url";

/** three.js is only loaded by whoever opens a stage. */
const StageEditor = dynamic(() => import("./stage-editor"), {
  ssr: false,
  loading: () => <p className="text-sm text-ink-muted">Chargement du plateau…</p>,
});

function NoStage({ entityId, name }: { entityId: string; name: string }) {
  const create = useCreateStage(entityId);
  return (
    <div className="flex max-w-xl flex-col items-start gap-3" data-testid="no-stage">
      <h2 className="text-lg font-semibold">Un plateau pour {name}</h2>
      <p className="text-sm text-ink-muted">
        Le plateau est une maquette grise du lieu, en mètres. Vous y posez les meubles, les endroits
        où les personnages se tiennent, et la caméra de chaque plan. L’image du plan est ensuite
        dessinée sur cette vue : tout le monde reste à la bonne place et à la bonne taille d’un plan
        à l’autre.
      </p>
      <Button disabled={create.isPending} onClick={() => create.mutate()}>
        <Box aria-hidden="true" />
        Créer le plateau
      </Button>
      {create.error && (
        <p role="alert" className="text-sm text-danger">
          {create.error.message}
        </p>
      )}
    </div>
  );
}

/** Tab « Plateau » of a place (docs/plan.md 17.12): `?shot=` is the shot on the stage. */
export function StageTab({ entityId, name }: { entityId: string; name: string }) {
  const pathname = usePathname();
  const shot = useSearchParams().get("shot");
  const stage = useStage(entityId);
  return (
    <QueryState query={stage} label="données du plateau">
      {(view) =>
        view.stage ? (
          <StageEditor
            key={view.stage.id}
            entityId={entityId}
            view={view}
            shotId={shot}
            onShot={(id) => replaceUrl(`${pathname}?tab=stage&shot=${id}`)}
          />
        ) : (
          <NoStage entityId={entityId} name={name} />
        )
      }
    </QueryState>
  );
}
