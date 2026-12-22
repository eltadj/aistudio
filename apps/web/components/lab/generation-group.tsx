"use client";

import { Check, CircleAlert, Star, Wallet, X } from "lucide-react";
import type { MouseEvent } from "react";
import type { PromptDoc } from "@studio/ts-types/ir";
import { MediaCard } from "@/components/media/media-card";
import { PromptView } from "@/components/prompt/prompt-view";
import { CostChip } from "@/components/studio/cost-chip";
import { SELECTED_OUTLINE } from "@/components/studio/selected-mark";
import { Button } from "@/components/ui/button";
import { JOB_STATUS_LABELS } from "@/lib/jobs";
import {
  type Generation,
  type GenerationOutput,
  formatClock,
  isActive,
  outputMedia,
  paramsRatio,
  pendingOutputs,
  videoSummary,
} from "@/lib/lab";
import { formatDuration, mediaRatio } from "@/lib/media";
import { cn } from "@/lib/utils";

/** Narrowest tile of the gallery, by orientation: tiles fill the line at their real ratio. */
const TILES = {
  portrait: "grid-cols-[repeat(auto-fill,minmax(min(11rem,100%),1fr))]",
  landscape: "grid-cols-[repeat(auto-fill,minmax(min(17rem,100%),1fr))]",
} as const;

const OPERATOR_LABELS: Record<string, string> = {
  generate: "",
  variation: "Variation",
  edit: "Modification",
  continue: "Suite",
  upscale: "Agrandissement",
};

/** The mark an output's state shows on its thumbnail (also part of its accessible name). */
const STATE_MARKS: Record<string, string> = { kept: "Gardée", rejected: "Rejetée" };

/** The comparison checkbox of an output (journey step 4 → 5). */
export interface CompareToggle {
  picked: boolean;
  /** Four are picked already: another one cannot be added. */
  full: boolean;
  onToggle: () => void;
}

/** One output: its thumbnail at its real ratio, its state, keep and reject at hand. */
export function OutputCard({
  output,
  total,
  selected,
  picked = false,
  onSelect,
  onOpen,
  onKeep,
  onReject,
  src,
  compare,
}: {
  output: GenerationOutput;
  total: number;
  /** Shown in the inspector. */
  selected: boolean;
  /** In the global selection: Claude receives it with the next message. */
  picked?: boolean;
  /** ⌘ or Ctrl click adds to the selection, ⇧ click extends it (see `clickIntent`). */
  onSelect: (event: MouseEvent<HTMLButtonElement>) => void;
  onOpen: () => void;
  onKeep: () => void;
  onReject: () => void;
  /** The image to show in place of the stored one; a video's poster (the /dev/ui gallery). */
  src?: string;
  /** Offered in the journey: pick 2 to 4 outputs to compare. */
  compare?: CompareToggle;
}) {
  const stored = outputMedia(output, total);
  const item =
    src === undefined
      ? stored
      : stored.kind === "video"
        ? { ...stored, src: "", thumbSrc: src }
        : { ...stored, src, thumbSrc: null };
  return (
    <div
      data-testid="output-card"
      data-output-id={output.id}
      data-asset-id={output.asset.id}
      data-state={output.state}
      data-index={output.index}
      data-picked={picked}
      className={cn("group relative rounded-chip", (selected || picked) && SELECTED_OUTLINE)}
    >
      <button
        type="button"
        aria-label={[
          item.label,
          // The duration a video or a sound shows on its card is part of its name.
          item.kind === "image" ? null : formatDuration(item.durationMs),
          STATE_MARKS[output.state] ?? null,
        ]
          .filter(Boolean)
          .join(" ")}
        aria-pressed={selected}
        onClick={onSelect}
        onDoubleClick={onOpen}
        data-output-button=""
        className="block w-full rounded-chip focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
      >
        <MediaCard
          item={item}
          width={0}
          height={0}
          fluid
          overlay={
            output.state === "kept" ? (
              <span
                className="absolute top-1 left-1 inline-flex items-center gap-0.5 rounded-chip bg-canvas/85 px-1.5 py-0.5 text-[0.6875rem] text-approved"
                data-testid="kept-mark"
              >
                <Star aria-hidden="true" className="size-3 fill-current" />
                {STATE_MARKS.kept}
              </span>
            ) : output.state === "rejected" ? (
              <span className="absolute top-1 left-1 inline-flex items-center gap-0.5 rounded-chip bg-canvas/85 px-1.5 py-0.5 text-[0.6875rem] text-danger">
                <X aria-hidden="true" className="size-3" />
                {STATE_MARKS.rejected}
              </span>
            ) : undefined
          }
        />
      </button>
      {compare && (
        <label
          className={cn(
            "absolute bottom-1.5 left-1.5 inline-flex items-center gap-1.5 rounded-chip bg-canvas/85 px-2 py-1 text-xs text-ink",
            !compare.picked && compare.full && "opacity-60",
          )}
          title={
            !compare.picked && compare.full ? "Quatre images au plus" : "Sélectionner pour comparer"
          }
        >
          <input
            type="checkbox"
            checked={compare.picked}
            disabled={!compare.picked && compare.full}
            onChange={compare.onToggle}
            aria-label={`Comparer ${item.label}`}
            data-testid="compare-toggle"
            className="size-3.5 accent-current"
          />
          Comparer
        </label>
      )}
      <div
        className={cn(
          "absolute top-1.5 right-1.5 flex gap-1 opacity-0 transition-opacity group-focus-within:opacity-100 group-hover:opacity-100",
          selected && "opacity-100",
        )}
      >
        {output.state !== "kept" && (
          <Button
            variant="outline"
            size="icon-xs"
            className="size-8 rounded-chip bg-canvas/85 [&_svg]:size-4"
            aria-label={`Garder ${item.label}`}
            title="Garder (K)"
            onClick={onKeep}
          >
            <Check aria-hidden="true" />
          </Button>
        )}
        {output.state !== "rejected" && (
          <Button
            variant="outline"
            size="icon-xs"
            className="size-8 rounded-chip bg-canvas/85 [&_svg]:size-4"
            aria-label={`Rejeter ${item.label}`}
            title="Rejeter (X)"
            onClick={onReject}
          >
            <X aria-hidden="true" />
          </Button>
        )}
      </div>
    </div>
  );
}

