"use client";

import {
  AlertTriangle,
  ArrowLeft,
  Ban,
  Check,
  Images,
  Pause,
  Play,
  Plus,
  RefreshCw,
  X,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Zoomable } from "@/components/media/zoomable";
import { CostChip } from "@/components/studio/cost-chip";
import { TagChip } from "@/components/studio/tag-chip";
import { Thumb } from "@/components/studio/thumb";
import { Button } from "@/components/ui/button";
import { useScreenContext } from "@/components/selection-provider";
import { mediaSelection } from "@/lib/selection";
import { useCapsuleBoard } from "@/lib/capsule-queries";
import { assetContentUrl } from "@/lib/browser-api";
import { formatUsd, formatYaw } from "@/lib/format";
import {
  type CellState,
  ISSUE_TEXT,
  type OldSheetImage,
  type SheetBoard,
  type SheetCellView,
  type SheetSet,
  type SheetSetRequest,
  outputIssues,
  sheetBoard,
  withReferences,
  sheetProgress,
  sheetRequest,
  tickedTotal,
  unkeptRequest,
  datedCells,
} from "@/lib/journey";
import {
  type CellTarget,
  cellCheckIssues,
  isConflict,
  useApproveCell,
  useChooseCell,
  useClearCell,
  useLaunchSheet,
  useSheetChoices,
  useSheetEstimate,
  useSheetSignal,
} from "@/lib/journey-queries";
import {
  type Exploration,
  type Generation,
  type GenerationOutput,
  type Model,
  assetMedia,
  modelLabel,
} from "@/lib/lab";
import { mediaRatio } from "@/lib/media";
import { cn } from "@/lib/utils";
import { isTypingTarget } from "@/lib/shortcuts";
import { useViewer, useViewerStore } from "@/lib/viewer";
import { LaunchButton } from "../launch-button";
import { NextSlot } from "./next-slot";

/** Sets ticked when the step opens, if the kind has them (docs/plan.md S5 wireframe). */
const DEFAULT_SETS = ["views", "expressions", "perspectives", "elements"];
/** Free cells a set takes (`SheetSetRequest.extra`). */
const MAX_EXTRA = 6;
/** What a person types to add a cell, by the set's free field. */
const FREE_PLACEHOLDERS: Record<string, string> = {
  expression: "expression libre",
  pose: "pose libre",
  element: "nommer un élément fixe",
};

const STATE_LABELS: Record<CellState, string> = {
  waiting: "En attente",
  running: "En cours",
  done: "Prête",
  failed: "Échec",
  cancelled: "Annulée",
};

/** What one cell costs with this model: the set's estimate over its preset cells. */
export function cellPrices(prices: readonly SheetSet[], available: readonly SheetSet[]) {
  const out: Record<string, number> = {};
  for (const p of prices) {
    const cells = available.find((a) => a.set === p.set)?.cells.length ?? p.cells.length;
    if (p.estimated_usd !== null && p.estimated_usd !== undefined && cells > 0)
      out[p.set] = p.estimated_usd / cells;
  }
  return out;
}

function requestUsd(request: readonly SheetSetRequest[], perCell: Record<string, number>) {
  let usd = 0;
  for (const r of request) {
    const price = perCell[r.set];
    if (price === undefined) return null;
    usd += price * (r.only?.length ?? 0);
  }
  return usd;
}

/** Keeping, replacing, regenerating a cell; absent in the gallery's read-only demos. */
export interface CellActions {
  keep: (cell: CellTarget, output: GenerationOutput, generation: Generation | null) => void;
  /** Keep and approve as a reference of the character, one gesture (ST-15); absent when the
   * exploration works on no character. */
  approve?: (cell: CellTarget, output: GenerationOutput, generation: Generation | null) => void;
  clear: (cell: CellTarget) => void;
  regenerate?: (cell: SheetCellView) => void;
  replace: (cell: SheetCellView) => void;
  /** Per set: one cell's estimate, shown on « Régénérer ». */
  cellUsd: Record<string, number>;
  busy: boolean;
}

/** What a cell shows of its place in the work: the word under its image, and its colour. */
function cellStatus(cell: SheetCellView): { text: string; tone: string } | null {
  if (cell.state === "waiting" || cell.state === "running") {
    return {
      text: cell.output ? "nouvelle version" : STATE_LABELS[cell.state],
      tone: "text-ink-muted",
    };
  }
  if (!cell.output) return { text: STATE_LABELS[cell.state], tone: "text-danger" };
  if (cell.reference === "approved") return null; // the green check says it
  if (cell.issues.length > 0) return { text: "à vérifier", tone: "text-candidate" };
  return { text: "à valider", tone: "text-candidate" };
}

/**
 * One cell of the sheet: its image as wide as its place, its name, where it stands. A click
 * puts it on the stage; the check validates it at once (ST-21).
 */
