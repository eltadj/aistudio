/** S18 « Qualité » (ADR 0019): what the checks of the studio are worth, in words and in lines. */
import type { components } from "@studio/ts-types/api";

export type Learning = components["schemas"]["LearningOut"];
export type Calibration = components["schemas"]["CalibrationOut"];
export type ConfidenceBin = components["schemas"]["ConfidenceBinOut"];
export type Share = components["schemas"]["ShareOut"];
export type ReferenceChoice = components["schemas"]["ReferenceChoiceOut"];
export type Faces = components["schemas"]["FacesOut"];
export type UniverseFaces = components["schemas"]["UniverseFacesOut"];

const PERCENT = new Intl.NumberFormat("fr-FR", { style: "percent", maximumFractionDigits: 0 });
const POINTS = new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 0 });

/** 0.523 → « 52 % ». */
export function percent(value: number): string {
  return PERCENT.format(value);
}

/** How far two percentages are: 0.284 → « 28 points ». */
export function points(value: number): string {
  const said = Math.round(value * 100);
  return `${POINTS.format(said)} point${said > 1 ? "s" : ""}`;
}

export function clips(count: number): string {
  return `${count} clip${count > 1 ? "s" : ""}`;
}

export interface Tile {
  id: string;
  label: string;
  value: string;
  hint: string;
}

/** What a share says; before the first clip there is nothing to say. */
function shareText({ right, clips: count }: Share): string {
  return count === 0 ? "—" : percent(right / count);
}

export function tilesOf(learning: Learning): Tile[] {
  const { calibration, first_pass, first_pass_days, audits, decisions, needed } = learning;
  const left = Math.max(0, needed - decisions);
  return [
    {
      id: "first",
      label: "Bons du premier coup",
      value: shareText(first_pass),
      hint: first_pass.clips
        ? `${first_pass.right} sur ${clips(first_pass.clips)} en ${first_pass_days} jours`
        : "Aucun clip décidé pour l’instant",
    },
    {
      id: "decisions",
      label: "Clips que vous avez jugés",
      value: String(decisions),
      hint: left
        ? `Encore ${left} avant que le studio corrige sa confiance`
        : "Assez pour que le studio corrige sa confiance",
    },
    {
      id: "error",
      label: "Écart entre sa confiance et vos choix",
      value: calibration ? points(usedError(calibration)) : "—",
      hint: !calibration
        ? "Mesuré dès qu’il y a assez de décisions"
        : calibration.active
          ? `${points(calibration.error_before)} avant correction`
          : "Sa confiance est déjà juste : rien n’est corrigé",
    },
    {
      id: "audits",
      label: "Contrôles au hasard",
      value: shareText(audits),
      hint: audits.clips
        ? `${audits.right} sur ${clips(audits.clips)} étaient bons`
        : `${percent(learning.audit_share)} des clips sûrs vous sont montrés quand même`,
    },
  ];
}

/** The error of what the studio says today. */
export function usedError(calibration: Calibration): number {
  return calibration.active ? calibration.error_after : calibration.error_before;
}

export interface ChartPoint {
  series: "before" | "after";
  said: number;
  kept: number;
  clips: number;
}

export const SERIES = {
  before: { label: "Avant correction", dot: "bg-series-1", line: "text-series-1" },
  after: { label: "Après correction", dot: "bg-series-2", line: "text-series-2" },
} as const;

/** The points of the chart, from the left to the right; a correction that is not used is not
 * drawn. */
export function chartPoints(calibration: Calibration): ChartPoint[] {
  const of = (series: ChartPoint["series"], bins: ConfidenceBin[]) =>
    bins.map((b) => ({ series, ...b }));
  return [
    ...of("before", calibration.before),
    ...(calibration.active ? of("after", calibration.after) : []),
  ].sort((a, b) => a.said - b.said || a.series.localeCompare(b.series));
}

/** A point in a sentence. */
export function pointText(point: ChartPoint): string {
  const who = point.series === "after" ? "Corrigé, le studio" : "Le studio";
  return `${who} se disait sûr à ${percent(point.said)} ; vous avez gardé ${percent(point.kept)} de ces ${clips(point.clips)}`;
}

/** The nearest point to a place of the drawing (0 to 1, from the bottom left). */
export function nearestPoint(all: ChartPoint[], x: number, y: number): number | null {
  let best: number | null = null;
  let least = Infinity;
  all.forEach((p, i) => {
    const far = Math.hypot(p.said - x, p.kept - y);
    if (far < least) [best, least] = [i, far];
  });
  return best;
}

/** Where the studio is with the faces of a universe, in a sentence (M9-04). */
export function facesText({ people, lesson }: UniverseFaces, needed: number): string {
  if (lesson) {
    const before = percent(lesson.mistakes_before);
    return lesson.active
      ? `Il se trompe de personnage sur ${percent(lesson.mistakes_after)} des images, contre ${before} avant d’apprendre.`
      : `Il ne se trompe que sur ${before} des images : ce qu’il a appris ne ferait pas mieux, il ne s’en sert pas.`;
  }
  const short = people.filter((p) => p.figures < needed);
  if (people.length < 2) return "Il lui faut deux personnages au moins.";
  return short.length > 0
    ? `Il apprend à partir de ${needed} images de deux personnages, prises dans les clips que vous avez jugés.`
    : "Il a de quoi apprendre : ce sera fait cette nuit.";
}

/** « 71 % (5 sur 7) », or nothing to say yet. */
export function countedShare({ right, clips }: Share): string {
  return clips === 0 ? "—" : `${percent(right / clips)} (${right} sur ${clips})`;
}

/** Where the test of the reference images is, in a sentence (M9-06). */
export function choiceText(choice: ReferenceChoice): string {
  const { learned, rules } = choice;
  const compared = `${countedShare(learned)} de clips bons du premier coup, contre ${countedShare(rules)} avec ses règles`;
  switch (choice.stage) {
    case "off":
      return "Il suit ses règles pour tous les clips.";
    case "waiting":
      return `Il suit ses règles pour tous les clips. Après ${choice.needed} clips jugés, il en essaiera d’autres sur la moitié des nouveaux. Vous en êtes à ${choice.decided}.`;
    case "trial":
      return `Essai en cours sur ${choice.trial} clips : la moitié suit ses règles, l’autre essaie d’autres choix.`;
    case "kept":
      return `Oui : ${compared}. Il choisit ainsi pour presque tous les nouveaux clips.`;
    case "dropped":
      return `Non : ${compared}. Il est revenu à ses règles pour tous les clips.`;
  }
}