const UNEXPECTED = {
  title: "le fournisseur a donné une réponse inattendue.",
  hint: "Relancez. Si cela se répète, transmettez le détail technique.",
};

function StatusLine({ generation }: { generation: Generation }) {
  const g = generation;
  if (g.status === "failed" || g.status === "budget_blocked") {
    const budget = g.status === "budget_blocked";
    const Icon = budget ? Wallet : CircleAlert;
    // A budget message is the studio's own words; an unknown refusal of a provider is not, it
    // stays folded (ST-24).
    const explained = g.error?.title ?? (budget ? null : UNEXPECTED.title);
    const hint = g.error?.hint ?? (g.error && !budget && !g.error.title ? UNEXPECTED.hint : null);
    return (
      <div role="status" data-testid="generation-failure" className="flex flex-col gap-1 text-xs">
        <p className={cn("flex items-center gap-1.5", budget ? "text-cost" : "text-danger")}>
          <Icon aria-hidden="true" className="size-3.5 shrink-0" />
          {JOB_STATUS_LABELS[g.status]}
          {g.error ? ` : ${explained ?? g.error.message}` : ""}
        </p>
        {hint && (
          <p data-testid="generation-failure-hint" className="pl-5 text-ink">
            {hint}
          </p>
        )}
        {explained && g.error && (
          <details className="pl-5 text-ink-muted">
            <summary className="cursor-pointer select-none">Détail technique</summary>
            <p className="mt-1 break-words font-mono text-[0.6875rem]">{g.error.message}</p>
          </details>
        )}
      </div>
    );
  }
  if (!isActive(g)) return null;
  const done = g.outputs.length;
  return (
    <p role="status" className="flex items-center gap-2 text-xs text-ink-muted">
      <span className="relative h-1 w-24 overflow-hidden rounded-full bg-raised">
        <span
          className={cn(
            "absolute inset-y-0 left-0 rounded-full bg-ink-muted",
            done === 0 && "w-1/3 animate-pulse",
          )}
          style={done ? { width: `${(done / g.n_outputs) * 100}%` } : undefined}
        />
      </span>
      {JOB_STATUS_LABELS[g.status]} · {done}/{g.n_outputs}
    </p>
  );
}

