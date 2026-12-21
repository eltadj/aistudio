"use client";

import {
  Check,
  Clapperboard,
  Columns2,
  Copy,
  Expand,
  ImageUp,
  Shuffle,
  SquareDashedMousePointer,
  Star,
  X,
} from "lucide-react";
import type { PromptDoc } from "@studio/ts-types/ir";
import { type ReactNode, useState } from "react";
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
  shortHash,
  variationSpec,
} from "@/lib/lab";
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
        Variation de {outputLabel(output.index, detail.n_outputs)} · {detail.n_outputs} sortie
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
              title="Sortie d’origine"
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

/**
 * The inspector (docs/plan.md S4): the selected output, its note and actions, and what made
 * it: the prompt sent, the references, the parameters, the exact provider request and its
 * sha256, and its lineage.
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
  /** « Animer cette image » (A): the composer opens on a video of this image (ST-11). */
  onAnimate?: (output: GenerationOutput) => void;
}) {
  const generation = useGeneration(output?.generation_id ?? null);
  if (!output) {
    return (
      <aside aria-label="Inspecteur" data-testid="inspector" className="p-4 text-sm text-ink-muted">
        Choisissez une sortie pour voir comment elle a été faite.
      </aside>
    );
  }
  const detail = generation.data?.id === output.generation_id ? generation.data : undefined;
  const model = detail ? (models.find((m) => m.backend_id === detail.backend_id) ?? null) : null;
  const total = detail?.n_outputs ?? output.index + 1;
  const action = (
    label: string,
    key: string,
    icon: ReactNode,
    onClick?: () => void,
    later?: string,
  ) => (
    <Button
      variant="outline"
      size="sm"
      onClick={onClick}
      disabled={!onClick}
      title={later ? `${label} : ${later}` : `${label} (${key})`}
      aria-keyshortcuts={key === "Espace" ? "Space" : key}
    >
      {icon}
      {label}
    </Button>
  );
  return (
    <aside
      aria-label="Inspecteur"
      data-testid="inspector"
      data-output-id={output.id}
      className="flex flex-col gap-3 p-4"
    >
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-sm font-semibold">{outputLabel(output.index, total)}</h2>
        <Rating value={output.rating} onChange={(r) => onRate(output, r)} />
      </div>
      <div className="flex flex-wrap gap-1.5" aria-label="Actions sur la sortie" role="group">
        {output.state !== "kept" &&
          action("Garder", "K", <Check aria-hidden="true" />, () => onKeep(output))}
        {output.state !== "rejected" &&
          action("Rejeter", "X", <X aria-hidden="true" />, () => onReject(output))}
        {action("Variation", "V", <Shuffle aria-hidden="true" />, () => onVariationOpen(true))}
        {onAnimate &&
          output.asset.kind === "image" &&
          action("Animer", "A", <Clapperboard aria-hidden="true" />, () => onAnimate(output))}
        {action("Ouvrir", "Espace", <Expand aria-hidden="true" />, () => onOpen(output))}
        {action(
          "Modifier une zone",
          "E",
          <SquareDashedMousePointer aria-hidden="true" />,
          undefined,
          "l’outil de zone arrive avec la visionneuse complète (L2-03)",
        )}
        {action(
          "Comparer",
          "C",
          <Columns2 aria-hidden="true" />,
          undefined,
          "la comparaison arrive avec le parcours guidé (L1-07)",
        )}
        {action(
          "Promouvoir en référence",
          "P",
          <ImageUp aria-hidden="true" />,
          undefined,
          "la promotion arrive avec la planche des références (L1-08)",
        )}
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
      <dl className="grid grid-cols-[auto_1fr] items-center gap-x-3 gap-y-1 text-xs">
        <dt className="text-ink-muted">Sortie</dt>
        <dd>
          <CopyHash
            value={output.asset.sha256}
            label="le SHA-256 de la sortie"
            testId="output-sha256"
          />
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
      </dl>
      {generation.isError && (
        <p role="alert" className="text-xs text-danger">
          {generation.error.message}
        </p>
      )}
      {detail && (
        <div className="flex flex-col">
          <Fold title="Prompt envoyé" testId="inspector-prompt">
            {detail.prompt_doc && (
              <PromptView prompt={detail.prompt_doc as PromptDoc} className="mb-2 text-xs" />
            )}
            <p className="font-mono text-[0.6875rem] whitespace-pre-wrap text-ink">
              {detail.prompt}
            </p>
          </Fold>
          <Fold
            title={`Références (${detail.spec.references.length})`}
            testId="inspector-references"
          >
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
                  <code className="ml-auto font-mono text-[0.6875rem]">
                    {shortHash(r.item.sha256)}
                  </code>
                </li>
              ))}
            </ol>
          </Fold>
          <Fold title="Paramètres" testId="inspector-params">
            <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5">
              <dt>Opération</dt>
              <dd className="text-ink">{detail.spec.operator}</dd>
              <dt>Sorties</dt>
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
          </div>
        </div>
      )}
    </aside>
  );
}
