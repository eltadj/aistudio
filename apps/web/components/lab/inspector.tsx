"use client";

import { Check, ChevronRight, Clapperboard, Shuffle, Star, X } from "lucide-react";
import { type ReactNode, useState } from "react";
import { AudioPlayer } from "@/components/media/audio-player";
import { CostChip } from "@/components/studio/cost-chip";
import { Button } from "@/components/ui/button";
import { versionValues } from "@/lib/studio-model";
import { useImageModel } from "@/lib/studio-model-queries";
import {
  type Generation,
  type GenerationOutput,
  type Model,
  modelLabel,
  outputLabel,
  outputMedia,
  variationSpec,
} from "@/lib/lab";
import {
  type GenerationDetailData as GenerationDetail,
  useEstimate,
  useGeneration,
  useLaunch,
} from "@/lib/lab-queries";
import { cn } from "@/lib/utils";
import { ImageModelButton } from "./studio-model";
import { LaunchButton } from "./launch-button";
import { CopyHash, LineageFold, Origin } from "./origin";

function Rating({
  value,
  onChange,
}: {
  value: number | null;
  onChange: (rating: number | null) => void;
}) {
  return (
    <div role="group" aria-label="Note" className="flex items-center">
      {[1, 2, 3, 4, 5].map((n) => {
        const on = value !== null && n <= value;
        return (
          <button
            key={n}
            type="button"
            aria-label={`${n} étoile${n > 1 ? "s" : ""}`}
            aria-pressed={value === n}
            onClick={() => onChange(value === n ? null : n)}
            className={cn("p-0.5", on ? "text-cost" : "text-ink-muted hover:text-ink")}
          >
            <Star aria-hidden="true" className={cn("size-4", on && "fill-current")} />
          </button>
        );
      })}
    </div>
  );
}

/** A variation of the output: same references and prompt, its estimate before launch. An image is
 * made again by the studio's image model, a clip by its own. */
function Variation({
  detail,
  output,
  models,
  explorationId,
  onLaunched,
  onClose,
}: {
  detail: GenerationDetail;
  output: GenerationOutput;
  models: readonly Model[];
  explorationId: string;
  onLaunched: (generation: Generation) => void;
  onClose: () => void;
}) {
  const [confirming, setConfirming] = useState(false);
  const image = output.asset.kind === "image";
  const images = useImageModel(models, "variation");
  const model = image
    ? images.model
    : (models.find((m) => m.backend_id === detail.backend_id) ?? null);
  const supported = model?.operators.includes("variation") ?? false;
  const values =
    image && model
      ? versionValues(detail.spec, model, "variation", output.asset, images.manner)
      : undefined;
  const spec =
    model && supported ? variationSpec(detail.spec, model, output.asset.id, values) : null;
  const estimate = useEstimate(spec);
  const launch = useLaunch();
  const send = (confirmUsd: number | null) =>
    spec &&
    launch.mutate(
      {
        exploration_id: explorationId,
        spec_draft: spec,
        prompt_doc: detail.prompt_doc,
        confirm_usd: confirmUsd,
        parent_generation_id: detail.id,
        source_output_id: output.id,
      },
      {
        onSettled: () => setConfirming(false),
        onSuccess: (g) => {
          onLaunched(g);
          onClose();
        },
      },
    );
  const reason = !model
    ? image
      ? "Aucun modèle d’image disponible ne fait de variations."
      : "Ce modèle n’est plus disponible."
    : !supported
      ? "Ce modèle ne fait pas de variations."
      : estimate.isError
        ? estimate.error.message
        : null;
  return (
    <div
      className="flex flex-col gap-2 rounded-chip border border-line bg-raised p-2"
      data-testid="variation"
    >
      <span className="text-xs text-ink">
        Variation de {outputLabel(output.index, detail.n_outputs)} · {detail.n_outputs} image
        {detail.n_outputs > 1 ? "s" : ""}
      </span>
      {image && <ImageModelButton models={models} operator="variation" />}
      <LaunchButton
        label="Lancer la variation"
        testId="launch-variation"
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
        <p role="alert" className="text-xs text-danger">
          {launch.error.message}
        </p>
      )}
      <Button variant="ghost" size="sm" onClick={onClose} className="self-start">
        Fermer
      </Button>
    </div>
  );
}

/** The chosen output at full size: an image opens the viewer, a video or a voice plays here. */
function StageMedia({
  output,
  total,
  onOpen,
  src,
}: {
  output: GenerationOutput;
  total: number;
  onOpen: () => void;
  src?: string;
}) {
  const item = outputMedia(output, total);
  if (item.kind === "audio") {
    return (
      <div className="flex size-full items-center justify-center p-6">
        <AudioPlayer src={item.src} durationMs={item.durationMs} label={item.label} />
      </div>
    );
  }
  if (item.kind === "video") {
    return (
      <video
        key={output.id}
        src={item.src}
        poster={item.thumbSrc ?? undefined}
        controls
        loop
        playsInline
        preload="metadata"
        data-testid="stage-video"
        className="size-full object-contain"
      />
    );
  }
  return (
    <button
      type="button"
      onClick={onOpen}
      aria-label={`Agrandir ${item.label}`}
      className="block size-full cursor-zoom-in"
    >
      {/* eslint-disable-next-line @next/next/no-img-element -- presigned media URLs */}
      <img
        src={src ?? item.src}
        alt=""
        data-testid="stage-image"
        data-sha256={output.asset.sha256}
        draggable={false}
        className="size-full object-contain"
      />
    </button>
  );
}

