"use client";

import {
  AlertTriangle,
  ArrowLeft,
  Ban,
  Check,
  Images,
  Maximize2,
  Pause,
  Play,
  Plus,
  RefreshCw,
  X,
} from "lucide-react";
import { type ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { ClipMark } from "@/components/media/clip-mark";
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
  awaitsAnswer,
  cellImages,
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
import { useWorkflow } from "@/lib/autopilot-queries";
import { journeyWords } from "@/lib/journey-words";
import {
  type Exploration,
  type Generation,
  type GenerationOutput,
  type Model,
  assetMedia,
  modelLabel,
} from "@/lib/lab";
import { formatDuration, mediaRatio } from "@/lib/media";
import { cn } from "@/lib/utils";
import { isTypingTarget } from "@/lib/shortcuts";
import { useViewer, useViewerStore } from "@/lib/viewer";
import { LaunchButton } from "../launch-button";
import { NextSlot } from "./next-slot";

/** Free cells a set takes (`SheetSetRequest.extra`). */
const MAX_EXTRA = 6;
/** What a person types to add a cell, by the set's free field. */
const FREE_PLACEHOLDERS: Record<string, string> = {
  expression: "expression libre",
  pose: "pose libre",
  element: "nommer un élément fixe",
  motion: "mouvement libre",
};

/** What is made for a cell: an image, or a clip (L2-08). */
const isClip = (asset: Pick<GenerationOutput["asset"], "kind">) => asset.kind === "video";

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

/** Validating, replacing, making again a cell; absent in the gallery's read-only demos. */
export interface CellActions {
  /** One gesture (ST-15): the image is kept for its cell and becomes a validated reference of
   * the character. `confirm`: its doubts were on screen, beside the button. False when it did
   * not happen: refused, or a question is on screen. */
  validate: (
    cell: CellTarget,
    output: GenerationOutput,
    confirm?: boolean,
  ) => Promise<boolean> | void;
  /** « Ne plus valider »: no image is kept, and its reference is retired. */
  clear: (cell: CellTarget) => void;
  regenerate?: (cell: SheetCellView) => void;
  replace: (cell: SheetCellView) => void;
  /** Per set: one cell's estimate, shown on « Refaire ». */
  cellUsd: Record<string, number>;
  /** Nothing can change here: the exploration is archived. */
  busy: boolean;
  /** The cells whose request is under way: only their own buttons wait (ST-25). */
  pending?: ReadonlySet<string>;
  /** What was refused, on its own cell. */
  notes?: Readonly<Record<string, string>>;
}

const cellId = (cell: { set: string; key?: string; cell?: string }) =>
  `${cell.set}/${cell.key ?? cell.cell}`;
const targetOf = (cell: SheetCellView): CellTarget => ({ set: cell.set, cell: cell.key });
const isMaking = (cell: SheetCellView) => cell.state === "waiting" || cell.state === "running";
/** This image is the one validated for its cell. */
const isValidated = (cell: SheetCellView, output: GenerationOutput) =>
  cell.reference === "approved" && output.id === cell.output?.id;
/** What a person checks before validating this image of the cell. */
const doubtsOf = (cell: SheetCellView, output: GenerationOutput) =>
  isValidated(cell, output)
    ? []
    : output.id === cell.output?.id
      ? cell.issues
      : outputIssues(output, null);

/** What a cell shows of its place in the work: the word under its image, and its colour. */
function cellStatus(cell: SheetCellView): { text: string; tone: string } | null {
  if (isMaking(cell)) {
    return {
      text: cell.output ? "nouvelle version" : STATE_LABELS[cell.state],
      tone: "text-ink-muted",
    };
  }
  if (!cell.output) return { text: STATE_LABELS[cell.state], tone: "text-danger" };
  if (cell.fresh) return { text: "nouvelle version à voir", tone: "text-candidate" };
  if (cell.missed) return { text: "pas refaite", tone: "text-danger" };
  if (cell.reference === "approved") return null; // the green check says it
  if (cell.issues.length > 0) return { text: "à vérifier", tone: "text-candidate" };
  return { text: "à valider", tone: "text-candidate" };
}

/**
 * One cell of the sheet: its image as wide as its place, its name, where it stands. A click
 * puts it on the stage; the check validates it at once (ST-21), always in sight (ST-25: a
 * touch screen has no hover). An image in doubt goes to the stage, where the doubt is said.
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
  const making = isMaking(cell);
  const pending = actions?.pending?.has(cellId(cell)) ?? false;
  const doubtful = o !== null && doubtsOf(cell, o).length > 0;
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
        // The clip's length is written on it: the name says it too.
        aria-label={`Voir ${cell.label}${o && isClip(o.asset) ? ` ${formatDuration(o.asset.duration_ms ?? null)}` : ""}`}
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
        {o && isClip(o.asset) && <ClipMark durationMs={o.asset.duration_ms} />}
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
        actions &&
        !making && (
          <button
            type="button"
            aria-label={`${doubtful ? "Vérifier" : "Valider"} ${cell.label}`}
            title={
              doubtful
                ? "Regarder avant de valider"
                : isClip(o.asset)
                  ? "Valider cette vidéo"
                  : "Valider cette image"
            }
            disabled={actions.busy || pending}
            data-testid={doubtful ? "cell-check" : "cell-validate"}
            onClick={() => (doubtful ? onSelect() : actions.validate(targetOf(cell), o))}
            className={cn(
              "absolute top-1.5 right-1.5 flex size-8 items-center justify-center rounded-full bg-canvas/85 ring-1 ring-line-strong disabled:opacity-50",
              doubtful
                ? "text-candidate hover:bg-candidate-soft"
                : "text-ink hover:bg-approved hover:text-canvas",
            )}
          >
            {doubtful ? (
              <AlertTriangle aria-hidden="true" className="size-4" />
            ) : (
              <Check aria-hidden="true" className="size-4" />
            )}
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

/**
 * The chosen cell, large, with its actions by name and its versions (ST-21). « Refaire » ends
 * here in every case (ST-25): the new image is what one sees, and one says which of the two
 * stays; a failure or a refusal is said beside the image it leaves in place.
 */
function CellStage({
  cell,
  view: o,
  onView,
  srcOf,
  actions,
  onOpen,
  aside,
}: {
  cell: SheetCellView;
  /** The image in large: a version picked here, the new one, or the cell's. */
  view: GenerationOutput | null;
  onView: (output: GenerationOutput) => void;
  srcOf?: (output: GenerationOutput) => string | undefined;
  actions?: CellActions;
  /** Opens the viewer on this cell, among the sheet's (ST-18). */
  onOpen: () => void;
  /** A question about a cell, in place of the actions: one thing asked at a time. */
  aside?: ReactNode;
}) {
  const making = isMaking(cell);
  const target = targetOf(cell);
  const price = actions?.cellUsd[cell.set];
  const free = cell.key.startsWith("free_");
  const failure = !making && (!o || cell.missed) ? cell.generation?.error : null;
  const validated = o !== null && isValidated(cell, o);
  const doubts = o ? doubtsOf(cell, o) : [];
  const fresh = !making && o !== null && o.id === cell.fresh?.id;
  const pending = actions?.pending?.has(cellId(cell)) ?? false;
  const note = actions?.notes?.[cellId(cell)];
  const images = cellImages(cell);
  return (
    <section
      aria-label={cell.label}
      data-testid="cell-stage"
      data-key={cell.key}
      data-output-id={o?.id}
      className="flex flex-col gap-3"
    >
      <div
        // Low enough for « Valider » to stay above the bar on a small screen (ST-25).
        className="relative flex max-h-[clamp(13rem,calc(100dvh-30rem),46vh)] w-full items-center justify-center overflow-hidden rounded-card bg-panel"
        style={{ aspectRatio: String(cellRatio(cell)) }}
      >
        {o && isClip(o.asset) ? (
          <video
            key={o.id}
            // In the gallery the picture is inline: a poster alone.
            src={srcOf?.(o) ? undefined : assetContentUrl(o.asset.id)}
            poster={
              srcOf?.(o) ??
              (o.asset.thumbnail_asset_id ? assetContentUrl(o.asset.thumbnail_asset_id) : undefined)
            }
            aria-label={cell.label}
            controls
            loop
            muted
            playsInline
            preload="metadata"
            data-testid="cell-stage-video"
            className="size-full object-contain"
          />
        ) : o ? (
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
        {making && o ? (
          <span role="status" className="text-sm text-ink-muted" data-testid="cell-remaking">
            Nouvelle version en cours…
          </span>
        ) : validated ? (
          <span className="text-sm text-approved">Validée</span>
        ) : fresh ? (
          <span className="text-sm text-candidate">Nouvelle version</span>
        ) : o && o.id !== cell.output?.id ? (
          <span className="text-sm text-ink-muted">Autre version</span>
        ) : cell.chosen ? (
          <span className="text-sm text-ink-muted" data-testid="cell-kept">
            Gardée pour cette case
          </span>
        ) : null}
      </div>
      {cell.missed && (
        <div
          role="alert"
          data-testid="cell-missed"
          className="flex flex-col gap-1 rounded-chip bg-danger-soft p-3 text-sm text-ink"
        >
          <p className="font-medium">
            La nouvelle image n’a pas pu être faite
            {failure ? ` : ${failure.title ?? failure.message}` : ""}
          </p>
          {failure?.hint && <p>{failure.hint}</p>}
          <p className="text-ink-muted">
            Celle d’avant reste en place.
            {cell.generation?.cost_usd === 0 && " Cet essai n’a rien coûté."}
          </p>
        </div>
      )}
      {note && (
        <p role="alert" data-testid="cell-note" className="text-sm text-danger">
          {note}
        </p>
      )}
      {aside ?? (
        <>
          {fresh && (
            <p className="text-sm text-ink-muted" data-testid="cell-fresh">
              L’image d’avant reste validée tant que vous n’avez pas choisi.
            </p>
          )}
          {doubts.length > 0 && (
            <ul className="flex flex-col gap-1 text-sm text-candidate" data-testid="cell-issues">
              {doubts.map((i) => (
                <li key={i}>{ISSUE_TEXT[i]}</li>
              ))}
            </ul>
          )}
          {actions && (
            <div
              className="flex flex-wrap gap-2"
              role="group"
              aria-label={`Actions sur ${cell.label}`}
            >
              {o && !validated && (
                <Button
                  data-testid="stage-approve"
                  title={`${fresh ? "Remplacer l’image validée" : "Valider"} (A)`}
                  aria-keyshortcuts="A"
                  disabled={actions.busy || pending || making}
                  onClick={() => void actions.validate(target, o, doubts.length > 0)}
                >
                  <Check aria-hidden="true" />
                  {fresh
                    ? "Valider la nouvelle"
                    : doubts.length > 0
                      ? "Valider quand même"
                      : "Valider"}
                </Button>
              )}
              {fresh && cell.output && (
                <Button
                  variant="outline"
                  data-testid="stage-keep-former"
                  disabled={actions.busy || pending}
                  onClick={() => void actions.validate(target, cell.output!, true)}
                >
                  Garder l’ancienne
                </Button>
              )}
              {actions.regenerate && !free && (
                <Button
                  variant="outline"
                  data-testid="stage-regenerate"
                  title={
                    price === undefined
                      ? "Le prix n’est pas encore connu"
                      : `Refaire : environ ${formatUsd(price)}`
                  }
                  disabled={actions.busy || pending || making || price === undefined}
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
                title="En prendre une autre de l’exploration"
                disabled={actions.busy || pending}
                onClick={() => actions.replace(cell)}
              >
                <Images aria-hidden="true" />
                Remplacer
              </Button>
              {o && isClip(o.asset) && (
                <Button variant="outline" data-testid="stage-open" onClick={onOpen}>
                  <Maximize2 aria-hidden="true" />
                  Agrandir
                </Button>
              )}
              {cell.chosen && o?.id === cell.output?.id && (
                <Button
                  variant="ghost"
                  data-testid="stage-clear"
                  title="L’image ne sera plus une référence"
                  disabled={actions.busy || pending}
                  onClick={() => actions.clear(target)}
                >
                  <X aria-hidden="true" />
                  Ne plus valider
                </Button>
              )}
            </div>
          )}
          {images.length > 1 && (
            <div className="flex flex-col gap-1.5">
              <span className="text-xs text-ink-muted">
                {images.length} versions : cliquez pour en revoir une
              </span>
              <ul className="flex flex-wrap gap-2" aria-label={`Versions de ${cell.label}`}>
                {images.map((v) => (
                  <li key={v.id} className="relative">
                    <button
                      type="button"
                      aria-pressed={v.id === o?.id}
                      data-testid="cell-version"
                      data-output-id={v.id}
                      className={cn(
                        "block overflow-hidden rounded-chip outline-offset-2",
                        v.id === o?.id && "outline-2 outline-ink",
                      )}
                      onClick={() => onView(v)}
                    >
                      <Thumb
                        src={
                          srcOf?.(v) ?? assetContentUrl(v.asset.thumbnail_asset_id ?? v.asset.id)
                        }
                        alt={`${cell.label}, ${isValidated(cell, v) ? "version validée" : "version"}`}
                        seed={v.id}
                        ratio="1"
                        className="size-14 object-cover"
                      />
                    </button>
                    {isValidated(cell, v) && (
                      <span className="pointer-events-none absolute top-1 right-1 flex size-4 items-center justify-center rounded-full bg-approved text-canvas">
                        <Check aria-hidden="true" className="size-3" strokeWidth={3} />
                      </span>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </>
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
  conducted = false,
  onChooseConcept,
}: {
  exploration: Exploration;
  generations: readonly Generation[];
  models: readonly Model[];
  disabled: boolean;
  /** The Autopilot is making it. */
  conducted?: boolean;
  onChooseConcept: () => void;
}) {
  const images = useMemo(() => models.filter((m) => m.kind === "image"), [models]);
  const words = journeyWords(exploration.kind);
  const [backendId, setBackendId] = useState<string | null>(null);
  const model = images.find((m) => m.backend_id === backendId) ?? images[0] ?? null;
  const [ticked, setTicked] = useState<string[] | null>(null);
  const [extras, setExtras] = useState<Record<string, string[]>>({});
  const [typed, setTyped] = useState<Record<string, string>>({});
  const [confirming, setConfirming] = useState(false);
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
  const chosen = ticked ?? words.sets.filter((s) => keys.includes(s));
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
  const [question, setQuestion] = useState<CellQuestionProps["question"] | null>(null);
  const [replacing, setReplacing] = useState<SheetCellView | null>(null);
  const [working, setWorking] = useState<ReadonlySet<string>>(new Set());
  const [notes, setNotes] = useState<Readonly<Record<string, string>>>({});
  const [validatingAll, setValidatingAll] = useState(false);
  const [relaunchFailed, setRelaunchFailed] = useState<string | null>(null);

  const board = useMemo(
    () =>
      withReferences(
        sheetBoard(generations, choices.data ?? [], available),
        exploration.entity_id ? (capsule.data ?? []) : null,
      ),
    [generations, choices.data, available, capsule.data, exploration.entity_id],
  );
  const sheetId = board.latestSheetId;
  // Paused here or from « Activité »: the set says it.
  const work = useWorkflow(
    `character-sheet-${sheetId}`,
    Boolean(sheetId) && board.running && !conducted,
  );
  const paused = work.data?.paused ?? false;
  const running = board.running;
  const perCell = cellPrices(all.data?.sets ?? [], available);
  const library = useMemo(
    () =>
      generations
        .filter((g) => g.media === "image" || g.media === "video")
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
          setSetupOpen(null);
        },
      },
    );
  const labelOf = (cell: CellTarget) =>
    board.sets.find((s) => s.set === cell.set)?.cells.find((c) => c.key === cell.cell)?.label ??
    available.find((s) => s.set === cell.set)?.cells.find((c) => c.key === cell.cell)?.label ??
    cell.cell;
  /** Runs one cell's request: its own buttons wait, and a refusal is said on it (ST-25). */
  const during = async (cell: CellTarget, refused: string, request: () => Promise<unknown>) => {
    const id = cellId(cell);
    setWorking((w) => new Set(w).add(id));
    setNotes((n) => Object.fromEntries(Object.entries(n).filter(([k]) => k !== id)));
    try {
      await request();
      return true;
    } catch (error) {
      setNotes((n) => ({ ...n, [id]: `${refused} : ${(error as Error).message}` }));
      return false;
    } finally {
      setWorking((w) => new Set([...w].filter((k) => k !== id)));
    }
  };
  /** A relaunch of some cells, at the estimate shown on its button. */
  const relaunch = async (sets: SheetSetRequest[]) => {
    const usd = requestUsd(sets, perCell);
    if (!model || usd === null) return;
    await launch.mutateAsync({
      backend_id: model.backend_id,
      sets,
      confirm_usd: Math.ceil(usd * 1e6) / 1e6,
    });
  };
  /** An image in doubt asks first, unless its doubts were beside the button (`confirm`). */
  const validate = async (cell: CellTarget, output: GenerationOutput, confirm = false) => {
    const ask = (messages: string[]) => {
      setReplacing(null);
      setQuestion({ cell, label: labelOf(cell), output, messages });
    };
    const from = generations.find((g) => g.id === output.generation_id) ?? null;
    const issues = outputIssues(output, from);
    if (issues.length && !confirm) {
      ask(issues.map((i) => ISSUE_TEXT[i]));
      return false;
    }
    let asked = false;
    const done = await during(cell, "Image non validée", async () => {
      try {
        const body = { ...cell, outputId: output.id, confirm };
        if (exploration.entity_id) await approveCell.mutateAsync(body);
        else await choose.mutateAsync(body);
      } catch (error) {
        const messages = cellCheckIssues(error);
        if (!messages) throw error;
        asked = true;
        ask(messages);
      }
    });
    if (!done || asked) return false;
    setQuestion(null);
    setReplacing(null);
    return true;
  };
  const actions: CellActions = {
    validate,
    clear: (cell) => void during(cell, "L’image reste validée", () => clear.mutateAsync(cell)),
    regenerate: (cell) =>
      void during(targetOf(cell), "L’image n’est pas partie", () =>
        relaunch([{ set: cell.set, extra: [], only: [cell.key] }]),
      ),
    replace: (cell) => {
      setQuestion(null);
      setReplacing(cell);
    },
    cellUsd: perCell,
    busy: disabled,
    pending: working,
    notes,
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
    sheetId && signal.mutate({ sheetId, signal: s });

  const started = board.sets.length > 0;
  const dated = datedCells(board.sets, concept);
  const cells = board.sets.flatMap((s) => s.cells);
  // « Tout valider »: every image seen here that nothing puts in doubt, one after the other.
  const sure = cells.filter(
    (c) =>
      awaitsAnswer(c) && !c.fresh && !isMaking(c) && c.issues.length === 0 && !dated.includes(c),
  );
  const validateAll = async () => {
    setValidatingAll(true);
    for (const c of sure) if (!(await validate(targetOf(c), c.output!))) break;
    setValidatingAll(false);
  };
  // A new concept and a sheet entirely from the former one: the next thing to do is to redo it.
  const setup = setupOpen ?? (!started || (dated.length > 0 && dated.length === cells.length));
  const aside = question ? (
    <CellQuestion
      key={question.output.id}
      question={question}
      busy={working.size > 0}
      onConfirm={() => void validate(question.cell, question.output, true)}
      onCancel={() => setQuestion(null)}
    />
  ) : replacing ? (
    <ReplacePanel
      cell={replacing}
      library={library.filter(
        ({ g }) => g.media === (available.find((s) => s.set === replacing.set)?.media ?? "image"),
      )}
      busy={working.size > 0}
      onTake={(output) => void validate(targetOf(replacing), output)}
      onClose={() => setReplacing(null)}
    />
  ) : null;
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
            ratio={words.frame ? `${words.frame.width} / ${words.frame.height}` : "3 / 4"}
            className="w-12"
          />
          <h2 className="mr-auto text-base font-semibold">{words.sheetTitle}</h2>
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
      {board.sets.length === 0 && aside}
      {board.sets.length > 0 && (
        <SheetProgress
          sheetId={sheetId ?? ""}
          board={board}
          paused={paused}
          conducted={conducted}
          busy={signal.isPending}
          error={
            signal.isError
              ? signal.error.message
              : relaunchFailed
                ? `Les images ne sont pas parties : ${relaunchFailed}`
                : !setup && all.isError
                  ? `Impossible de refaire une image pour l’instant : ${all.error.message}`
                  : null
          }
          onSignal={send_signal}
          onAdd={() => setSetupOpen(!setup)}
          entityId={exploration.entity_id}
          actions={actions}
          aside={aside}
          onPick={() => {
            setQuestion(null);
            setReplacing(null);
          }}
          validateAll={
            sure.length > 1
              ? {
                  cells: sure.length,
                  every: sure.length === cells.filter(awaitsAnswer).length,
                  busy: validatingAll || disabled,
                  onValidate: () => void validateAll(),
                }
              : undefined
          }
          relaunch={
            unkept.length > 0 && !running
              ? {
                  cells: unkept.reduce((n, r) => n + (r.only?.length ?? 0), 0),
                  usd: unkeptUsd,
                  busy: launch.isPending || validatingAll || disabled,
                  onRelaunch: () => {
                    setRelaunchFailed(null);
                    relaunch(unkept).catch((error: Error) => setRelaunchFailed(error.message));
                  },
                }
              : undefined
          }
        />
      )}
      {board.old.length > 0 && (
        <OldSheets
          images={board.old}
          busy={disabled || working.size > 0}
          onKeep={(cell, output) => void validate(cell, output)}
        />
      )}
    </div>
  );
}

interface CellQuestionProps {
  question: { cell: CellTarget; label: string; output: GenerationOutput; messages: string[] };
  busy: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}

/** An image in doubt taken for a cell: the image, what is in doubt, yes or no. It takes the
 * focus, so it is never asked out of sight (ST-25). */
function CellQuestion({ question, busy, onConfirm, onCancel }: CellQuestionProps) {
  const confirm = useRef<HTMLButtonElement>(null);
  useEffect(() => confirm.current?.focus(), []);
  const o = question.output;
  return (
    <div
      role="alertdialog"
      aria-label="Vérifier l’image"
      data-testid="cell-confirm"
      className="flex gap-3 rounded-card border border-candidate/60 bg-candidate-soft p-3 text-sm"
    >
      <Thumb
        src={assetContentUrl(o.asset.thumbnail_asset_id ?? o.asset.id)}
        alt="Image à vérifier"
        seed={o.id}
        ratio={String(mediaRatio({ kind: "image", width: o.asset.width, height: o.asset.height }))}
        className="w-16 shrink-0 self-start"
      />
      <div className="flex min-w-0 flex-col gap-2">
        <p className="font-medium text-ink">Valider cette image pour « {question.label} » ?</p>
        <ul className="list-disc pl-5 text-xs text-ink">
          {question.messages.map((m) => (
            <li key={m}>{m}</li>
          ))}
        </ul>
        <div className="flex flex-wrap gap-2">
          <Button ref={confirm} size="sm" disabled={busy} onClick={onConfirm}>
            Valider quand même
          </Button>
          <Button variant="ghost" size="sm" onClick={onCancel}>
            Annuler
          </Button>
        </div>
      </div>
    </div>
  );
}

/** « Remplacer »: the exploration's images; the one taken is validated for the cell. */
function ReplacePanel({
  cell,
  library,
  busy,
  onTake,
  onClose,
}: {
  cell: SheetCellView;
  library: readonly { o: GenerationOutput; g: Generation }[];
  busy: boolean;
  onTake: (output: GenerationOutput) => void;
  onClose: () => void;
}) {
  return (
    <section
      aria-label={`Remplacer l’image de ${cell.label}`}
      data-testid="cell-replace"
      className="flex flex-col gap-2 rounded-card border border-line bg-panel p-3"
    >
      <header className="flex items-center gap-2">
        <h3 className="mr-auto text-sm font-semibold">Que prendre pour « {cell.label} » ?</h3>
        <Button variant="ghost" size="sm" onClick={onClose}>
          Fermer
        </Button>
      </header>
      <ul className="flex max-h-[40vh] flex-wrap gap-2 overflow-y-auto p-0.5">
        {library.map(({ o, g }) => {
          const issues = outputIssues(o, g);
          return (
            <li key={o.id}>
              <button
                type="button"
                data-testid="replace-candidate"
                data-output-id={o.id}
                title={issues.map((i) => ISSUE_TEXT[i]).join("\n") || "Valider pour cette case"}
                disabled={busy}
                onClick={() => onTake(o)}
                className={cn(
                  "block overflow-hidden rounded-chip",
                  o.id === cell.output?.id && "ring-2 ring-ink",
                  issues.length > 0 && "ring-1 ring-candidate",
                )}
              >
                <Thumb
                  src={assetContentUrl(o.asset.thumbnail_asset_id ?? o.asset.id)}
                  alt={g.media === "video" ? "Vidéo de l’exploration" : "Image de l’exploration"}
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
  );
}

/** The next cell that waits for an answer, after `from`, going round. */
export function nextToValidate(
  cells: readonly SheetCellView[],
  from: SheetCellView | null,
): SheetCellView | null {
  const at = from ? cells.findIndex((c) => c.set === from.set && c.key === from.key) : -1;
  const round = [...cells.slice(at + 1), ...cells.slice(0, Math.max(0, at))];
  return round.find(awaitsAnswer) ?? null;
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
  conducted = false,
  busy,
  error,
  onSignal,
  srcOf,
  actions,
  relaunch,
  validateAll,
  aside,
  onPick,
  onAdd,
  entityId,
}: {
  sheetId: string;
  board: SheetBoard;
  paused: boolean;
  /** The Autopilot makes it: its bar pauses it, not the sheet. */
  conducted?: boolean;
  busy: boolean;
  error: string | null;
  onSignal: (signal: "pause" | "resume" | "cancel") => void;
  /** Images to show in place of the stored ones (the /dev/ui gallery). */
  srcOf?: (output: GenerationOutput) => string | undefined;
  actions?: CellActions;
  relaunch?: { cells: number; usd: number | null; busy?: boolean; onRelaunch: () => void };
  /** « Tout valider »: the images nothing puts in doubt; `every`: all those that wait. */
  validateAll?: { cells: number; every: boolean; busy: boolean; onValidate: () => void };
  /** A question about a cell, shown under the image in large. */
  aside?: ReactNode;
  /** The person turned to another cell. */
  onPick?: () => void;
  /** Opens the choice of other sets and cells to make. */
  onAdd?: () => void;
  /** The character the sheet is for: « Ajouter aux références » proposes it first. */
  entityId?: string | null;
}) {
  const running = board.running;
  const progress = sheetProgress(board.sets);
  const all = board.sets.flatMap((s) => s.cells);
  const validated = all.filter((c) => c.reference === "approved").length;
  const [picked, setPicked] = useState<string | null>(null);
  /** The version looked at in large, when it is not the cell's own (output id). */
  const [version, setVersion] = useState<string | null>(null);
  const stage = useRef<HTMLDivElement>(null);
  const [turns, setTurns] = useState(0);
  useEffect(() => {
    // On a narrow screen the image is above the list: a click there must show something.
    const box = turns > 0 ? stage.current?.getBoundingClientRect() : undefined;
    if (box && (box.bottom < 160 || box.top > window.innerHeight - 160)) {
      stage.current!.scrollIntoView({ block: "start" });
    }
  }, [turns]);
  const current =
    all.find((c) => cellId(c) === picked) ?? nextToValidate(all, null) ?? all[0] ?? null;
  /** The image shown for a cell in large: a version picked, a new one to answer, or its own. */
  const viewOf = (c: SheetCellView) =>
    cellImages(c).find((o) => o.id === version) ?? (isMaking(c) ? null : c.fresh) ?? c.output;
  const pick = (c: SheetCellView) => {
    setPicked(cellId(c));
    setVersion(null);
    setTurns((n) => n + 1);
    onPick?.();
  };
  // Validating from the stage moves on, once it is done: a refusal or a question stays.
  const flow: CellActions | undefined = actions && {
    ...actions,
    validate: async (target, output, confirm) => {
      const cell = all.find((c) => cellId(c) === cellId(target)) ?? null;
      const onStage = cell !== null && cell === current;
      if ((await actions.validate(target, output, confirm)) === false) return false;
      setVersion(null);
      const next = nextToValidate(all, cell);
      if (onStage && next) {
        // Unless the person went elsewhere meanwhile.
        setPicked((p) => (p === null || p === cellId(cell) ? cellId(next) : p));
      }
      return true;
    },
    regenerate: actions.regenerate
      ? (cell) => {
          pick(cell); // its new image arrives where one looks
          actions.regenerate!(cell);
        }
      : undefined,
  };
  // The viewer walks every cell with an image, set after set: the whole sheet, or one cell.
  const shown = board.sets.flatMap((s) =>
    s.cells.flatMap((c) => {
      const output = viewOf(c);
      return output ? [{ cell: c, setLabel: s.label, output }] : [];
    }),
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
    flow
      ? (item, close) => {
          const found = shown.find((s) => s.output.id === item.id);
          return found ? (
            <CellViewerActions
              cell={found.cell}
              output={found.output}
              actions={flow}
              close={() => {
                close();
                pick(found.cell);
              }}
            />
          ) : null;
        }
      : undefined,
  );
  const open = (cell: SheetCellView) => openViewer(shown.findIndex((s) => s.cell === cell));

  // The cell in large is what Claude sees (ST-22): « Change sa veste » means this image.
  const large = current && viewOf(current);
  const inLarge = media.find((m) => m.id === large?.id);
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
        pick(to);
      } else if (
        event.key.toLowerCase() === "a" &&
        flow &&
        !flow.busy &&
        !aside &&
        large &&
        !isValidated(current, large) &&
        !isMaking(current) &&
        !flow.pending?.has(cellId(current))
      ) {
        void flow.validate(targetOf(current), large, doubtsOf(current, large).length > 0);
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
          prêtes,{" "}
          <span className="font-medium text-ink tabular-nums" data-testid="sheet-kept">
            {validated}
          </span>{" "}
          validée{validated > 1 ? "s" : ""}
        </p>
        {validateAll && (
          <Button
            variant="outline"
            data-testid="validate-all"
            title={validateAll.every ? undefined : "Les autres ont une remarque à lire d’abord"}
            disabled={validateAll.busy}
            onClick={validateAll.onValidate}
          >
            <Check aria-hidden="true" />
            {validateAll.every
              ? `Tout valider (${validateAll.cells})`
              : `Valider les ${validateAll.cells} sans remarque`}
          </Button>
        )}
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
            disabled={busy || relaunch.busy || relaunch.usd === null}
            onClick={relaunch.onRelaunch}
          >
            <RefreshCw aria-hidden="true" />
            {relaunch.cells > 1
              ? `Refaire les ${relaunch.cells} non validées`
              : "Refaire la non validée"}
            {relaunch.usd !== null && <CostChip usd={relaunch.usd} state="estimate" />}
          </Button>
        )}
        {running && !conducted && (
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
            <div
              ref={stage}
              className="w-full shrink-0 @3xl:sticky @3xl:top-0 @3xl:w-2/5 @3xl:max-w-lg @3xl:self-start"
            >
              <CellStage
                key={cellId(current)}
                cell={current}
                view={large}
                onView={(o) => setVersion(o.id)}
                aside={aside}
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
                      onSelect={() => pick(c)}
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

/** A cell's actions in the viewer: validate, make again (ST-18). What puts the image in doubt
 * is said here too: the page behind is out of sight (ST-25). */
function CellViewerActions({
  cell,
  output: o,
  actions,
  close,
}: {
  cell: SheetCellView;
  output: GenerationOutput;
  actions: CellActions;
  /** Leaves the viewer for the cell on the stage. */
  close: () => void;
}) {
  const making = isMaking(cell);
  const pending = actions.pending?.has(cellId(cell)) ?? false;
  const price = actions.cellUsd[cell.set];
  const doubts = doubtsOf(cell, o);
  return (
    <div className="flex items-center gap-2" role="group" aria-label="Actions de la case">
      {doubts.length > 0 && (
        <span className="text-sm text-candidate" data-testid="viewer-issues">
          {doubts.map((i) => ISSUE_TEXT[i]).join(" · ")}
        </span>
      )}
      {isValidated(cell, o) ? (
        <span className="text-sm text-approved" data-testid="viewer-validated">
          Validée
        </span>
      ) : (
        <Button
          size="sm"
          variant="outline"
          data-testid="viewer-approve"
          disabled={actions.busy || pending || making}
          onClick={async () => {
            const done = await actions.validate(targetOf(cell), o, doubts.length > 0);
            if (done === false) close(); // why is said beside the cell
          }}
        >
          <Check aria-hidden="true" />
          {doubts.length > 0 ? "Valider quand même" : "Valider"}
        </Button>
      )}
      {actions.regenerate && !cell.key.startsWith("free_") && (
        <Button
          size="sm"
          variant="outline"
          data-testid="viewer-regenerate"
          disabled={actions.busy || pending || making || price === undefined}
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
        ne l’avez pas validée pour une case.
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
                Valider pour « {img.label} »
              </Button>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
