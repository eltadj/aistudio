"use client";

import { Check, ChevronRight, Clapperboard, Copy, Shuffle, Star, X } from "lucide-react";
import type { PromptDoc } from "@studio/ts-types/ir";
import { type ReactNode, useState } from "react";
import { AudioPlayer } from "@/components/media/audio-player";
import { PromptView } from "@/components/prompt/prompt-view";
import { CostChip } from "@/components/studio/cost-chip";
import { Thumb } from "@/components/studio/thumb";
import { Button } from "@/components/ui/button";
import { assetContentUrl } from "@/lib/browser-api";
import {
  type Generation,
  type GenerationOutput,
  type Model,
  modelLabel,
  outputLabel,
  outputMedia,
  shortHash,
  variationSpec,
} from "@/lib/lab";
import { formatDuration } from "@/lib/media";
import {
  type GenerationDetailData as GenerationDetail,
  useEstimate,
  useGeneration,
  useLaunch,
} from "@/lib/lab-queries";
import { REF_ROLE_LABELS } from "@/lib/refs";
import { cn } from "@/lib/utils";
import { LaunchButton } from "./launch-button";

function Fold({
  title,
  children,
  testId,
  open,
}: {
  title: ReactNode;
  children: ReactNode;
  testId?: string;
  open?: boolean;
}) {
  return (
    <details className="group border-t border-line py-2" data-testid={testId} open={open}>
      <summary className="cursor-pointer list-none text-xs font-medium text-ink select-none marker:hidden">
        <span className="mr-1 inline-block text-ink-muted transition-transform group-open:rotate-90">
          ▸
        </span>
        {title}
      </summary>
      <div className="pt-2 text-xs text-ink-muted">{children}</div>
    </details>
  );
}

function CopyHash({ value, label, testId }: { value: string; label: string; testId?: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <span className="flex items-center gap-1">
      <code
        className="rounded bg-raised px-1 font-mono text-[0.6875rem] text-ink"
        title={value}
        data-testid={testId}
        data-value={value}
      >
        {shortHash(value, 12)}
      </code>
      <Button
        variant="ghost"
        size="icon-xs"
        aria-label={`Copier ${label}`}
        title={copied ? "Copié" : `Copier ${label}`}
        onClick={() =>
          void navigator.clipboard?.writeText(value).then(
            () => setCopied(true),
            () => setCopied(false),
          )
        }
      >
        {copied ? <Check aria-hidden="true" /> : <Copy aria-hidden="true" />}
      </Button>
    </span>
  );
}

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