function Cell({
  cell,
  src,
  actions,
  current,
  onSelect,
}: {
  cell: SheetCellView;
  src?: string;
  actions?: CellActions;
  /** On the stage. */
  current: boolean;
  onSelect: () => void;
}) {
  const o = cell.output;
  const ratio = cellRatio(cell);
  const yaw = cell.attrs.view_yaw;
  const making = cell.state === "waiting" || cell.state === "running";
  const status = cellStatus(cell);
  const approved = cell.reference === "approved";
  return (
    <li
      data-testid="sheet-cell"
      data-state={cell.state}
      data-set={cell.set}
      data-key={cell.key}
      data-output-id={o?.id}
      data-chosen={cell.chosen ? "true" : "false"}
      data-reference={cell.reference ?? undefined}
      data-issues={cell.issues.join(" ") || undefined}
      data-versions={cell.versions.length}
      data-yaw={yaw ?? undefined}
      className="group relative flex min-w-0 flex-col gap-1.5"
    >
      <button
        type="button"
        aria-pressed={current}
        aria-label={`Voir ${cell.label}`}
        title={yaw !== null && yaw !== undefined ? formatYaw(yaw) : undefined}
        onClick={onSelect}
        data-testid="cell-select"
        style={{ aspectRatio: String(ratio) }}
        className={cn(
          "relative block w-full overflow-hidden rounded-chip bg-raised outline-offset-2",
          current && "outline-2 outline-ink",
          making && !o && "animate-pulse motion-reduce:animate-none",
        )}
      >
        {o && (
          <Thumb
            src={src ?? assetContentUrl(o.asset.thumbnail_asset_id ?? o.asset.id)}
            alt={cell.label}
            seed={o.id}
            ratio={String(ratio)}
            rounded="rounded-none"
            className={cn("size-full object-contain", making && "opacity-40")}
          />
        )}
        {!o && !making && (
          <AlertTriangle
            aria-hidden="true"
            className="absolute inset-0 m-auto size-6 text-danger"
          />
        )}
      </button>
      {approved ? (
        <span
          className="pointer-events-none absolute top-1.5 right-1.5 flex size-6 items-center justify-center rounded-full bg-approved text-canvas"
          data-testid="cell-reference"
        >
          <Check aria-hidden="true" className="size-4" strokeWidth={3} />
          <span className="sr-only">Validée</span>
        </span>
      ) : (
        o &&
        actions?.approve && (
          <button
            type="button"
            aria-label={`Valider ${cell.label}`}
            title="Valider cette image"
            disabled={actions.busy || making}
            onClick={() => actions.approve?.({ set: cell.set, cell: cell.key }, o, cell.generation)}
            className="absolute top-1.5 right-1.5 flex size-8 items-center justify-center rounded-full bg-canvas/85 text-ink opacity-0 transition-opacity group-focus-within:opacity-100 group-hover:opacity-100 hover:bg-approved hover:text-canvas disabled:hidden"
          >
            <Check aria-hidden="true" className="size-4" />
          </button>
        )
      )}
      <span className="flex flex-wrap items-baseline justify-between gap-x-2 text-sm leading-tight">
        <span className="first-letter:uppercase">{cell.label}</span>
        {status && (
          <span className={cn("text-xs", status.tone)} data-testid="cell-status">
            {status.text}
          </span>
        )}
      </span>
    </li>
  );
}

function cellRatio(cell: SheetCellView): number {
  const o = cell.output;
  return o ? mediaRatio({ kind: "image", width: o.asset.width, height: o.asset.height }) : 3 / 4;
}

