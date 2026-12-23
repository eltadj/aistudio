/**
 * The Autopilot of a guided journey (docs/plan.md 17.10; L2-09): what the envelope box, the
 * frieze of its actions and its stops say. The run itself is the API's (`AutopilotRunOut`).
 */
import type { components } from "@studio/ts-types/api";

export type AutopilotRun = components["schemas"]["AutopilotRunOut"];
export type AutopilotEstimate = components["schemas"]["AutopilotEstimateOut"];
export type AutopilotStepKey = AutopilotRun["steps"][number]["key"];
export type StopReason = NonNullable<AutopilotRun["stop"]>["reason"];
/** What a person allows before the start. */
export type Envelope = components["schemas"]["Envelope-Input"];

/** What each step makes, by its name on screen. */
export const STEP_LABELS: Record<AutopilotStepKey, string> = {
  profile: "Fiche",
  concepts: "Concepts",
  sheet: "Planche",
  voices: "Voix",
};

/** Where each step shows in the journey (`?step=`). */
export const STEP_VIEWS: Record<AutopilotStepKey, number> = {
  profile: 3,
  concepts: 4,
  sheet: 7,
  voices: 11,
};

/** A run that conducts its journey, or waits to go on. */
export function isOpen(run: AutopilotRun | null | undefined): boolean {
  return run?.status === "running" || run?.status === "paused" || run?.status === "stopped";
}

export function isConducting(run: AutopilotRun | null | undefined): boolean {
  return run?.status === "running" || run?.status === "paused";
}

/** The step under way: the one running, else the first planned. */
export function currentStep(run: AutopilotRun): AutopilotStepKey | null {
  const step =
    run.steps.find((s) => s.status === "running") ?? run.steps.find((s) => s.status === "planned");
  return step?.key ?? null;
}

/** Where the run is: the step it does, else the one it stopped at. */
export function placeOf(run: AutopilotRun | null): AutopilotStepKey | null {
  if (!run) return null;
  if (isConducting(run)) return currentStep(run);
  const at = run.stop?.step;
  return at && at in STEP_VIEWS ? (at as AutopilotStepKey) : null;
}

/**
 * The step of the journey the screen moves to, null to stay: it follows the work as long as the
 * person looks at the step it was doing (`last`). A step can be over before the screen heard of
 * it: the screen then goes where the run stopped. A run found already stopped moves nothing.
 */
export function followedView(
  last: AutopilotStepKey | null,
  run: AutopilotRun | null,
  view: number,
): number | null {
  const at = placeOf(run);
  if (at === null || at === last) return null;
  if (last === null) return isConducting(run) ? STEP_VIEWS[at] : null;
  // Phases of several screens (concepts, comparison) count as the step's.
  const from = STEP_VIEWS[last];
  return view === from || view === from + 1 ? STEP_VIEWS[at] : null;
}

/** What is asked before the start: the total of the steps picked, still to do. */
export function pickedCost(
  estimate: AutopilotEstimate,
  picked: ReadonlySet<AutopilotStepKey>,
): { usd: number; actions: number } {
  const steps = estimate.steps.filter((s) => s.needed && picked.has(s.key));
  return {
    usd: steps.reduce((sum, s) => sum + s.usd, 0),
    actions: steps.reduce((sum, s) => sum + s.actions, 0),
  };
}

/** « 2,5 » or « 2.50 » as a number of dollars; null when it is not one. */
export function parseBudget(text: string): number | null {
  const clean = text.trim().replace(",", ".");
  if (!/^\d+(\.\d{1,4})?$/.test(clean)) return null;
  const value = Number(clean);
  return value > 0 ? value : null;
}

/** Why the envelope cannot start, or null. */
export function envelopeBlocked({
  budget,
  needed,
  stopAt,
  picked,
}: {
  budget: number | null;
  needed: number;
  stopAt: number;
  picked: number;
}): string | null {
  if (picked === 0) return "Choisissez au moins une étape.";
  if (budget === null) return "Indiquez un budget en dollars.";
  if (needed > budget * stopAt)
    return "Ce budget s’arrêtera avant la fin : augmentez-le, ou retirez une étape.";
  return null;
}

/** A larger envelope that lets a stopped run finish what it planned, in round half dollars. */
export function largerBudget(run: AutopilotRun, stopAt = 0.8): number {
  const left = run.steps
    .filter((s) => s.status === "running" || s.status === "planned")
    .reduce((sum, s) => sum + Math.max(0, s.estimated_usd - s.cost_usd), 0);
  const wanted = ((run.budget.spent_usd + left) / stopAt) * 1.1;
  const least = Number(run.envelope.budget_usd) + 0.5;
  return Math.ceil(Math.max(wanted, least) * 2) / 2;
}

/** What the bar offers after a stop, by its reason. */
export interface StopWay {
  /** The step to look at, and the words of that button. */
  look?: { step: number; label: string };
  /** What the person gives before going on: a budget, more actions, other words. */
  asks?: "budget" | "actions" | "instruction";
  /** The words of « continue ». */
  go: string;
}

export function stopWay(reason: StopReason, step: string): StopWay {
  const there = STEP_VIEWS[step as AutopilotStepKey] ?? STEP_VIEWS.sheet;
  switch (reason) {
    case "envelope":
      return { asks: "budget", go: "Augmenter et continuer" };
    case "actions":
      return { asks: "actions", go: "Autoriser et continuer" };
    case "content_policy":
    case "failed":
    case "cancelled":
      return { asks: "instruction", go: "Réessayer" };
    case "concept":
      return { look: { step: STEP_VIEWS.concepts, label: "Voir les concepts" }, go: "Continuer" };
    case "doubt":
      return { look: { step: there, label: "Voir les images" }, go: "Continuer ainsi" };
    case "references":
      return { look: { step: STEP_VIEWS.sheet, label: "Voir la planche" }, go: "Continuer" };
    case "canon":
      return { look: { step: 12, label: "Vérifier les références" }, go: "Terminer" };
  }
}

/** The journey of a run, at the step to look at: where it stopped, or what it is doing. */
export function runHref(universe: string, run: AutopilotRun): string {
  const at = currentStep(run);
  const step = run.stop
    ? (stopWay(run.stop.reason, run.stop.step).look?.step ??
      STEP_VIEWS[run.stop.step as AutopilotStepKey])
    : at && STEP_VIEWS[at];
  return `/u/${universe}/lab/${run.exploration_id}${step ? `?step=${step}` : ""}`;
}

/** Why a stopped run cannot go on yet, or null. */
export function waitingFor(run: AutopilotRun): string | null {
  if (run.ready || run.stop === null) return null;
  switch (run.stop.reason) {
    case "concept":
      return "Choisissez d’abord un concept.";
    case "references":
      return "Validez d’abord une image.";
    default:
      return null;
  }
}

/** « 6 actions · 0,42 $ sur 2 $ » */
export function usedShare(run: AutopilotRun): number {
  const cap = run.budget.cap_usd;
  return cap > 0 ? Math.min(1, (run.budget.spent_usd + run.budget.reserved_usd) / cap) : 0;
}
