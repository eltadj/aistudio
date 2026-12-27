"use client";

import {
  ArrowLeft,
  Check,
  Crown,
  Maximize2,
  Minus,
  Pencil,
  Plus,
  RotateCcw,
  Shuffle,
  SplitSquareHorizontal,
  X,
} from "lucide-react";
import { type PointerEvent, useRef, useState } from "react";
import { Zoomable } from "@/components/media/zoomable";
import { Button } from "@/components/ui/button";
import { assetContentUrl } from "@/lib/browser-api";
import { versionValues } from "@/lib/studio-model";
import { useImageModel } from "@/lib/studio-model-queries";
import { COMPARE_MIN, editSpec } from "@/lib/journey";
import {
  type Generation,
  type GenerationOutput,
  type GenerationSpec,
  type Model,
  outputLabel,
  outputMedia,
  variationSpec,
} from "@/lib/lab";
import {
  type GenerationDetailData,
  useEstimate,
  useGeneration,
  useLaunch,
} from "@/lib/lab-queries";
import { clampZoom, nextZoom } from "@/lib/media";
import { cn } from "@/lib/utils";
import { useViewer } from "@/lib/viewer";
import { ImageModelButton } from "../studio-model";
import { LaunchButton } from "../launch-button";

export interface CompareItem {
  output: GenerationOutput;
  total: number;
}

const PANE_HEIGHT = 420;

interface View {
  zoom: number;
  x: number;
  y: number;
}

const RESET: View = { zoom: 1, x: 0, y: 0 };

/** The picture of a pane, moved by the shared zoom and pan. */
function Picture({
  item,
  view,
  clip,
  testId,
  src,
}: {
  item: CompareItem;
  view: View;
  /** Percent of the width shown from the left (the A/B wipe), else whole. */
  clip?: number;
  testId?: string;
  /** The image to show in place of the stored one (the /dev/ui gallery). */
  src?: string;
}) {
  const a = item.output.asset;
  return (
    // eslint-disable-next-line @next/next/no-img-element -- presigned media URLs at their ratio
    <img
      src={src ?? assetContentUrl(a.id)}
      alt={outputLabel(item.output.index, item.total)}
      draggable={false}
      data-testid={testId}
      data-asset-id={a.id}
      data-sha256={a.sha256}
      className="absolute inset-0 h-full w-full object-contain select-none"
      style={{
        transform: `translate(${view.x}px, ${view.y}px) scale(${view.zoom})`,
        clipPath: clip === undefined ? undefined : `inset(0 ${100 - clip}% 0 0)`,
      }}
    />
  );
}

/** Drag to pan every pane at once while zoomed. */
function usePan(view: View, setView: (view: View) => void) {
  const start = useRef<{ x: number; y: number; view: View } | null>(null);
  return {
    onPointerDown: (event: PointerEvent<HTMLDivElement>) => {
      if (view.zoom <= 1) return;
      event.currentTarget.setPointerCapture(event.pointerId);
      start.current = { x: event.clientX, y: event.clientY, view };
    },
    onPointerMove: (event: PointerEvent<HTMLDivElement>) => {
      const s = start.current;
      if (!s) return;
      setView({ ...s.view, x: s.view.x + event.clientX - s.x, y: s.view.y + event.clientY - s.y });
    },
    onPointerUp: () => {
      start.current = null;
    },
  };
}