/** The chosen cell, large, with its actions by name and its earlier versions (ST-21). */
function CellStage({
  cell,
  srcOf,
  actions,
  onOpen,
}: {
  cell: SheetCellView;
  srcOf?: (output: GenerationOutput) => string | undefined;
  actions?: CellActions;
  /** Opens the viewer on this cell, among the sheet's (ST-18). */
  onOpen: () => void;
}) {
  const o = cell.output;
  const making = cell.state === "waiting" || cell.state === "running";
  const target = { set: cell.set, cell: cell.key };
  const price = actions?.cellUsd[cell.set];
  const free = cell.key.startsWith("free_");
  const failure = !o && !making ? cell.generation?.error : null;
  return (
    <section
      aria-label={cell.label}
      data-testid="cell-stage"
      data-key={cell.key}
      data-output-id={o?.id}
      className="flex flex-col gap-3"
    >
      <div
        className="relative flex max-h-[46vh] w-full items-center justify-center overflow-hidden rounded-card bg-panel"
        style={{ aspectRatio: String(cellRatio(cell)) }}
      >
        {o ? (
          <Zoomable label={cell.label} onOpen={onOpen} className="size-full">
            {/* eslint-disable-next-line @next/next/no-img-element -- presigned media URLs */}
            <img
              src={srcOf?.(o) ?? assetContentUrl(o.asset.id)}
              alt=""
              data-testid="cell-stage-image"
              draggable={false}
              className="size-full object-contain"
            />
          </Zoomable>
        ) : making ? (
          <p className="text-sm text-ink-muted">{STATE_LABELS[cell.state]}…</p>
        ) : (
          <div className="flex flex-col items-center gap-2 p-6 text-center" role="status">
            <AlertTriangle aria-hidden="true" className="size-7 text-danger" />
            <p className="text-sm font-medium">
              {failure?.title ?? failure?.message ?? STATE_LABELS[cell.state]}
            </p>
            {failure?.hint && <p className="text-sm text-ink-muted">{failure.hint}</p>}
          </div>
        )}
      </div>
      <div className="flex items-baseline justify-between gap-2">
        <h3 className="text-base font-semibold first-letter:uppercase">{cell.label}</h3>
        {cell.reference === "approved" ? (
          <span className="text-sm text-approved">Validée</span>
        ) : cell.chosen ? (
          <span className="text-sm text-ink-muted" data-testid="cell-kept">
            Gardée pour cette case
          </span>
        ) : null}
      </div>
      {cell.issues.length > 0 && (
        <ul className="flex flex-col gap-1 text-sm text-candidate" data-testid="cell-issues">
          {cell.issues.map((i) => (
            <li key={i}>{ISSUE_TEXT[i]}</li>
          ))}
        </ul>
      )}
      {actions && (
        <div className="flex flex-wrap gap-2" role="group" aria-label={`Actions sur ${cell.label}`}>
          {o && actions.approve && cell.reference !== "approved" && (
            <Button
              data-testid="stage-approve"
              title="Valider (A)"
              aria-keyshortcuts="A"
              disabled={actions.busy || making}
              onClick={() => actions.approve?.(target, o, cell.generation)}
            >
              <Check aria-hidden="true" />
              Valider
            </Button>
          )}
          {actions.regenerate && !free && (
            <Button
              variant="outline"
              data-testid="stage-regenerate"
              title={
                price === undefined
                  ? "Refaire cette image"
                  : `Refaire cette image : environ ${formatUsd(price)}`
              }
              disabled={actions.busy || making || price === undefined}
              onClick={() => actions.regenerate?.(cell)}
            >
              <RefreshCw aria-hidden="true" />
              Refaire
              {price !== undefined && <CostChip usd={price} state="estimate" />}
            </Button>
          )}
          <Button
            variant="outline"
            data-testid="stage-replace"
            title="Prendre une autre image de l’exploration"
            disabled={actions.busy}
            onClick={() => actions.replace(cell)}
          >
            <Images aria-hidden="true" />
            Remplacer
          </Button>
          {cell.chosen && (
            <Button
              variant="ghost"
              data-testid="stage-clear"
              title="Revenir à la dernière image faite pour cette case"
              disabled={actions.busy}
              onClick={() => actions.clear(target)}
            >
              <X aria-hidden="true" />
              Ne plus valider
            </Button>
          )}
        </div>
      )}
      {actions && cell.versions.length > 1 && (
        <div className="flex flex-col gap-1.5">
          <span className="text-xs text-ink-muted">{cell.versions.length} versions</span>
          <ul className="flex flex-wrap gap-2" aria-label={`Versions de ${cell.label}`}>
            {cell.versions.map((v) => (
              <li key={v.id}>
                <button
                  type="button"
                  title="Prendre cette version"
                  data-testid="cell-version"
                  data-output-id={v.id}
                  className={cn(
                    "block overflow-hidden rounded-chip outline-offset-2",
                    v.id === o?.id && "outline-2 outline-ink",
                  )}
                  disabled={actions.busy}
                  onClick={() => actions.keep(target, v, cell.generation)}
                >
                  <Thumb
                    src={srcOf?.(v) ?? assetContentUrl(v.asset.thumbnail_asset_id ?? v.asset.id)}
                    alt={`${cell.label}, version`}
                    seed={v.id}
                    ratio="1"
                    className="size-14 object-cover"
                  />
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

/**
 * Step 7, Planche (docs/plan.md 17.7, ADR 0008): sets to tick (views, expressions, poses) with
 * their cost and the total, a free expression or pose to add, then the launch; each cell is
 * one generation of one image with the chosen concept as identity reference, run one after
 * the other so « Pause » holds the next cell. Below, every cell of the exploration's sheets:
 * keep, replace or regenerate one, relaunch the cells not kept, check the old sheets.
 */
export function SheetStep({
  exploration,
  generations,
  models,
  disabled,
  onChooseConcept,
}: {
  exploration: Exploration;
  generations: readonly Generation[];
  models: readonly Model[];
  disabled: boolean;
  onChooseConcept: () => void;
}) {
  const images = useMemo(() => models.filter((m) => m.kind === "image"), [models]);
  const [backendId, setBackendId] = useState<string | null>(null);
  const model = images.find((m) => m.backend_id === backendId) ?? images[0] ?? null;
  const [ticked, setTicked] = useState<string[] | null>(null);
  const [extras, setExtras] = useState<Record<string, string[]>>({});
  const [typed, setTyped] = useState<Record<string, string>>({});
  const [confirming, setConfirming] = useState(false);
  const [paused, setPaused] = useState(false);
  /** The sets to make: open until a first sheet exists, then behind « Ajouter des images ». */
  const [setupOpen, setSetupOpen] = useState<boolean | null>(null);

  const concept = exploration.concept_asset_id;
  const extraCount = Object.values(extras).reduce((n, e) => n + e.length, 0);
  const all = useSheetEstimate(
    exploration.id,
    model && concept ? { backend_id: model.backend_id, sets: [] } : null,
  );
  const available = useMemo(() => all.data?.available ?? [], [all.data]);
  const keys = available.map((s) => s.set);
  const priced = useSheetEstimate(
    exploration.id,
    model && concept && keys.length && extraCount
      ? { backend_id: model.backend_id, sets: sheetRequest(keys, extras) }
      : null,
  );
  const prices = (extraCount ? priced.data : all.data)?.sets ?? [];
  const chosen = ticked ?? DEFAULT_SETS.filter((s) => keys.includes(s));
  const request = sheetRequest(chosen, extras);
  const selected = useSheetEstimate(
    exploration.id,
    model && concept && chosen.length ? { backend_id: model.backend_id, sets: request } : null,
  );
  const launch = useLaunchSheet(exploration.id);
  const signal = useSheetSignal();
  const choices = useSheetChoices(exploration.id);
  const choose = useChooseCell(exploration.id);
  const clear = useClearCell(exploration.id);
  const approveCell = useApproveCell(exploration.id);
  const capsule = useCapsuleBoard(exploration.entity_id);
  const [pending, setPending] = useState<{
    mode: "keep" | "approve";
    cell: CellTarget;
    label: string;
    outputId: string;
    messages: string[];
  } | null>(null);
  const [replacing, setReplacing] = useState<SheetCellView | null>(null);

  const board = useMemo(
    () =>
      withReferences(sheetBoard(generations, choices.data ?? [], available), capsule.data ?? []),
    [generations, choices.data, available, capsule.data],
  );
  const sheetId = board.latestSheetId;
  const running = board.running;
  const perCell = cellPrices(all.data?.sets ?? [], available);
  const library = useMemo(
    () =>
      generations
        .filter((g) => g.media === "image")
        .flatMap((g) => g.outputs.filter((o) => o.state !== "rejected").map((o) => ({ o, g }))),
    [generations],
  );

  if (!concept) {
    return (
      <section
        aria-label="Planche"
        data-testid="sheet-step"
        className="flex flex-col items-start gap-3 rounded-card border border-dashed border-line p-6"
      >
        <p className="text-sm text-ink-muted">
          Ces images partent du concept choisi : choisissez-en un d’abord.
        </p>
        <Button variant="outline" onClick={onChooseConcept}>
          <ArrowLeft aria-hidden="true" />
          Comparer les concepts
        </Button>
      </section>
    );
  }

  const send = (confirmUsd: number | null) =>
    model &&
    launch.mutate(
      { backend_id: model.backend_id, sets: request, confirm_usd: confirmUsd },
      {
        onSettled: () => setConfirming(false),
        onSuccess: () => {
          setPaused(false);
          setSetupOpen(null);
        },
      },
    );
  /** A relaunch of some cells, at the estimate shown on its button. */
  const relaunch = (sets: SheetSetRequest[]) => {
    const usd = requestUsd(sets, perCell);
    if (!model || usd === null) return;
    launch.mutate(
      { backend_id: model.backend_id, sets, confirm_usd: Math.ceil(usd * 1e6) / 1e6 },
      { onSuccess: () => setPaused(false) },
    );
  };
  const labelOf = (cell: CellTarget) =>
    board.sets.find((s) => s.set === cell.set)?.cells.find((c) => c.key === cell.cell)?.label ??
    cell.cell;
  /** Keep an image for a cell, or keep and approve it as a reference: a suspicious image
   * asks first (here, or after the server's 409). */
  const decide = (
    mode: "keep" | "approve",
    cell: CellTarget,
    output: GenerationOutput,
    generation: Generation | null,
    confirm = false,
  ) => {
    const ask = (messages: string[]) =>
      setPending({ mode, cell, label: labelOf(cell), outputId: output.id, messages });
    const issues = outputIssues(output, generation);
    if (issues.length && !confirm) return ask(issues.map((i) => ISSUE_TEXT[i]));
    const options = {
      onSuccess: () => {
        setPending(null);
        setReplacing(null);
      },
      onError: (error: Error) => {
        const messages = cellCheckIssues(error);
        if (messages) ask(messages);
      },
    };
    const variables = { ...cell, outputId: output.id, confirm };
    if (mode === "approve") approveCell.mutate(variables, options);
    else choose.mutate(variables, options);
  };
  const keep = (
    cell: CellTarget,
    output: GenerationOutput,
    generation: Generation | null,
    confirm = false,
  ) => decide("keep", cell, output, generation, confirm);
  const confirmPending = () => {
    if (!pending) return;
    const found = library.find((x) => x.o.id === pending.outputId);
    const variables = { ...pending.cell, outputId: pending.outputId, confirm: true };
    if (found) decide(pending.mode, pending.cell, found.o, found.g, true);
    else if (pending.mode === "approve") approveCell.mutate(variables);
    else choose.mutate(variables);
  };
  const actions: CellActions = {
    keep,
    approve: exploration.entity_id
      ? (cell, output, generation) => decide("approve", cell, output, generation)
      : undefined,
    clear: (cell) => clear.mutate(cell),
    regenerate: (cell) => relaunch([{ set: cell.set, extra: [], only: [cell.key] }]),
    replace: (cell) => setReplacing(cell),
    cellUsd: perCell,
    busy:
      choose.isPending || approveCell.isPending || clear.isPending || launch.isPending || disabled,
  };
  const unkept = unkeptRequest(board.sets);
  const unkeptUsd = requestUsd(unkept, perCell);
  const reason = disabled
    ? "Exploration archivée : restaurez-la pour lancer."
    : !model
      ? "Aucun modèle d’image n’est disponible ici."
      : chosen.length === 0
        ? "Cochez au moins un ensemble."
        : running
          ? "Des images sont en cours : attendez-les ou annulez-les."
          : selected.isError
            ? selected.error.message
            : null;
  const addExtra = (set: string) => {
    const text = (typed[set] ?? "").trim();
    if (!text) return;
    setExtras((e) => {
      const list = e[set] ?? [];
      if (list.length >= MAX_EXTRA || list.some((x) => x.toLowerCase() === text.toLowerCase()))
        return e;
      return { ...e, [set]: [...list, text] };
    });
    setTyped((t) => ({ ...t, [set]: "" }));
    if (!chosen.includes(set)) setTicked([...chosen, set]);
  };
  const send_signal = (s: "pause" | "resume" | "cancel") =>
    sheetId && signal.mutate({ sheetId, signal: s }, { onSuccess: () => setPaused(s === "pause") });

  const started = board.sets.length > 0;
  const dated = datedCells(board.sets, concept);
  const cells = board.sets.flatMap((s) => s.cells);
  // A new concept and a sheet entirely from the former one: the next thing to do is to redo it.
  const setup = setupOpen ?? (!started || (dated.length > 0 && dated.length === cells.length));
  return (
    <div className="flex flex-col gap-5" data-testid="sheet-step">
      {dated.length > 0 && !running && (
        <p role="status" data-testid="sheet-dated" className="text-sm text-candidate">
          {dated.length === cells.length
            ? "Ces images viennent du concept précédent : refaites-les à partir du nouveau."
            : `${dated.length} image${dated.length > 1 ? "s viennent" : " vient"} du concept précédent.`}
        </p>
      )}
      <section
        aria-label="Images à faire"
        data-testid="sheet-setup"
        hidden={!setup}
        className="flex flex-col gap-4 rounded-card bg-panel p-5 [&[hidden]]:hidden"
      >
        <header className="flex flex-wrap items-center gap-3">
          <Thumb
            src={assetContentUrl(concept)}
            alt="Concept choisi"
            seed={concept}
            ratio={exploration.kind === "location" ? "16 / 9" : "3 / 4"}
            className="w-12"
          />
          <h2 className="mr-auto text-base font-semibold">
            {exploration.kind === "location"
              ? "Perspectives et éléments fixes, à partir du concept"
              : "Vues et expressions, à partir du concept"}
          </h2>
          {images.length > 1 && (
            <select
              aria-label="Modèle"
              value={model?.backend_id ?? ""}
              onChange={(event) => setBackendId(event.target.value)}
              className="h-7 rounded-chip border border-line-strong bg-raised px-2 text-sm text-ink"
            >
              {images.map((m) => (
                <option key={m.backend_id} value={m.backend_id}>
                  {modelLabel(m)}
                </option>
              ))}
            </select>
          )}
        </header>
        {all.isError && (
          <p role="alert" className="text-xs text-danger">
            {isConflict(all.error) ? "Choisissez d’abord un concept." : all.error.message}
          </p>
        )}
        <ul className="flex flex-col gap-2" aria-label="Ensembles">
          {available.map((s) => {
            const on = chosen.includes(s.set);
            const price = prices.find((p) => p.set === s.set);
            const cells = s.cells.length + (extras[s.set]?.length ?? 0);
            return (
              <li
                key={s.set}
                data-testid="sheet-set"
                data-set={s.set}
                className="flex flex-col gap-1.5 border-b border-line pb-2 last:border-b-0"
              >
                <div className="flex flex-wrap items-center gap-2">
                  <label className="flex items-center gap-2 text-sm text-ink">
                    <input
                      type="checkbox"
                      checked={on}
                      disabled={disabled}
                      onChange={() =>
                        setTicked(on ? chosen.filter((x) => x !== s.set) : [...chosen, s.set])
                      }
                    />
                    {s.label} ({cells})
                  </label>
                  {price?.estimated_usd !== undefined && price.estimated_usd !== null && (
                    <CostChip usd={price.estimated_usd} state="estimate" />
                  )}
                  <span className="truncate text-xs text-ink-muted">
                    {s.cells.map((c) => c.label).join(" · ")}
                  </span>
                </div>
                {s.free && (
                  <div className="flex flex-wrap items-center gap-1.5 pl-6">
                    {(extras[s.set] ?? []).map((x) => (
                      <TagChip
                        key={x}
                        label={x}
                        onRemove={() =>
                          setExtras((e) => ({
                            ...e,
                            [s.set]: (e[s.set] ?? []).filter((y) => y !== x),
                          }))
                        }
                      />
                    ))}
                    <input
                      aria-label={`Ajouter une case libre à ${s.label}`}
                      placeholder={FREE_PLACEHOLDERS[s.free] ?? "case libre"}
                      maxLength={40}
                      value={typed[s.set] ?? ""}
                      disabled={disabled || (extras[s.set]?.length ?? 0) >= MAX_EXTRA}
                      onChange={(event) => setTyped((t) => ({ ...t, [s.set]: event.target.value }))}
                      onKeyDown={(event) => {
                        if (event.key === "Enter") {
                          event.preventDefault();
                          addExtra(s.set);
                        }
                      }}
                      className="h-7 w-40 rounded-chip border border-line-strong bg-raised px-2 text-sm text-ink placeholder:text-ink-muted"
                    />
                    <Button
                      variant="ghost"
                      size="sm"
                      disabled={disabled || !(typed[s.set] ?? "").trim()}
                      onClick={() => addExtra(s.set)}
                    >
                      <Plus aria-hidden="true" />
                      Ajouter
                    </Button>
                  </div>
                )}
              </li>
            );
          })}
        </ul>
        <footer className="flex flex-wrap items-end justify-between gap-3 border-t border-line pt-3">
          <span className="text-sm text-ink-muted" data-testid="sheet-total">
            Total{" "}
            <CostChip
              usd={selected.data?.estimated_usd ?? tickedTotal(prices, chosen)}
              state={selected.isFetching ? "pending" : "estimate"}
            />
          </span>
          <NextSlot when={setup}>
            <LaunchButton
              label="Lancer les images"
              testId="launch-sheet"
              estimate={chosen.length ? selected.data : undefined}
              estimating={selected.isFetching}
              disabledReason={reason}
              launching={launch.isPending}
              confirming={confirming}
              onRequest={() =>
                selected.data?.requires_confirmation ? setConfirming(true) : send(null)
              }
              onConfirm={(usd) => send(usd)}
              onCancel={() => setConfirming(false)}
            />
          </NextSlot>
        </footer>
        {launch.isError && (
          <p role="alert" className="text-xs text-danger">
            Les images ne sont pas parties : {launch.error.message}
          </p>
        )}
      </section>
      {pending && (
        <div
          role="alertdialog"
          aria-label="Vérifier l’image"
          data-testid="cell-confirm"
          className="flex flex-col gap-2 rounded-card border border-candidate/60 bg-candidate-soft p-3 text-sm"
        >
          <p className="font-medium text-ink">
            {pending.mode === "approve"
              ? `Valider cette image pour « ${pending.label} » ?`
              : `Garder cette image pour « ${pending.label} » ?`}
          </p>
          <ul className="list-disc pl-5 text-xs text-ink">
            {pending.messages.map((m) => (
              <li key={m}>{m}</li>
            ))}
          </ul>
          <div className="flex gap-2">
            <Button
              size="sm"
              disabled={choose.isPending || approveCell.isPending}
              onClick={confirmPending}
            >
              {pending.mode === "approve" ? "Valider quand même" : "Garder quand même"}
            </Button>
            <Button variant="ghost" size="sm" onClick={() => setPending(null)}>
              Annuler
            </Button>
          </div>
        </div>
      )}
      {(choose.isError && !cellCheckIssues(choose.error)) ||
      (approveCell.isError && !cellCheckIssues(approveCell.error)) ||
      clear.isError ? (
        <p role="alert" className="text-xs text-danger">
          {(choose.error ?? approveCell.error ?? clear.error)?.message}
        </p>
      ) : null}
      {board.sets.length > 0 && (
        <SheetProgress
          sheetId={sheetId ?? ""}
          board={board}
          paused={paused}
          busy={signal.isPending}
          error={signal.isError ? signal.error.message : null}
          onSignal={send_signal}
          onAdd={() => setSetupOpen(!setup)}
          entityId={exploration.entity_id}
          actions={actions}
          relaunch={
            unkept.length > 0 && !running
              ? {
                  cells: unkept.reduce((n, r) => n + (r.only?.length ?? 0), 0),
                  usd: unkeptUsd,
                  onRelaunch: () => relaunch(unkept),
                }
              : undefined
          }
        />
      )}
      {replacing && (
        <section
          aria-label={`Remplacer l’image de ${replacing.label}`}
          data-testid="cell-replace"
          className="flex flex-col gap-2 rounded-card border border-line bg-panel p-3"
        >
          <header className="flex items-center gap-2">
            <h3 className="mr-auto text-sm font-semibold">
              Remplacer « {replacing.label} » par une image de l’exploration
            </h3>
            <Button variant="ghost" size="sm" onClick={() => setReplacing(null)}>
              Fermer
            </Button>
          </header>
          <ul className="flex flex-wrap gap-2">
            {library.map(({ o, g }) => {
              const issues = outputIssues(o, g);
              return (
                <li key={o.id}>
                  <button
                    type="button"
                    data-testid="replace-candidate"
                    data-output-id={o.id}
                    title={issues.map((i) => ISSUE_TEXT[i]).join("\n") || "Garder pour la case"}
                    disabled={actions.busy}
                    onClick={() => keep({ set: replacing.set, cell: replacing.key }, o, g)}
                    className={cn(
                      "block overflow-hidden rounded-chip",
                      o.id === replacing.output?.id && "ring-2 ring-ink",
                      issues.length > 0 && "ring-1 ring-candidate",
                    )}
                  >
                    <Thumb
                      src={assetContentUrl(o.asset.thumbnail_asset_id ?? o.asset.id)}
                      alt="Image de l’exploration"
                      seed={o.id}
                      ratio={String(
                        mediaRatio({ kind: "image", width: o.asset.width, height: o.asset.height }),
                      )}
                      className="h-20 w-auto"
                    />
                  </button>
                </li>
              );
            })}
          </ul>
        </section>
      )}
      {board.old.length > 0 && <OldSheets images={board.old} busy={actions.busy} onKeep={keep} />}
    </div>
  );
}

/** The next image a person has not validated yet, after `from`, going round. */
export function nextToValidate(
  cells: readonly SheetCellView[],
  from: SheetCellView | null,
): SheetCellView | null {
  const at = from ? cells.findIndex((c) => c.set === from.set && c.key === from.key) : -1;
  const round = [...cells.slice(at + 1), ...cells.slice(0, Math.max(0, at))];
  return round.find((c) => c.output && c.reference !== "approved") ?? null;
}

/**
 * The cells of a sheet (step 7; ST-21): the chosen one large with its actions, every cell
 * beside it with where it stands. Validating moves on to the next one to validate (A, arrows).
 * « Pause », « Reprendre », « Annuler » while cells still run (the pause holds the next cell),
 * and the relaunch of the cells not kept.
 */
export function SheetProgress({
  sheetId,
  board,
  paused,
  busy,
  error,
  onSignal,
  srcOf,
  actions,
  relaunch,
  onAdd,
  entityId,
}: {
  sheetId: string;
  board: SheetBoard;
  paused: boolean;
  busy: boolean;
  error: string | null;
  onSignal: (signal: "pause" | "resume" | "cancel") => void;
  /** Images to show in place of the stored ones (the /dev/ui gallery). */
  srcOf?: (output: GenerationOutput) => string | undefined;
  actions?: CellActions;
  relaunch?: { cells: number; usd: number | null; onRelaunch: () => void };
  /** Opens the choice of other sets and cells to make. */
  onAdd?: () => void;
  /** The character the sheet is for: « Ajouter aux références » proposes it first. */
  entityId?: string | null;
}) {
  const running = board.running;
  const progress = sheetProgress(board.sets);
  const all = board.sets.flatMap((s) => s.cells);
  const kept = all.filter((c) => c.chosen).length;
  const [picked, setPicked] = useState<string | null>(null);
  const idOf = (c: SheetCellView) => `${c.set}/${c.key}`;
  const current =
    all.find((c) => idOf(c) === picked) ?? nextToValidate(all, null) ?? all[0] ?? null;
  // Validating from here moves on; a refusal or a doubt keeps the message on screen.
  const flow: CellActions | undefined = actions && {
    ...actions,
    approve: actions.approve
      ? (target, output, generation) => {
          const cell = all.find((c) => c.set === target.set && c.key === target.cell) ?? null;
          actions.approve!(target, output, generation);
          const next = nextToValidate(all, cell);
          if (next && cell && current && idOf(cell) === idOf(current)) setPicked(idOf(next));
        }
      : undefined,
  };
  // The viewer walks every cell with an image, set after set: the whole sheet, or one cell.
  const shown = board.sets.flatMap((s) =>
    s.cells.flatMap((c) => (c.output ? [{ cell: c, setLabel: s.label, output: c.output }] : [])),
  );
  const media = shown.map(({ cell, setLabel, output }) => {
    const item = {
      ...assetMedia(output.asset, `${setLabel} · ${cell.label}`, output.id),
      outputId: output.id,
      entityId,
    };
    const own = srcOf?.(output);
    return own ? { ...item, src: own, thumbSrc: own } : item;
  });
  const viewing = useViewerStore((v) => v.items.length > 0);
  const openViewer = useViewer(
    media,
    actions
      ? (item, close) => {
          const found = shown.find((s) => s.output.id === item.id);
          return found ? (
            <CellViewerActions cell={found.cell} actions={actions} close={close} />
          ) : null;
        }
      : undefined,
  );
  const open = (cell: SheetCellView) => openViewer(shown.findIndex((s) => s.cell === cell));

  // The cell in large is what Claude sees (ST-22): « Change sa veste » means this image.
  const inLarge = media.find((m) => m.id === current?.output?.id);
  useScreenContext(actions ? (inLarge ? [mediaSelection("output", inLarge)] : []) : null);

  const keyboard = Boolean(actions) && !viewing;
  useEffect(() => {
    if (!keyboard) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.metaKey || event.ctrlKey || event.altKey || isTypingTarget(event.target)) return;
      if (!current) return;
      const at = all.indexOf(current);
      if (event.key === "ArrowRight" || event.key === "ArrowLeft") {
        const to = all[at + (event.key === "ArrowRight" ? 1 : -1)];
        if (!to) return;
        setPicked(idOf(to));
      } else if (
        event.key.toLowerCase() === "a" &&
        current.output &&
        current.reference !== "approved" &&
        flow?.approve &&
        !flow.busy
      ) {
        flow.approve({ set: current.set, cell: current.key }, current.output, current.generation);
      } else return;
      event.preventDefault();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  return (
    <section
      aria-label="Planche"
      data-testid="sheet-progress"
      data-sheet-id={sheetId}
      className="flex flex-col gap-4"
    >
      <header className="flex flex-wrap items-center gap-2">
        <p className="mr-auto text-sm text-ink-muted">
          <span className="font-medium text-ink tabular-nums" data-testid="sheet-count">
            {progress.done}/{progress.total}
          </span>{" "}
          images prêtes,{" "}
          <span className="font-medium text-ink tabular-nums" data-testid="sheet-kept">
            {kept}
          </span>{" "}
          validée{kept > 1 ? "s" : ""}
        </p>
        {onAdd && !running && (
          <Button variant="outline" data-testid="sheet-add" onClick={onAdd}>
            <Plus aria-hidden="true" />
            Ajouter des images
          </Button>
        )}
        {relaunch && (
          <Button
            variant="outline"
            data-testid="relaunch-unkept"
            disabled={busy || actions?.busy || relaunch.usd === null}
            onClick={relaunch.onRelaunch}
          >
            <RefreshCw aria-hidden="true" />
            {relaunch.cells > 1
              ? `Refaire les ${relaunch.cells} non validées`
              : "Refaire la non validée"}
            {relaunch.usd !== null && <CostChip usd={relaunch.usd} state="estimate" />}
          </Button>
        )}
        {running && (
          <>
            {paused ? (
              <Button variant="outline" disabled={busy} onClick={() => onSignal("resume")}>
                <Play aria-hidden="true" />
                Reprendre
              </Button>
            ) : (
              <Button
                variant="outline"
                title="La pause prend effet après l’image en cours"
                disabled={busy}
                onClick={() => onSignal("pause")}
              >
                <Pause aria-hidden="true" />
                Pause
              </Button>
            )}
            <Button variant="outline" disabled={busy} onClick={() => onSignal("cancel")}>
              <Ban aria-hidden="true" />
              Annuler
            </Button>
          </>
        )}
      </header>
      {paused && running && (
        <p role="status" className="text-sm text-ink-muted">
          En pause : l’image en cours se termine, les suivantes attendent « Reprendre ».
        </p>
      )}
      {error && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
      <div className="@container">
        <div className="flex flex-col gap-6 @3xl:flex-row">
          {current && (
            <div className="w-full shrink-0 @3xl:sticky @3xl:top-0 @3xl:w-2/5 @3xl:max-w-lg @3xl:self-start">
              <CellStage
                key={idOf(current)}
                cell={current}
                srcOf={srcOf}
                actions={flow}
                onOpen={() => open(current)}
              />
            </div>
          )}
          <div className="flex min-w-0 flex-1 flex-col gap-6">
            {board.sets.map((s) => (
              <div key={s.set} className="flex flex-col gap-3" data-set={s.set}>
                <h2 className="text-base font-semibold">{s.label}</h2>
                <ul
                  className={cn(
                    "grid gap-3",
                    s.cells.some((c) => cellRatio(c) > 1)
                      ? "grid-cols-[repeat(auto-fill,minmax(min(13rem,100%),1fr))]"
                      : "grid-cols-[repeat(auto-fill,minmax(min(8rem,100%),1fr))]",
                  )}
                  aria-label={s.label}
                >
                  {s.cells.map((c) => (
                    <Cell
                      key={c.key}
                      cell={c}
                      src={c.output ? srcOf?.(c.output) : undefined}
                      actions={flow}
                      current={c === current}
                      onSelect={() => setPicked(idOf(c))}
                    />
                  ))}
                </ul>
              </div>
            ))}
          </div>
        </div>
      </div>
    </section>
  );
}

/** A cell's actions in the viewer: keep, approve as a reference, regenerate (ST-18). */
function CellViewerActions({
  cell,
  actions,
  close,
}: {
  cell: SheetCellView;
  actions: CellActions;
  close: () => void;
}) {
  const o = cell.output;
  if (!o) return null;
  const target = { set: cell.set, cell: cell.key };
  const making = cell.state === "waiting" || cell.state === "running";
  const price = actions.cellUsd[cell.set];
  return (
    <div className="flex items-center gap-1" role="group" aria-label="Actions de la case">
      {actions.approve && cell.reference !== "approved" && (
        <Button
          size="sm"
          variant="outline"
          data-testid="viewer-approve"
          disabled={actions.busy || making}
          onClick={() => actions.approve?.(target, o, cell.generation)}
        >
          <Check aria-hidden="true" />
          Valider
        </Button>
      )}
      {!cell.chosen && (
        <Button
          size="sm"
          variant="outline"
          data-testid="viewer-keep"
          disabled={actions.busy}
          onClick={() => actions.keep(target, o, cell.generation)}
        >
          <Check aria-hidden="true" />
          Garder
        </Button>
      )}
      {actions.regenerate && !cell.key.startsWith("free_") && (
        <Button
          size="sm"
          variant="outline"
          data-testid="viewer-regenerate"
          disabled={actions.busy || making || price === undefined}
          onClick={() => {
            close();
            actions.regenerate?.(cell);
          }}
        >
          <RefreshCw aria-hidden="true" />
          Refaire
          {price !== undefined && <CostChip usd={price} state="estimate" />}
        </Button>
      )}
    </div>
  );
}

/**
 * Images of old sheets (one call for a whole set, before ADR 0008): each may hold the whole
 * sheet, so its cell is only a proposal, used once a person checks and keeps it.
 */
export function OldSheets({
  images,
  busy,
  onKeep,
  srcOf,
}: {
  images: readonly OldSheetImage[];
  busy: boolean;
  onKeep?: (cell: CellTarget, output: GenerationOutput, generation: Generation) => void;
  /** Images to show in place of the stored ones (the /dev/ui gallery). */
  srcOf?: (output: GenerationOutput) => string;
}) {
  return (
    <section
      aria-label="Anciennes planches à vérifier"
      data-testid="old-sheets"
      className="flex flex-col gap-2 rounded-card border border-dashed border-line-strong p-3"
    >
      <h3 className="text-sm font-semibold">Anciennes planches à vérifier</h3>
      <p className="text-xs text-ink-muted">
        Ces images ont été faites en un seul appel pour tout un ensemble : une image peut contenir
        la planche entière. Leur case n’est qu’une proposition ; aucune n’est utilisée tant que vous
        ne l’avez pas gardée pour une case.
      </p>
      <ul className="flex flex-wrap gap-3">
        {images.map((img) => (
          <li
            key={img.output.id}
            data-testid="old-sheet-image"
            data-output-id={img.output.id}
            className="flex w-28 flex-col gap-1"
          >
            <Thumb
              src={
                srcOf?.(img.output) ??
                assetContentUrl(img.output.asset.thumbnail_asset_id ?? img.output.asset.id)
              }
              alt={`${img.setLabel}, proposé : ${img.label}`}
              seed={img.output.id}
              ratio={String(
                mediaRatio({
                  kind: "image",
                  width: img.output.asset.width,
                  height: img.output.asset.height,
                }),
              )}
              className="w-28"
            />
            <span className="text-xs text-ink-muted">
              {img.setLabel} · proposé : {img.label}
            </span>
            {onKeep && (
              <Button
                variant="outline"
                size="sm"
                disabled={busy}
                className="h-auto whitespace-normal py-1 text-left leading-snug"
                onClick={() => onKeep({ set: img.set, cell: img.key }, img.output, img.generation)}
              >
                Garder pour « {img.label} »
              </Button>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
