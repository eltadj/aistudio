"use client";

import { ArrowLeft, Ban, Pause, Play, Plus } from "lucide-react";
import { useMemo, useState } from "react";
import { CostChip } from "@/components/studio/cost-chip";
import { TagChip } from "@/components/studio/tag-chip";
import { Thumb } from "@/components/studio/thumb";
import { Button } from "@/components/ui/button";
import { assetContentUrl } from "@/lib/browser-api";
import { formatYaw } from "@/lib/format";
import {
  type CellState,
  type SheetSetView,
  latestSheetId,
  sheetProgress,
  sheetRequest,
  sheetRunning,
  sheetSets,
  tickedTotal,
} from "@/lib/journey";
import {
  isConflict,
  useLaunchSheet,
  useSheetEstimate,
  useSheetSignal,
} from "@/lib/journey-queries";
import { type Exploration, type Generation, type Model, modelLabel } from "@/lib/lab";
import { mediaRatio } from "@/lib/media";
import { cn } from "@/lib/utils";
import { LaunchButton } from "../launch-button";

/** Sets ticked when the step opens, if the kind has them (docs/plan.md S5 wireframe). */
const DEFAULT_SETS = ["views", "expressions"];
/** Free cells a set takes (`SheetSetRequest.extra`). */
const MAX_EXTRA = 6;
const CELL_HEIGHT = 120;

const STATE_LABELS: Record<CellState, string> = {
  waiting: "En attente",
  running: "En cours",
  done: "Prête",
  failed: "Échec",
  cancelled: "Annulée",
};

function Cell({ cell, src }: { cell: SheetSetView["cells"][number]; src?: string }) {
  const o = cell.output;
  const ratio = o
    ? mediaRatio({ kind: "image", width: o.asset.width, height: o.asset.height })
    : 3 / 4;
  const yaw = cell.attrs.view_yaw;
  const width = Math.round(CELL_HEIGHT * ratio);
  return (
    <li
      data-testid="sheet-cell"
      data-state={cell.state}
      data-key={cell.key}
      data-output-id={o?.id}
      data-yaw={yaw ?? undefined}
      className="flex flex-col gap-1"
      style={{ width }}
    >
      <div
        className={cn(
          "relative overflow-hidden rounded-chip bg-raised",
          (cell.state === "waiting" || cell.state === "running") && !o && "animate-pulse",
        )}
        style={{ height: CELL_HEIGHT, width }}
      >
        {o && (
          <Thumb
            src={src ?? assetContentUrl(o.asset.thumbnail_asset_id ?? o.asset.id)}
            alt={cell.label}
            seed={o.id}
            ratio={String(ratio)}
            rounded="rounded-none"
            className="h-full w-full object-contain"
          />
        )}
        {!o && (
          <span className="absolute inset-x-1 bottom-1 text-[0.6875rem] text-ink-muted">
            {STATE_LABELS[cell.state]}
          </span>
        )}
      </div>
      <span className="text-xs leading-tight break-words text-ink">
        {cell.label}
        {yaw !== null && yaw !== undefined && (
          <span className="ml-1 text-ink-muted tabular-nums">{formatYaw(yaw)}</span>
        )}
      </span>
    </li>
  );
}

