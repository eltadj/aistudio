"use client";

import { ArrowLeft, ArrowRight } from "lucide-react";
import { useMemo, useState } from "react";
import { CapsuleCard } from "@/components/capsule/capsule-card";
import { MeasureButton } from "@/components/capsule/reference-board";
import { Button } from "@/components/ui/button";
import { missingCount, missingRequest, staleBuild } from "@/lib/capsule";
import { useCapsuleBoard, useLastBuild } from "@/lib/capsule-queries";
import { useLaunchSheet, useSheetEstimate } from "@/lib/journey-queries";
import type { Exploration, Model } from "@/lib/lab";
import { LaunchButton } from "../launch-button";

/** « Générer les manquants »: the sheet again, only the cells the checklist lacks. */
function GenerateMissing({
  exploration,
  models,
  request,
  disabled,
  onLaunched,
}: {
  exploration: Exploration;
  models: readonly Model[];
  request: ReturnType<typeof missingRequest>;
  disabled: boolean;
  onLaunched: () => void;
}) {
  const model = models.find((m) => m.kind === "image") ?? null;
  const count = missingCount(request);
  const estimate = useSheetEstimate(
    exploration.id,
    model ? { backend_id: model.backend_id, sets: request } : null,
  );
  const launch = useLaunchSheet(exploration.id);
  const [confirming, setConfirming] = useState(false);
  const send = (usd: number | null) =>
    model &&
    launch.mutate(
      { backend_id: model.backend_id, sets: request, confirm_usd: usd },
      { onSettled: () => setConfirming(false), onSuccess: onLaunched },
    );
  const reason = disabled
    ? "Exploration archivée : restaurez-la pour lancer."
    : !model
      ? "Aucun modèle d’image n’est disponible ici."
      : estimate.isError
        ? estimate.error.message
        : null;
  return (
    <div
      data-testid="generate-missing"
      data-cells={count}
      className="flex flex-wrap items-end justify-between gap-3 rounded-chip border border-line bg-raised p-3"
    >
      <p className="text-xs text-ink-muted">
        La planche peut faire les {count} case{count > 1 ? "s" : ""} qui manque
        {count > 1 ? "nt" : ""} depuis le concept choisi.
      </p>
      <LaunchButton
        label={`Générer les manquants (${count})`}
        testId="launch-missing"
        estimate={estimate.data}
        estimating={estimate.isFetching}
        disabledReason={reason}
        launching={launch.isPending}
        confirming={confirming}
        onRequest={() => (estimate.data?.requires_confirmation ? setConfirming(true) : send(null))}
        onConfirm={(usd) => send(usd)}
        onCancel={() => setConfirming(false)}
      />
      {launch.isError && (
        <p role="alert" className="w-full text-xs text-danger">
          La planche n’est pas partie : {launch.error.message}
        </p>
      )}
    </div>
  );
}

/**
 * Step 12, Capsule (docs/plan.md 17.7): « Vérifier la capsule » (coverage, coherence and the
 * manifest of the next version; embedding is paid, so its estimate shows first), then what is
 * missing can be generated from the sheet and proposed at step 10.
 */
export function CapsuleStep({
  exploration,
  models,
  disabled,
  onReview,
  onGenerated,
  onCanon,
}: {
  exploration: Exploration;
  models: readonly Model[];
  disabled: boolean;
  onReview: () => void;
  onGenerated: () => void;
  /** Step 13: propose the canon entry. */
  onCanon: () => void;
}) {
  const entityId = exploration.entity_id;
  const board = useCapsuleBoard(entityId);
  const build = useLastBuild(entityId);
  const items = useMemo(() => board.data ?? [], [board.data]);
  const last = build.data ?? null;
  const request = useMemo(() => (last ? missingRequest(last.checks) : []), [last]);

  if (!entityId) {
    return (
      <p className="rounded-card border border-dashed border-line p-6 text-sm text-ink-muted">
        Cette exploration ne travaille sur aucun personnage.
      </p>
    );
  }
  return (
    <div className="flex flex-col gap-4" data-testid="capsule-step">
      <CapsuleCard
        build={last}
        items={items}
        stale={last !== null && board.isSuccess && staleBuild(last, items)}
        measure={
          <MeasureButton entityId={entityId} label="Vérifier la capsule" testId="check-capsule" />
        }
        generate={
          last && missingCount(request) > 0 ? (
            <GenerateMissing
              exploration={exploration}
              models={models}
              request={request}
              disabled={disabled}
              onLaunched={onGenerated}
            />
          ) : null
        }
      />
      <div className="flex flex-wrap justify-between gap-2">
        <Button variant="outline" onClick={onReview}>
          <ArrowLeft aria-hidden="true" />
          Revoir les références
        </Button>
        <Button data-testid="capsule-to-canon" onClick={onCanon}>
          Vers l’entrée au canon
          <ArrowRight aria-hidden="true" />
        </Button>
      </div>
    </div>
  );
}
