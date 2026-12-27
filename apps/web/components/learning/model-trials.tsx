"use client";

import { Check, Loader2, X } from "lucide-react";
import { useState } from "react";
import type { UseQueryResult } from "@tanstack/react-query";
import type { Estimate } from "@/components/lab/launch-button";
import { PaidButton } from "@/components/lab/paid-button";
import { MediaCard } from "@/components/media/media-card";
import { Zoomable } from "@/components/media/zoomable";
import { Button } from "@/components/ui/button";
import { ApiError } from "@/lib/browser-api";
import { formatUsd } from "@/lib/format";
import { countedShare } from "@/lib/learning";
import {
  useLaunchTrials,
  useModelTrials,
  useNightBudget,
  useTrialsEstimate,
} from "@/lib/learning-queries";
import { type MediaItem, formatDuration } from "@/lib/media";
import {
  type FilmModel,
  type ModelTrials,
  type Trial,
  modelNote,
  nightProblem,
  pricePerSecond,
  toTry,
  trialMedia,
  trialText,
  whoFilms,
} from "@/lib/model-trials";
import { useModelChoice } from "@/lib/studio-model-queries";
import { toast } from "@/lib/toast";
import { cn } from "@/lib/utils";
import { useViewer } from "@/lib/viewer";

const STILL = { width: 108, height: 192 };

function said(error: unknown): string {
  return error instanceof ApiError ? error.message : "Le studio ne répond pas.";
}

/** « Quel modèle de vidéo filme le mieux ? » (M9-07, ADR 0020): the same few shots for every
 * model, judged like the clips of an episode, and who films what since then. */
export function ModelTrialsPanel() {
  const trials = useModelTrials();
  const launch = useLaunchTrials();
  const night = useNightBudget();
  const [picked, setPicked] = useState<string[] | null>(null);
  const data = trials.data;
  const choice = useModelChoice("video").data;
  const byHand = choice?.chosen ? data?.models.find((m) => m.id === choice.backend_id) : null;
  const chosen = picked ?? (data ? toTry(data.models) : []);
  const estimate = useTrialsEstimate(chosen, Boolean(data?.ready));
  if (!data) {
    return trials.isError ? (
      <p role="alert" className="text-sm text-danger">
        Les essais des modèles sont indisponibles : {said(trials.error)}
      </p>
    ) : (
      <div aria-busy="true" className="h-32 rounded-card border border-line bg-panel">
        <span className="sr-only">Chargement des essais des modèles</span>
      </div>
    );
  }
  return (
    <ModelTrialsSection
      trials={data}
      byHand={byHand?.name ?? null}
      picked={chosen}
      onPick={setPicked}
      estimate={estimate}
      launching={launch.isPending}
      onLaunch={(usd) =>
        launch.mutate(
          { models: chosen, confirm_usd: usd },
          { onSuccess: () => toast("Les essais sont lancés.") },
        )
      }
      saving={night.isPending}
      onNight={(usd) =>
        night.mutate(usd, {
          onSuccess: () =>
            toast(
              usd === null
                ? "Le studio n’essaiera plus de modèle la nuit."
                : `Le studio peut dépenser ${formatUsd(usd)} par nuit en essais.`,
            ),
        })
      }
      error={launch.error ?? night.error}
    />
  );
}