/** An edit or a variation of a concept by the studio's image model: its estimate before launch. */
function ChildLaunch({
  kind,
  item,
  explorationId,
  models,
  onLaunched,
  onClose,
}: {
  kind: "edit" | "variation";
  item: CompareItem;
  explorationId: string;
  models: readonly Model[];
  onLaunched: (generation: Generation) => void;
  onClose: () => void;
}) {
  const generation = useGeneration(item.output.generation_id);
  const detail: GenerationDetailData | undefined =
    generation.data?.id === item.output.generation_id ? generation.data : undefined;
  const { model, manner } = useImageModel(models, kind);
  const [instruction, setInstruction] = useState("");
  const [confirming, setConfirming] = useState(false);
  let spec: GenerationSpec | null = null;
  if (detail && model) {
    const source = item.output.asset;
    const values = versionValues(detail.spec, model, kind, source, manner);
    if (kind === "variation") spec = variationSpec(detail.spec, model, source.id, values);
    else if (instruction.trim())
      spec = editSpec(detail.spec, model, source.id, instruction, values);
  }
  const estimate = useEstimate(spec);
  const launch = useLaunch();
  const send = (confirmUsd: number | null) =>
    spec &&
    detail &&
    launch.mutate(
      {
        exploration_id: explorationId,
        spec_draft: spec,
        prompt_doc: detail.prompt_doc,
        confirm_usd: confirmUsd,
        parent_generation_id: detail.id,
        source_output_id: item.output.id,
      },
      {
        onSettled: () => setConfirming(false),
        onSuccess: (g) => {
          onLaunched(g);
          onClose();
        },
      },
    );
  const reason = !detail
    ? "Chargement…"
    : !model
      ? kind === "edit"
        ? "Aucun modèle d’image disponible ne fait de modifications."
        : "Aucun modèle d’image disponible ne fait de variations."
      : kind === "edit" && !instruction.trim()
        ? "Écrivez la modification voulue."
        : estimate.isError
          ? estimate.error.message
          : null;
  return (
    <div
      className="flex flex-col gap-2 rounded-chip border border-line bg-raised p-2"
      data-testid={kind === "edit" ? "concept-edit" : "concept-variation"}
    >
      {kind === "edit" ? (
        <label className="flex flex-col gap-1 text-xs text-ink-muted">
          Modification de l’image entière
          <textarea
            rows={2}
            value={instruction}
            onChange={(event) => setInstruction(event.target.value)}
            placeholder="oreilles plus pointues, pull plus foncé…"
            className="rounded-chip border border-line-strong bg-panel px-2 py-1 text-sm text-ink placeholder:text-ink-muted"
          />
        </label>
      ) : (
        <span className="text-xs text-ink">
          Variations de {outputLabel(item.output.index, item.total)} · mêmes références
        </span>
      )}
      <ImageModelButton models={models} operator={kind} />
      <LaunchButton
        label={kind === "edit" ? "Lancer la modification" : "Lancer les variations"}
        testId={kind === "edit" ? "launch-edit" : "launch-variation"}
        estimate={spec ? estimate.data : undefined}
        estimating={spec !== null && estimate.isFetching}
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

/**
 * Steps 5 and 6, Comparer and choisir (docs/plan.md 17.7): two to four concepts side by side
 * with one zoom and one pan for all, an A/B wipe for two; under each, keep or reject,
 * « Choisir ce concept », « Modifier… » (an instruction for the whole image) and
 * « Variations », each with its estimate. Zone edits arrive with the full viewer (L2-03).
 */
export function CompareStep({
  items,
  missing,
  conceptAssetId,
  explorationId,
  models,
  disabled,
  choosing,
  onKeep,
  onReject,
  onRemove,
  onChoose,
  onLaunched,
  onBack,
  srcOf,
}: {
  items: CompareItem[];
  /** Outputs picked that are no longer in the gallery (rejected, older). */
  missing: number;
  conceptAssetId: string | null;
  explorationId: string;
  models: readonly Model[];
  disabled: boolean;
  choosing: string | null;
  onKeep: (output: GenerationOutput) => void;
  onReject: (output: GenerationOutput) => void;
  onRemove: (output: GenerationOutput) => void;
  onChoose: (output: GenerationOutput) => void;
  onLaunched: (generation: Generation) => void;
  onBack: () => void;
  /** Images to show in place of the stored ones (the /dev/ui gallery). */
  srcOf?: (output: GenerationOutput) => string;
}) {
  // The viewer walks the concepts compared, with the same decisions (ST-18).
  const openViewer = useViewer(
    items.map((i) => {
      const media = outputMedia(i.output, i.total);
      const own = srcOf?.(i.output);
      return own ? { ...media, src: own, thumbSrc: own } : media;
    }),
    (shown, close) => {
      const found = items.find((i) => i.output.id === shown.id)?.output;
      if (!found) return null;
      const chosen = conceptAssetId === found.asset.id;
      return (
        <div className="flex items-center gap-1" role="group" aria-label="Décision">
          <Button
            size="sm"
            data-testid="viewer-choose"
            disabled={disabled || chosen || choosing !== null}
            onClick={() => {
              close();
              onChoose(found);
            }}
          >
            <Crown aria-hidden="true" />
            {chosen ? "Choisi" : "Choisir ce concept"}
          </Button>
          {found.state !== "kept" && (
            <Button
              size="sm"
              variant="outline"
              data-testid="viewer-keep"
              onClick={() => onKeep(found)}
            >
              <Check aria-hidden="true" />
              Garder
            </Button>
          )}
          {found.state !== "rejected" && (
            <Button
              size="sm"
              variant="outline"
              data-testid="viewer-reject"
              onClick={() => onReject(found)}
            >
              <X aria-hidden="true" />
              Rejeter
            </Button>
          )}
        </div>
      );
    },
  );
  const openAll = (item: CompareItem) => openViewer(items.indexOf(item));

  const [view, setView] = useState<View>(RESET);
  const [wipe, setWipe] = useState(false);
  const [split, setSplit] = useState(50);
  const [panel, setPanel] = useState<{ id: string; kind: "edit" | "variation" } | null>(null);
  const pan = usePan(view, setView);
  const zoomBy = (direction: 1 | -1) =>
    setView((v) => {
      const zoom = clampZoom(nextZoom(v.zoom, direction));
      return zoom === 1 ? RESET : { ...v, zoom };
    });

  if (items.length < COMPARE_MIN) {
    return (
      <section
        aria-label="Comparer"
        data-testid="compare-step"
        className="flex flex-col items-start gap-3 rounded-card border border-dashed border-line p-6"
      >
        <p className="text-sm text-ink-muted">
          Cochez « Comparer » sur 2 à 4 images pour les voir côte à côte.
          {missing > 0 && ` ${missing} sortie(s) choisie(s) ne sont plus dans la galerie.`}
        </p>
        <Button variant="outline" onClick={onBack}>
          <ArrowLeft aria-hidden="true" />
          Choisir des concepts
        </Button>
      </section>
    );
  }

  const ab = wipe && items.length === 2;
  return (
    <section
      aria-label="Comparer"
      data-testid="compare-step"
      data-count={items.length}
      className="flex flex-col gap-3"
    >
      <header className="flex flex-wrap items-center gap-2">
        <h2 className="mr-auto text-lg font-semibold">Laquelle garder ?</h2>
        <div role="group" aria-label="Zoom synchronisé" className="flex items-center gap-1">
          <Button
            variant="outline"
            size="icon"
            aria-label="Dézoomer"
            disabled={view.zoom <= 1}
            onClick={() => zoomBy(-1)}
          >
            <Minus aria-hidden="true" />
          </Button>
          <span className="w-12 text-center text-xs tabular-nums" data-testid="compare-zoom">
            {Math.round(view.zoom * 100)} %
          </span>
          <Button
            variant="outline"
            size="icon"
            aria-label="Zoomer"
            data-testid="compare-zoom-in"
            onClick={() => zoomBy(1)}
          >
            <Plus aria-hidden="true" />
          </Button>
          <Button
            variant="ghost"
            size="icon"
            aria-label="Taille d’origine"
            disabled={view.zoom === 1}
            onClick={() => setView(RESET)}
          >
            <RotateCcw aria-hidden="true" />
          </Button>
        </div>
        {items.length === 2 && (
          <Button
            variant="outline"
            size="sm"
            aria-pressed={wipe}
            data-testid="compare-ab"
            onClick={() => setWipe((w) => !w)}
          >
            <SplitSquareHorizontal aria-hidden="true" />
            Volet A/B
          </Button>
        )}
        <Button variant="ghost" size="sm" onClick={onBack}>
          <ArrowLeft aria-hidden="true" />
          Concepts
        </Button>
      </header>
      {ab ? (
        <div className="flex flex-col gap-2">
          <div
            className="relative overflow-hidden rounded-card border border-line bg-canvas"
            style={{ height: PANE_HEIGHT, cursor: view.zoom > 1 ? "grab" : undefined }}
            data-testid="compare-wipe"
            {...pan}
          >
            <Picture item={items[1]!} view={view} src={srcOf?.(items[1]!.output)} />
            <Picture item={items[0]!} view={view} clip={split} src={srcOf?.(items[0]!.output)} />
            <span
              aria-hidden="true"
              className="absolute inset-y-0 w-px bg-ink"
              style={{ left: `${split}%` }}
            />
          </div>
          <input
            type="range"
            min={0}
            max={100}
            value={split}
            onChange={(event) => setSplit(Number(event.target.value))}
            aria-label={`Volet entre ${outputLabel(items[0]!.output.index, items[0]!.total)} et ${outputLabel(items[1]!.output.index, items[1]!.total)}`}
          />
        </div>
      ) : null}
      <ul
        className={cn("grid gap-3", ab && "hidden")}
        style={{ gridTemplateColumns: `repeat(${items.length}, minmax(0, 1fr))` }}
        aria-label="Concepts comparés"
      >
        {items.map((item) => {
          const o = item.output;
          const chosen = conceptAssetId === o.asset.id;
          return (
            <li
              key={o.id}
              data-testid="compare-pane"
              data-output-id={o.id}
              data-state={o.state}
              data-chosen={chosen || undefined}
              className="flex min-w-0 flex-col gap-2"
            >
              <div
                className={cn(
                  "relative overflow-hidden rounded-card border bg-canvas",
                  chosen ? "border-approved" : "border-line",
                )}
                style={{ height: PANE_HEIGHT, cursor: view.zoom > 1 ? "grab" : undefined }}
                {...pan}
              >
                <Picture item={item} view={view} testId="compare-image" src={srcOf?.(o)} />
                <span className="absolute top-1 left-1 rounded-chip bg-canvas/85 px-1.5 py-0.5 text-[0.6875rem] text-ink">
                  {outputLabel(o.index, item.total)}
                  {o.state === "kept" && " · gardée"}
                  {o.state === "rejected" && " · rejetée"}
                </span>
                {chosen && (
                  <span className="absolute top-1 right-1 inline-flex items-center gap-1 rounded-chip bg-canvas/85 px-1.5 py-0.5 text-[0.6875rem] text-approved">
                    <Crown aria-hidden="true" className="size-3" />
                    Concept choisi
                  </span>
                )}
                <Zoomable
                  label={outputLabel(o.index, item.total)}
                  onOpen={() => openAll(item)}
                  className="absolute right-1 bottom-1 rounded-chip bg-canvas/85 p-1 text-ink-muted hover:text-ink"
                >
                  <Maximize2 aria-hidden="true" className="size-4" />
                </Zoomable>
              </div>
              <div className="flex flex-wrap gap-1.5">
                <Button
                  size="sm"
                  data-testid="choose-concept"
                  disabled={disabled || chosen || choosing !== null}
                  onClick={() => onChoose(o)}
                >
                  <Crown aria-hidden="true" />
                  {choosing === o.id ? "Choix…" : chosen ? "Choisi" : "Choisir ce concept"}
                </Button>
                {o.state !== "kept" && (
                  <Button
                    variant="outline"
                    size="sm"
                    aria-label={`Garder ${outputLabel(o.index, item.total)}`}
                    onClick={() => onKeep(o)}
                  >
                    <Check aria-hidden="true" />
                    Garder
                  </Button>
                )}
                {o.state !== "rejected" && (
                  <Button
                    variant="outline"
                    size="sm"
                    aria-label={`Rejeter ${outputLabel(o.index, item.total)}`}
                    onClick={() => onReject(o)}
                  >
                    <X aria-hidden="true" />
                    Rejeter
                  </Button>
                )}
                <Button
                  variant="outline"
                  size="sm"
                  disabled={disabled}
                  aria-expanded={panel?.id === o.id && panel.kind === "edit"}
                  onClick={() => setPanel({ id: o.id, kind: "edit" })}
                >
                  <Pencil aria-hidden="true" />
                  Modifier…
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={disabled}
                  aria-expanded={panel?.id === o.id && panel.kind === "variation"}
                  onClick={() => setPanel({ id: o.id, kind: "variation" })}
                >
                  <Shuffle aria-hidden="true" />
                  Variations
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  aria-label={`Retirer ${outputLabel(o.index, item.total)} de la comparaison`}
                  onClick={() => onRemove(o)}
                >
                  Retirer
                </Button>
              </div>
              {panel?.id === o.id && (
                <ChildLaunch
                  key={panel.kind}
                  kind={panel.kind}
                  item={item}
                  explorationId={explorationId}
                  models={models}
                  onLaunched={onLaunched}
                  onClose={() => setPanel(null)}
                />
              )}
            </li>
          );
        })}
      </ul>
      {missing > 0 && (
        <p className="text-xs text-ink-muted">
          {missing} sortie(s) choisie(s) ne sont plus dans la galerie chargée.
        </p>
      )}
    </section>
  );
}