/**
 * Step 7, Planche (docs/plan.md 17.7): sets to tick (views, expressions, poses) with their
 * cost and the total, a free expression or pose to add, then the launch; each set is one
 * generation with the chosen concept as identity reference, run one after the other so
 * « Pause » holds the next set. Below, the progress cell by cell of the latest sheet.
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

  const concept = exploration.concept_asset_id;
  const extraCount = Object.values(extras).reduce((n, e) => n + e.length, 0);
  const all = useSheetEstimate(
    exploration.id,
    model && concept ? { backend_id: model.backend_id, sets: [] } : null,
  );
  const available = all.data?.available ?? [];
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

  const sheetId = latestSheetId(generations);
  const sets = useMemo(
    () => (sheetId ? sheetSets([...generations], sheetId) : []),
    [generations, sheetId],
  );
  const running = sheetRunning(sets);

  if (!concept) {
    return (
      <section
        aria-label="Planche"
        data-testid="sheet-step"
        className="flex flex-col items-start gap-3 rounded-card border border-dashed border-line p-6"
      >
        <p className="text-sm text-ink-muted">
          La planche part du concept choisi : choisissez-en un à l’étape Comparer.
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
      { onSettled: () => setConfirming(false), onSuccess: () => setPaused(false) },
    );
  const reason = disabled
    ? "Exploration archivée : restaurez-la pour lancer."
    : !model
      ? "Aucun modèle d’image n’est disponible ici."
      : chosen.length === 0
        ? "Cochez au moins un ensemble."
        : running
          ? "Une planche est en cours : attendez-la ou annulez-la."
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

  return (
    <div className="flex flex-col gap-4" data-testid="sheet-step">
      <section
        aria-label="Ensembles de la planche"
        className="flex flex-col gap-3 rounded-card border border-line bg-panel p-4"
      >
        <header className="flex flex-wrap items-center gap-3">
          <Thumb
            src={assetContentUrl(concept)}
            alt="Concept choisi"
            seed={concept}
            ratio="3 / 4"
            className="w-12"
          />
          <h2 className="mr-auto text-sm font-semibold">7 · Planche depuis le concept choisi</h2>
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
                      placeholder={s.free === "pose" ? "pose libre" : "expression libre"}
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
            Total ≈{" "}
            <CostChip
              usd={selected.data?.estimated_usd ?? tickedTotal(prices, chosen)}
              state={selected.isFetching ? "pending" : "estimate"}
            />
          </span>
          <LaunchButton
            label="Lancer la planche"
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
        </footer>
        {launch.isError && (
          <p role="alert" className="text-xs text-danger">
            La planche n’est pas partie : {launch.error.message}
          </p>
        )}
      </section>
      {sets.length > 0 && sheetId && (
        <SheetProgress
          sheetId={sheetId}
          sets={sets}
          paused={paused}
          busy={signal.isPending}
          error={signal.isError ? signal.error.message : null}
          onSignal={send_signal}
        />
      )}
    </div>
  );
}

/**
 * The progress of a sheet cell by cell (step 7): a skeleton while a cell waits, its image
 * with its label and angle once stored, and « Pause », « Reprendre », « Annuler » while a set
 * still runs (the pause holds the next set).
 */
export function SheetProgress({
  sheetId,
  sets,
  paused,
  busy,
  error,
  onSignal,
  srcOf,
}: {
  sheetId: string;
  sets: SheetSetView[];
  paused: boolean;
  busy: boolean;
  error: string | null;
  onSignal: (signal: "pause" | "resume" | "cancel") => void;
  /** Images to show in place of the stored ones (the /dev/ui gallery). */
  srcOf?: (cell: SheetSetView["cells"][number]) => string | undefined;
}) {
  const running = sheetRunning(sets);
  const progress = sheetProgress(sets);
  return (
    <section
      aria-label="Progression de la planche"
      data-testid="sheet-progress"
      data-sheet-id={sheetId}
      className="flex flex-col gap-3"
    >
      <header className="flex flex-wrap items-center gap-2">
        <h3 className="mr-auto text-sm font-semibold">
          Planche ·{" "}
          <span className="tabular-nums" data-testid="sheet-count">
            {progress.done}/{progress.total}
          </span>{" "}
          cases
        </h3>
        {running && (
          <>
            {paused ? (
              <Button
                variant="outline"
                size="sm"
                disabled={busy}
                onClick={() => onSignal("resume")}
              >
                <Play aria-hidden="true" />
                Reprendre
              </Button>
            ) : (
              <Button
                variant="outline"
                size="sm"
                title="La pause prend effet après l’ensemble en cours"
                disabled={busy}
                onClick={() => onSignal("pause")}
              >
                <Pause aria-hidden="true" />
                Pause
              </Button>
            )}
            <Button variant="outline" size="sm" disabled={busy} onClick={() => onSignal("cancel")}>
              <Ban aria-hidden="true" />
              Annuler
            </Button>
          </>
        )}
      </header>
      {paused && running && (
        <p role="status" className="text-xs text-ink-muted">
          En pause : l’ensemble en cours se termine, les suivants attendent « Reprendre ».
        </p>
      )}
      {error && (
        <p role="alert" className="text-xs text-danger">
          {error}
        </p>
      )}
      {sets.map((s) => (
        <div key={s.generation.id} className="flex flex-col gap-1.5" data-set={s.set}>
          <span className="text-xs font-medium text-ink">{s.label}</span>
          <ul className="flex flex-wrap gap-2" aria-label={s.label}>
            {s.cells.map((c) => (
              <Cell key={c.key} cell={c} src={srcOf?.(c)} />
            ))}
          </ul>
        </div>
      ))}
    </section>
  );
}