/**
 * A generation in the gallery (docs/plan.md S4): what was asked (prompt with its mentions,
 * model, cost, time), its state, then its outputs; places still waiting show as skeletons.
 */
export function GenerationGroup({
  generation,
  selectedOutput,
  isPicked,
  modelName,
  onSelect,
  onOpen,
  onKeep,
  onReject,
  mediaSrc,
  compareOf,
}: {
  generation: Generation;
  selectedOutput: string | null;
  /** Whether an output is in the global selection. */
  isPicked?: (output: GenerationOutput) => boolean;
  modelName: string;
  onSelect: (output: GenerationOutput, event: MouseEvent<HTMLButtonElement>) => void;
  onOpen: (output: GenerationOutput) => void;
  onKeep: (output: GenerationOutput) => void;
  onReject: (output: GenerationOutput) => void;
  /** Images to show in place of the stored ones (the /dev/ui gallery). */
  mediaSrc?: (output: GenerationOutput) => string;
  /** The comparison checkbox of each output (journey only). */
  compareOf?: (output: GenerationOutput) => CompareToggle | undefined;
}) {
  const g = generation;
  const waiting = pendingOutputs(g);
  const first = g.outputs[0];
  // Outputs still awaited take the ratio the parameters announce (a 16:9 video, a portrait).
  const ratio = first
    ? mediaRatio(outputMedia(first, g.n_outputs))
    : (paramsRatio(g.params ?? {}) ?? 3 / 4);
  const video = g.media === "video" ? videoSummary(g.params ?? {}) : null;
  const settled = g.status === "completed";
  const operator = OPERATOR_LABELS[g.operator] ?? g.operator;
  return (
    <article
      aria-label={`Génération de ${formatClock(g.created_at)}`}
      data-testid="generation-group"
      data-generation-id={g.id}
      data-status={g.status}
      data-media={g.media}
      className="flex flex-col gap-2.5"
    >
      <header className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-ink-muted">
        {operator && (
          <span className="rounded-chip border border-line px-1.5 leading-5">{operator}</span>
        )}
        <div className="min-w-0 flex-1 truncate" data-slot="generation-prompt">
          {g.prompt_doc ? (
            <PromptView
              prompt={g.prompt_doc as PromptDoc}
              className="inline truncate text-xs text-ink"
            />
          ) : (
            <span className="text-ink">{g.prompt || "—"}</span>
          )}
        </div>
        {video && (
          <span className="tabular-nums" data-testid="generation-video">
            {video}
          </span>
        )}
        {isActive(g) || settled || g.cost_usd > 0 ? (
          <CostChip
            usd={isActive(g) ? g.estimated_usd : g.cost_usd}
            state={isActive(g) ? "estimate" : "settled"}
          />
        ) : (
          <span data-testid="generation-unpaid">Rien de réglé</span>
        )}
        <time dateTime={g.created_at} title={modelName} className="tabular-nums">
          {formatClock(g.created_at)}
        </time>
      </header>
      <StatusLine generation={g} />
      {(g.outputs.length > 0 || waiting > 0) && (
        <ul
          className={cn("grid gap-3", ratio > 1 ? TILES.landscape : TILES.portrait)}
          aria-label="Images"
        >
          {g.outputs.map((o) => (
            <li key={o.id}>
              <OutputCard
                output={o}
                total={g.n_outputs}
                selected={selectedOutput === o.id}
                picked={isPicked?.(o) ?? false}
                onSelect={(event) => onSelect(o, event)}
                onOpen={() => onOpen(o)}
                onKeep={() => onKeep(o)}
                onReject={() => onReject(o)}
                src={mediaSrc?.(o)}
                compare={compareOf?.(o)}
              />
            </li>
          ))}
          {Array.from({ length: waiting }, (_, i) => (
            <li key={`waiting-${i}`} aria-hidden="true">
              <div
                data-testid="output-skeleton"
                className="animate-pulse rounded-chip bg-raised"
                style={{ aspectRatio: String(ratio) }}
              />
            </li>
          ))}
        </ul>
      )}
    </article>
  );
}
