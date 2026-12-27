/** « Quel modèle de vidéo filme le mieux ? » (M9-07, ADR 0020), in words. */
import type { components } from "@studio/ts-types/api";
import { assetContentUrl } from "./browser-api";
import { listNames } from "./episode";
import { formatUsd } from "./format";
import { assetMedia } from "./lab";
import type { MediaItem } from "./media";

export type ModelTrials = components["schemas"]["ModelTrialsOut"];
export type FilmModel = components["schemas"]["FilmModelOut"];
export type TrialShot = components["schemas"]["TrialShotOut"];
export type Trial = components["schemas"]["TrialOut"];

/** Who films the episodes, in a sentence; `picked` is the one a person chose (ST-51). */
export function whoFilms({ models, shots }: ModelTrials, picked: string | null = null): string {
  const first = models.find((m) => m.first);
  if (!first) return "Aucun modèle de vidéo n’est configuré.";
  if (picked) {
    return `Vous avez choisi ${picked} : il filme tous vos prochains plans. Ce que disent les essais sert quand le modèle des vidéos est « au choix du studio ».`;
  }
  if (models.length === 1) {
    return `${first.name} filme tous vos plans : c’est le seul modèle de vidéo configuré.`;
  }
  const others = new Map<string, TrialShot[]>();
  for (const shot of shots) {
    if (shot.chosen === first.name) continue;
    others.set(shot.chosen, [...(others.get(shot.chosen) ?? []), shot]);
  }
  if (others.size === 0) {
    return `${first.name} filme tous vos plans. Un autre modèle prend sa place sur un type de plan s’il le réussit nettement mieux, à un prix proche.`;
  }
  const told = [...others].map(
    ([name, kinds]) => `${name} pour ${listNames(kinds.map((k) => kindOf(k.label)))}`,
  );
  return `${first.name} filme vos plans, sauf ceux qu’un autre réussit nettement mieux : ${listNames(told)}.`;
}

/** « Un visage » → « « un visage » ». */
function kindOf(label: string): string {
  return `«\u00a0${label.charAt(0).toLowerCase()}${label.slice(1)}\u00a0»`;
}

/** What to know of a model before reading its figures; null: nothing. */
export function modelNote(model: FilmModel, first: FilmModel | undefined): string | null {
  if (model.first) return "Il filme par défaut";
  if (!model.dear || !first || first.usd_per_s === 0) return null;
  const times = Math.round(model.usd_per_s / first.usd_per_s);
  return times >= 2
    ? `${times} fois plus cher : jamais choisi tout seul`
    : "Plus cher : jamais choisi tout seul";
}

export function pricePerSecond(model: FilmModel): string {
  return `${formatUsd(model.usd_per_s)} / s`;
}

/** Those worth trying first: the ones nothing is known of, else all; never one too dear to be
 * chosen, unless a person ticks it. */
export function toTry(models: readonly FilmModel[]): string[] {
  const useful = models.filter((m) => !m.dear);
  const unknown = useful.filter((m) => m.trials.clips === 0);
  return (unknown.length > 0 ? unknown : useful).map((m) => m.id);
}

export function trialText(trial: Trial): string {
  switch (trial.status) {
    case "filming":
      return "En cours";
    case "failed":
      return "Pas jugé";
    default:
      return trial.right ? "Réussi" : "Raté";
  }
}

/** Every clip there is, in the order of the page: the viewer goes from one to the next. */
export function trialMedia(
  shots: readonly TrialShot[],
  srcOf: (assetId: string) => string = assetContentUrl,
): MediaItem[] {
  return shots.flatMap((shot) =>
    shot.last.flatMap((t) =>
      t.clip
        ? [
            {
              ...assetMedia(t.clip, `${shot.label} · ${t.model}`, t.id),
              src: srcOf(t.clip.id),
              thumbSrc: t.clip.thumbnail_asset_id ? srcOf(t.clip.thumbnail_asset_id) : null,
            },
          ]
        : [],
    ),
  );
}

/** Why this amount cannot be allowed for a night, else null. */
export function nightProblem(text: string, most: number): string | null {
  const usd = Number(text.replace(",", "."));
  if (text.trim() === "" || !Number.isFinite(usd) || usd <= 0) return "Indiquez un montant.";
  return usd > most ? `${formatUsd(most)} par nuit au plus.` : null;
}