export function ModelTrialsSection({
  trials,
  byHand = null,
  picked,
  onPick,
  estimate,
  launching,
  onLaunch,
  saving,
  onNight,
  error = null,
  srcOf,
  id = "quality",
}: {
  trials: ModelTrials;
  /** The model a person chose for every video: it comes before what the trials say. */
  byHand?: string | null;
  picked: readonly string[];
  onPick: (models: string[]) => void;
  estimate: Pick<UseQueryResult<Estimate>, "data" | "isFetching" | "isError" | "error">;
  launching: boolean;
  onLaunch: (usd: number | null) => void;
  saving: boolean;
  onNight: (usd: number | null) => void;
  error?: unknown;
  srcOf?: (assetId: string) => string;
  id?: string;
}) {
  const { models, shots, running } = trials;
  const tried = trials.shots.some((s) => s.last.length > 0);
  const blocked =
    models.length === 0
      ? "Aucun modèle de vidéo n’est configuré"
      : !trials.ready
        ? "Claude n’est pas configuré : personne ne jugerait les clips"
        : running > 0
          ? `${running} clip${running > 1 ? "s" : ""} d’essai en cours`
          : picked.length === 0
            ? "Choisissez un modèle à essayer"
            : null;
  return (
    <section
      aria-labelledby={`${id}-models`}
      className="space-y-4"
      data-testid="model-trials"
      data-running={running}
    >
      <div>
        <h2 id={`${id}-models`} className="text-sm font-medium">
          Quel modèle de vidéo filme le mieux ?
        </h2>
        <p className="mt-1 max-w-2xl text-sm text-ink-muted" data-testid="who-films">
          {whoFilms(trials, byHand)}
        </p>
        <p className="mt-1 max-w-2xl text-sm text-ink-muted">
          Le studio compare vos décisions et des clips d’essai : les {shots.length} mêmes plans de{" "}
          {trials.seconds} secondes, filmés par chaque modèle puis jugés par Claude.
        </p>
      </div>
      {models.length > 0 && (
        <ModelTable models={models} picked={picked} onPick={onPick} disabled={running > 0} />
      )}
      <PaidButton
        quiet
        label="Lancer les essais"
        testId="launch-trials"
        estimate={estimate}
        blocked={blocked}
        pending={launching}
        onLaunch={onLaunch}
      />
      {error !== null && (
        <p role="alert" className="text-sm text-danger">
          C’est refusé : {said(error)}
        </p>
      )}
      {tried && <TrialShots trials={trials} srcOf={srcOf} />}
      {trials.ready && models.length > 0 && (
        <NightForm key={trials.night_usd} trials={trials} saving={saving} onNight={onNight} />
      )}
    </section>
  );
}