/**
 * The chosen output, large (docs/plan.md S4; ST-21): the image is the stage, its actions sit
 * under it, and how it was made (model, prompt sent, references, parameters, exact request,
 * hashes, note) waits in « Détails techniques », closed; where it comes from and what was made
 * from it in « Origine et suites ».
 */
export function Inspector({
  output,
  explorationId,
  models,
  onKeep,
  onReject,
  onRate,
  onOpen,
  onLaunched,
  variationOpen,
  onVariationOpen,
  onAnimate,
  mediaSrc,
}: {
  output: GenerationOutput | null;
  explorationId: string;
  models: readonly Model[];
  onKeep: (output: GenerationOutput) => void;
  onReject: (output: GenerationOutput) => void;
  onRate: (output: GenerationOutput, rating: number | null) => void;
  onOpen: (output: GenerationOutput) => void;
  onLaunched: (generation: Generation) => void;
  /** The variation panel of the output (V opens it from the gallery). */
  variationOpen: boolean;
  onVariationOpen: (open: boolean) => void;
  /** « Animer » (A): the composer opens on a video of this image (ST-11). */
  onAnimate?: (output: GenerationOutput) => void;
  /** The image to show in place of the stored one (the /dev/ui gallery). */
  mediaSrc?: string;
}) {
  const generation = useGeneration(output?.generation_id ?? null);
  if (!output) {
    return (
      <aside
        aria-label="Image choisie"
        data-testid="inspector"
        className="flex h-full items-center justify-center p-6 text-center text-sm text-ink-muted"
      >
        Choisissez une image pour la voir en grand.
      </aside>
    );
  }
  const detail = generation.data?.id === output.generation_id ? generation.data : undefined;
  const model = detail ? (models.find((m) => m.backend_id === detail.backend_id) ?? null) : null;
  const total = detail?.n_outputs ?? output.index + 1;
  const image = output.asset.kind === "image";
  const action = (
    label: string,
    key: string | null,
    icon: ReactNode,
    onClick: () => void,
    pressed?: boolean,
    disabled = false,
  ) => (
    <Button
      variant="outline"
      onClick={onClick}
      disabled={disabled}
      aria-pressed={pressed}
      title={key ? `${label} (${key})` : label}
      aria-keyshortcuts={key ?? undefined}
      className={cn(pressed && "bg-approved-soft text-approved")}
    >
      {icon}
      {label}
    </Button>
  );
  return (
    <aside
      aria-label="Image choisie"
      data-testid="inspector"
      data-output-id={output.id}
      className="flex h-full min-h-0 flex-col gap-3 overflow-y-auto"
    >
      {/* The image keeps half of the column; what is unfolded below it scrolls with the column. */}
      <div className="relative min-h-[max(10rem,50%)] flex-1 overflow-hidden rounded-card bg-panel">
        <StageMedia output={output} total={total} onOpen={() => onOpen(output)} src={mediaSrc} />
      </div>
      <div className="flex shrink-0 flex-wrap gap-2" aria-label="Actions sur l’image" role="group">
        {output.state === "kept"
          ? action("Gardée", null, <Check aria-hidden="true" />, () => {}, true, true)
          : action("Garder", "K", <Check aria-hidden="true" />, () => onKeep(output))}
        {output.state !== "rejected" &&
          action("Rejeter", "X", <X aria-hidden="true" />, () => onReject(output))}
        {action("Variation", "V", <Shuffle aria-hidden="true" />, () => onVariationOpen(true))}
        {onAnimate &&
          image &&
          action("Animer", "A", <Clapperboard aria-hidden="true" />, () => onAnimate(output))}
      </div>
      {variationOpen && detail && (
        <Variation
          detail={detail}
          output={output}
          models={models}
          explorationId={explorationId}
          onLaunched={onLaunched}
          onClose={() => onVariationOpen(false)}
        />
      )}
      {generation.isError && (
        <p role="alert" className="text-xs text-danger">
          {generation.error.message}
        </p>
      )}
      <div className="flex shrink-0 flex-col gap-2">
        <LineageFold outputId={output.id} />
        <details data-testid="inspector-details" className="group/details rounded-card bg-panel">
          <summary className="flex h-9 cursor-pointer list-none items-center gap-2 px-3 text-sm text-ink-muted select-none marker:hidden hover:text-ink">
            <ChevronRight
              aria-hidden="true"
              className="size-4 transition-transform group-open/details:rotate-90"
            />
            Détails techniques
          </summary>
          <div className="flex flex-col gap-3 px-3 pb-3">
            <dl className="grid grid-cols-[auto_1fr] items-center gap-x-3 gap-y-1 text-xs">
              <dt className="text-ink-muted">Image</dt>
              <dd className="text-ink">{outputLabel(output.index, total, output.asset.kind)}</dd>
              <dt className="text-ink-muted">Note</dt>
              <dd>
                <Rating value={output.rating} onChange={(r) => onRate(output, r)} />
              </dd>
              {detail && (
                <>
                  <dt className="text-ink-muted">Modèle</dt>
                  <dd className="text-ink">{model ? modelLabel(model) : detail.model}</dd>
                  <dt className="text-ink-muted">Coût</dt>
                  <dd>
                    <CostChip
                      usd={detail.status === "completed" ? detail.cost_usd : detail.estimated_usd}
                      state={detail.status === "completed" ? "settled" : "estimate"}
                    />
                  </dd>
                </>
              )}
              <dt className="text-ink-muted">Empreinte</dt>
              <dd>
                <CopyHash
                  value={output.asset.sha256}
                  label="le SHA-256 de la sortie"
                  testId="output-sha256"
                />
              </dd>
            </dl>
            {detail && <Origin detail={detail} asset={output.asset} />}
          </div>
        </details>
      </div>
    </aside>
  );
}
