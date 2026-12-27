"use client";

import { Anchor, ArrowLeft } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { CapsuleCard } from "@/components/capsule/capsule-card";
import { MeasureButton } from "@/components/capsule/reference-board";
import { Button } from "@/components/ui/button";
import { type CapsuleItem, missingCount, missingRequest, staleBuild } from "@/lib/capsule";
import {
  useApproveReference,
  useBuildCapsule,
  useBuildEstimate,
  useCapsuleBoard,
  useCapsuleBusy,
  useLastBuild,
} from "@/lib/capsule-queries";
import { assetContentUrl } from "@/lib/browser-api";
import { useLaunchSheet, useSheetEstimate } from "@/lib/journey-queries";
import { useImageModel } from "@/lib/studio-model-queries";
import type { Exploration, Model } from "@/lib/lab";
import { ImageModelButton } from "../studio-model";
import { LaunchButton } from "../launch-button";
import { NextButton, NextSlot } from "./next-slot";

/** « Générer les manquants »: the sheet again, only the cells the checklist lacks. `advised`:
 * nothing it requires is missing, so these images are a suggestion and not the next thing to do. */
function GenerateMissing({
  exploration,
  models,
  request,
  advised,
  disabled,
  onLaunched,
}: {
  exploration: Exploration;
  models: readonly Model[];
  request: ReturnType<typeof missingRequest>;
  advised: boolean;
  disabled: boolean;
  onLaunched: () => void;
}) {
  const { model, manner } = useImageModel(models);
  const by = model && { backend_id: model.backend_id, params: manner };
  const count = missingCount(request);
  const estimate = useSheetEstimate(exploration.id, by ? { ...by, sets: request } : null);
  const launch = useLaunchSheet(exploration.id);
  const [confirming, setConfirming] = useState(false);
  const send = (usd: number | null) =>
    by &&
    launch.mutate(
      { ...by, sets: request, confirm_usd: usd },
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
        {advised
          ? `${count} image${count > 1 ? "s" : ""} de plus ${count > 1 ? "sont conseillées" : "est conseillée"} : `
          : `${count} image${count > 1 ? "s manquent" : " manque"} encore : `}
        {count > 1 ? "elles peuvent" : "elle peut"} partir du concept choisi.
      </p>
      <ImageModelButton models={models} />
      <LaunchButton
        label={
          advised ? `Faire les images conseillées (${count})` : `Générer les manquants (${count})`
        }
        testId="launch-missing"
        quiet={advised}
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
          Les images ne sont pas parties : {launch.error.message}
        </p>
      )}
    </div>
  );
}

/** The concept becomes the official reference in one gesture, here where it is missing: a
 * person's decision, as in the references view (ST-21). */
function MakeOfficial({ item, disabled }: { item: CapsuleItem; disabled: boolean }) {
  const approve = useApproveReference();
  return (
    <section
      aria-label="Référence officielle"
      data-testid="make-official"
      className="flex flex-wrap items-center gap-5 rounded-card bg-candidate-soft p-4"
    >
      {/* eslint-disable-next-line @next/next/no-img-element -- presigned media URLs */}
      <img
        src={assetContentUrl(item.asset.id)}
        alt="Le concept choisi"
        className="h-36 w-auto rounded-chip object-contain"
      />
      <div className="flex min-w-60 flex-1 flex-col gap-1">
        <h2 className="text-base font-semibold">Ce concept est-il la référence officielle ?</h2>
        <p className="max-w-prose text-sm text-ink-muted">
          Toutes les images suivantes lui seront comparées. Vous seul pouvez en décider.
        </p>
        {approve.isError && (
          <p role="alert" className="text-sm text-danger">
            {approve.error.message}
          </p>
        )}
      </div>
      <Button
        disabled={disabled || approve.isPending}
        onClick={() => approve.mutate({ itemId: item.id, anchor: true })}
      >
        <Anchor aria-hidden="true" />
        Oui, c’est lui
      </Button>
    </section>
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
  onGenerated,
}: {
  exploration: Exploration;
  models: readonly Model[];
  disabled: boolean;
  onGenerated: () => void;
}) {
  const entityId = exploration.entity_id;
  const board = useCapsuleBoard(entityId);
  const build = useLastBuild(entityId);
  const items = useMemo(() => board.data ?? [], [board.data]);
  const last = build.data ?? null;
  const request = useMemo(() => (last ? missingRequest(last.checks) : []), [last]);
  // Without a paid measure there is nothing to confirm: the check runs as the step opens.
  const estimate = useBuildEstimate(entityId);
  const { mutate: check } = useBuildCapsule(entityId);
  const checked = useRef(false);
  const busy = useCapsuleBusy();
  const free = estimate.data?.model === null;
  useEffect(() => {
    if (!free || last || busy || checked.current) return;
    checked.current = true;
    check(null);
  }, [free, last, busy, check]);
  const anchor = items.find((i) => i.role === "anchor" && i.status === "candidate");
  const anchored = items.some((i) => i.is_anchor && i.status === "approved");
  const stale = last !== null && board.isSuccess && staleBuild(last, items);
  // One thing at a time (ST-23): the official reference, then the check, then what it lacks.
  const official = Boolean(anchor && !anchored);
  const unchecked = !last || stale;

  if (!entityId) {
    return (
      <p className="rounded-card border border-dashed border-line p-6 text-sm text-ink-muted">
        Cette exploration ne travaille sur aucune entité.
      </p>
    );
  }
  return (
    <div className="flex flex-col gap-4" data-testid="capsule-step">
      {anchor && official && <MakeOfficial item={anchor} disabled={disabled} />}
      <CapsuleCard
        build={last}
        items={items}
        stale={stale}
        measure={
          <NextSlot when={!official && unchecked}>
            <MeasureButton
              entityId={entityId}
              label="Vérifier"
              testId="check-capsule"
              quiet={official || !unchecked}
            />
          </NextSlot>
        }
        generate={
          last && missingCount(request) > 0 ? (
            <GenerateMissing
              exploration={exploration}
              models={models}
              request={request}
              advised={last.complete && !stale}
              disabled={disabled}
              onLaunched={onGenerated}
            />
          ) : null
        }
      />
      {!official && last && !stale && !last.complete && (
        <NextSlot>
          <NextButton data-testid="complete-sheet" onClick={onGenerated}>
            <ArrowLeft aria-hidden="true" />
            Compléter la planche
          </NextButton>
        </NextSlot>
      )}
    </div>
  );
}