function ModelTable({
  models,
  picked,
  onPick,
  disabled,
}: {
  models: readonly FilmModel[];
  picked: readonly string[];
  onPick: (models: string[]) => void;
  disabled: boolean;
}) {
  const first = models.find((m) => m.first);
  const several = models.length > 1;
  const toggle = (id: string) =>
    onPick(picked.includes(id) ? picked.filter((p) => p !== id) : [...picked, id]);
  return (
    <div className="overflow-x-auto rounded-card border border-line bg-panel">
      <table className="w-full text-sm">
        <caption className="sr-only">Ce que vaut chaque modèle de vidéo</caption>
        <thead className="text-left text-xs text-ink-muted">
          <tr className="border-b border-line">
            <th scope="col" className="px-4 py-2 font-normal">
              Modèle
            </th>
            <th scope="col" className="px-4 py-2 text-right font-normal">
              Prix
            </th>
            <th scope="col" className="px-4 py-2 text-right font-normal">
              Essais réussis
            </th>
            <th scope="col" className="px-4 py-2 text-right font-normal">
              Vos clips bons du premier coup
            </th>
          </tr>
        </thead>
        <tbody>
          {models.map((m) => {
            const note = modelNote(m, first);
            return (
              <tr
                key={m.id}
                className="border-b border-line last:border-0"
                data-testid="film-model"
                data-model={m.id}
              >
                <th scope="row" className="px-4 py-2 text-left font-normal">
                  <label className="flex items-center gap-3">
                    {several && (
                      <input
                        type="checkbox"
                        aria-label={`Essayer ${m.name}`}
                        className="size-4 accent-claude"
                        checked={picked.includes(m.id)}
                        disabled={disabled}
                        onChange={() => toggle(m.id)}
                      />
                    )}
                    <span>
                      {m.name}
                      {note && <span className="block text-xs text-ink-muted">{note}</span>}
                    </span>
                  </label>
                </th>
                <td className="px-4 py-2 text-right whitespace-nowrap tabular-nums">
                  {pricePerSecond(m)}
                </td>
                <td className="px-4 py-2 text-right tabular-nums">{countedShare(m.trials)}</td>
                <td className="px-4 py-2 text-right tabular-nums">{countedShare(m.clips)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function TrialShots({
  trials,
  srcOf,
}: {
  trials: ModelTrials;
  srcOf?: (assetId: string) => string;
}) {
  const items = trialMedia(trials.shots, srcOf);
  const open = useViewer(items);
  const several = trials.models.length > 1;
  const beside = trials.shots.some((shot) => shot.last.length > 1); // clips of several models to compare
  return (
    <ul
      className={cn(
        "grid gap-3",
        beside ? "md:grid-cols-2 xl:grid-cols-3" : "grid-cols-2 md:grid-cols-3 xl:grid-cols-6",
      )}
    >
      {trials.shots.map((shot) => (
        <li
          key={shot.label}
          className="space-y-3 rounded-card border border-line bg-panel p-3"
          data-testid="trial-shot"
        >
          <div>
            <h3 className="text-sm font-medium">{shot.label}</h3>
            {several && <p className="text-xs text-ink-muted">Filmé par {shot.chosen}</p>}
          </div>
          <ul className="flex flex-wrap gap-3">
            {shot.last.map((trial) => (
              <li key={trial.id} className={cn("space-y-1", beside ? "w-20" : "w-27")}>
                <TrialStill
                  trial={trial}
                  shot={shot.label}
                  item={items.find((i) => i.id === trial.id)}
                  onOpen={() => open(items.findIndex((i) => i.id === trial.id))}
                />
                <TrialVerdict trial={trial} name={several ? trial.model : null} />
              </li>
            ))}
          </ul>
        </li>
      ))}
    </ul>
  );
}

function TrialStill({
  trial,
  shot,
  item,
  onOpen,
}: {
  trial: Trial;
  shot: string;
  item: MediaItem | undefined;
  onOpen: () => void;
}) {
  if (!item) {
    return (
      <div
        className="flex aspect-9/16 w-full items-center justify-center rounded-card bg-raised text-xs text-ink-muted"
        aria-hidden="true"
      >
        {trial.status === "filming" ? <Loader2 className="size-4 animate-spin" /> : "—"}
      </div>
    );
  }
  return (
    <Zoomable
      label={`l’essai de ${trial.model}, ${shot}, ${formatDuration(item.durationMs)}`}
      onOpen={onOpen}
      className="w-full"
    >
      <MediaCard item={item} {...STILL} fluid />
    </Zoomable>
  );
}

function TrialVerdict({ trial, name }: { trial: Trial; name: string | null }) {
  const judged = trial.right !== null;
  return (
    <div className="text-xs" data-testid="trial-verdict" data-status={trial.status}>
      {name && <p className="truncate text-ink-muted">{name}</p>}
      <p className="flex items-center gap-1">
        {judged &&
          (trial.right ? (
            <Check aria-hidden="true" className="size-3.5 text-approved" />
          ) : (
            <X aria-hidden="true" className="size-3.5 text-danger" />
          ))}
        {trialText(trial)}
      </p>
      {trial.wrong.length > 0 && <p className="text-ink-muted">{trial.wrong[0]}</p>}
    </div>
  );
}

function NightForm({
  trials,
  saving,
  onNight,
}: {
  trials: ModelTrials;
  saving: boolean;
  onNight: (usd: number | null) => void;
}) {
  const { night_usd: allowed, max_night_usd: most } = trials;
  const [text, setText] = useState(String(allowed ?? 3).replace(".", ","));
  const problem = nightProblem(text, most);
  const usd = Number(text.replace(",", "."));
  return (
    <form
      className="space-y-2 rounded-card border border-line bg-panel p-4"
      data-testid="night-trials"
      data-allowed={allowed ?? "none"}
      onSubmit={(e) => {
        e.preventDefault();
        if (!problem) onNight(usd);
      }}
    >
      <h3 className="text-sm font-medium">Essayer les nouveaux modèles la nuit</h3>
      <p className="max-w-2xl text-sm text-ink-muted">
        {allowed === null
          ? "Le studio ne lance rien tout seul. Autorisez un montant, et chaque nouveau modèle sera essayé la nuit suivante, puis"
          : `Autorisé : jusqu’à ${formatUsd(allowed)} par nuit. Chaque nouveau modèle est essayé la nuit suivante, puis`}{" "}
        tous les {trials.every_days} jours. Un modèle trop cher pour être choisi tout seul n’est
        essayé que si vous le lancez.
      </p>
      <div className="flex flex-wrap items-center gap-2">
        <label className="flex items-center gap-2 text-sm">
          Au plus
          <input
            type="text"
            inputMode="decimal"
            value={text}
            onChange={(e) => setText(e.target.value)}
            aria-invalid={problem !== null}
            className="h-8 w-20 rounded-chip border border-line bg-canvas px-2 text-right tabular-nums"
          />
          $ par nuit
        </label>
        <Button
          type="submit"
          variant="outline"
          size="sm"
          disabled={saving || problem !== null || usd === allowed}
        >
          {allowed === null ? "Autoriser" : "Changer le montant"}
        </Button>
        {allowed !== null && (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            disabled={saving}
            onClick={() => onNight(null)}
          >
            Arrêter
          </Button>
        )}
        {problem && <span className="text-xs text-danger">{problem}</span>}
      </div>
    </form>
  );
}