/** A variation of the output: same references and prompt, its estimate before launch. */
function Variation({
  detail,
  output,
  model,
  explorationId,
  onLaunched,
  onClose,
}: {
  detail: GenerationDetail;
  output: GenerationOutput;
  model: Model | null;
  explorationId: string;
  onLaunched: (generation: Generation) => void;
  onClose: () => void;
}) {
  const [confirming, setConfirming] = useState(false);
  const supported = model?.operators.includes("variation") ?? false;
  const spec = model && supported ? variationSpec(detail.spec, model, output.asset.id) : null;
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
    ? "Ce modèle n’est plus disponible."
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

function Lineage({
  detail,
  output,
  onSelect,
}: {
  detail: GenerationDetail;
  output: GenerationOutput;
  onSelect: (outputId: string) => void;
}) {
  const parent = useGeneration(detail.parent_generation_id ?? null);
  const source = parent.data?.outputs.find((o) => o.id === detail.source_output_id) ?? null;
  const thumb = (o: GenerationOutput) => assetContentUrl(o.asset.thumbnail_asset_id ?? o.asset.id);
  return (
    <div className="flex flex-wrap items-center gap-1.5" data-testid="lineage">
      {detail.parent_generation_id && (
        <>
          {source ? (
            <button
              type="button"
              onClick={() => onSelect(source.id)}
              aria-label={`Source : ${outputLabel(source.index, parent.data!.n_outputs)}`}
              title="Image d’origine"
            >
              <Thumb src={thumb(source)} alt="" seed={source.id} className="size-8" />
            </button>
          ) : (
            <code className="font-mono text-[0.6875rem]">
              {shortHash(detail.parent_generation_id, 8)}
            </code>
          )}
          <span aria-hidden="true">→</span>
        </>
      )}
      <Thumb src={thumb(output)} alt="" seed={output.id} className="size-8 ring-1 ring-ink" />
      {detail.children.length > 0 && (
        <>
          <span aria-hidden="true">→</span>
          <span>
            {detail.children.length} dérivée{detail.children.length > 1 ? "s" : ""}
          </span>
        </>
      )}
      {!detail.parent_generation_id && detail.children.length === 0 && (
        <span>Première génération, sans dérivée.</span>
      )}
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
 * hashes, lineage, note) waits in « Détails techniques », closed.
 */
export function Inspector({
  output,
  explorationId,
  models,
  onKeep,
  onReject,
  onRate,
  onOpen,
  onSelect,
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
  onSelect: (outputId: string) => void;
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
      className="flex h-full min-h-0 flex-col gap-3"
    >
      <div className="relative min-h-40 flex-1 overflow-hidden rounded-card bg-panel">
        <StageMedia output={output} total={total} onOpen={() => onOpen(output)} src={mediaSrc} />
      </div>
      <div className="flex flex-wrap gap-2" aria-label="Actions sur l’image" role="group">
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
          model={model}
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
      <details
        data-testid="inspector-details"
        className="group/details max-h-1/2 shrink-0 overflow-y-auto rounded-card bg-panel"
      >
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
          {detail && <Origin detail={detail} output={output} onSelect={onSelect} />}
        </div>
      </details>
    </aside>
  );
}

/** What made it: the prompt sent, the references, the parameters, the exact request, lineage. */
function Origin({
  detail,
  output,
  onSelect,
}: {
  detail: GenerationDetail;
  output: GenerationOutput;
  onSelect: (outputId: string) => void;
}) {
  return (
    <div className="flex flex-col">
      <Fold title="Prompt envoyé" testId="inspector-prompt">
        {detail.prompt_doc && (
          <PromptView prompt={detail.prompt_doc as PromptDoc} className="mb-2 text-xs" />
        )}
        <p className="font-mono text-[0.6875rem] whitespace-pre-wrap text-ink">{detail.prompt}</p>
      </Fold>
      <Fold title={`Références (${detail.spec.references.length})`} testId="inspector-references">
        <ol className="flex flex-col gap-1">
          {detail.spec.references.map((r, i) => (
            <li
              key={r.item.asset_id}
              className="flex items-center gap-2"
              data-asset-id={r.item.asset_id}
              data-sha256={r.item.sha256}
            >
              <span className="w-12 shrink-0 tabular-nums">@Image{i + 1}</span>
              <Thumb
                src={assetContentUrl(r.item.asset_id)}
                alt=""
                seed={r.item.asset_id}
                className="size-6"
              />
              <span className="truncate text-ink">{r.item.label}</span>
              <span>{REF_ROLE_LABELS[r.item.role]}</span>
              <span>{r.source === "auto" ? "auto" : "manuel"}</span>
              <code className="ml-auto font-mono text-[0.6875rem]">{shortHash(r.item.sha256)}</code>
            </li>
          ))}
        </ol>
      </Fold>
      <Fold title="Paramètres" testId="inspector-params">
        <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5">
          <dt>Opération</dt>
          <dd className="text-ink">{detail.spec.operator}</dd>
          <dt>Images</dt>
          <dd className="text-ink tabular-nums">{detail.spec.n_outputs}</dd>
          {Object.entries(detail.spec.params).map(([name, value]) => (
            <div key={name} className="contents">
              <dt>{name}</dt>
              <dd className="text-ink">{String(value)}</dd>
            </div>
          ))}
          {detail.spec.planner_version && (
            <>
              <dt>Planificateur</dt>
              <dd className="text-ink">{detail.spec.planner_version}</dd>
            </>
          )}
        </dl>
      </Fold>
      <Fold title="Requête exacte" testId="inspector-request">
        {detail.request ? (
          <pre
            className="max-h-72 overflow-auto rounded bg-raised p-2 font-mono text-[0.6875rem] break-all whitespace-pre-wrap text-ink"
            data-testid="inspector-request-body"
            tabIndex={0}
            aria-label="Requête envoyée au fournisseur"
          >
            {JSON.stringify(detail.request, null, 2)}
          </pre>
        ) : (
          <p>Pas encore écrite : elle l’est juste avant l’envoi au fournisseur.</p>
        )}
      </Fold>
      <div className="flex items-center justify-between gap-2 border-t border-line py-2 text-xs">
        <span className="text-ink-muted">Hash de la requête</span>
        {detail.request_hash ? (
          <CopyHash
            value={detail.request_hash}
            label="le hash de la requête"
            testId="inspector-request-hash"
          />
        ) : (
          <span className="text-ink-muted">—</span>
        )}
      </div>
      <div className="flex flex-col gap-1.5 border-t border-line py-2 text-xs">
        <span className="font-medium text-ink">Lignage</span>
        <Lineage detail={detail} output={output} onSelect={onSelect} />
        {detail.region && (
          <span className="flex items-center gap-2 text-ink-muted" data-testid="edited-zone">
            {detail.region.mask_asset_id && (
              <Thumb
                src={assetContentUrl(detail.region.mask_asset_id)}
                alt="Zone modifiée, en blanc"
                seed={detail.region.mask_asset_id}
                ratio={`${output.asset.width ?? 1} / ${output.asset.height ?? 1}`}
                className="h-12 w-auto"
              />
            )}
            Zone modifiée{detail.region.mask_asset_id ? " (en blanc)" : ""}
            {detail.region.t_end_ms != null &&
              ` · de ${formatDuration(detail.region.t_start_ms ?? 0)} à ${formatDuration(detail.region.t_end_ms)}`}
          </span>
        )}
      </div>
    </div>
  );
}
