/** Structured reference metadata (ReferenceAttrs, docs/plan.md 9): values and French labels. */

export interface Choice {
  value: string;
  label: string;
}

export const EXPRESSIONS: Choice[] = [
  { value: "neutral", label: "Neutre" },
  { value: "joy", label: "Joie" },
  { value: "anger", label: "Colère" },
  { value: "sadness", label: "Tristesse" },
  { value: "surprise", label: "Surprise" },
  { value: "fear", label: "Peur" },
];

export const POSES: Choice[] = [
  { value: "idle", label: "Au repos" },
  { value: "walk", label: "Marche" },
  { value: "run", label: "Course" },
  { value: "sit", label: "Assis" },
  { value: "point", label: "Désigne" },
  { value: "turn", label: "Demi-tour" },
];

export const LIGHTINGS: Choice[] = [
  { value: "day", label: "Jour" },
  { value: "night", label: "Nuit" },
  { value: "dusk", label: "Crépuscule" },
  { value: "interior", label: "Intérieur" },
  { value: "neutral", label: "Neutre" },
];

export const FRAMINGS: Choice[] = [
  { value: "extreme_close_up", label: "Très gros plan" },
  { value: "close_up", label: "Gros plan" },
  { value: "medium_close_up", label: "Plan rapproché" },
  { value: "medium", label: "Plan moyen" },
  { value: "medium_wide", label: "Plan américain" },
  { value: "wide", label: "Plan large" },
  { value: "insert", label: "Insert" },
];

/** Step of the angle control: the eight named views. */
export const YAW_STEP = 45;

/** Next yaw one step left (-1) or right (+1), wrapping from 180 to -135 and back. */
export function stepYaw(yaw: number, direction: -1 | 1): number {
  const snapped = Math.round(yaw / YAW_STEP) * YAW_STEP;
  let next = snapped + direction * YAW_STEP;
  if (next > 180) next -= 360;
  if (next <= -180) next += 360;
  return next;
}
