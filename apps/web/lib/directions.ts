/**
 * Directions of a place (ST-20): Claude proposes takes that really differ (architecture,
 * composition, mood, light), each with its own prompt, and each direction kept is one
 * generation. Pure, so unit-tested.
 */
import type { components } from "@studio/ts-types/api";
import { framedLike } from "./animate";
import { journeyWords } from "./journey-words";
import { type Estimate, type GenerationSpec, type Model, splitValues } from "./lab";

export type LocationDirection = components["schemas"]["LocationDirectionOut"];
export type DirectionAxis = LocationDirection["axis"];

/** A place is wide: its images open on the widest common frame, as a ratio or as a size. */
const PLACE_FRAME = journeyWords("location").frame!;

export const AXIS_LABELS: Record<DirectionAxis, string> = {
  architecture: "Architecture",
  composition: "Composition",
  mood: "Ambiance",
  light: "Lumière",
};

/** Directions asked by default. */
export const DIRECTIONS = 4;

/** One image of one direction: its prompt alone, wide, the model's other default values. */
export function directionSpec(model: Model, direction: Pick<LocationDirection, "prompt">) {
  const { params } = splitValues(model, "generate", {
    n_outputs: 1,
    ...framedLike(model.params, PLACE_FRAME),
  });
  const spec: GenerationSpec = {
    ir_version: "1",
    media: "image",
    operator: "generate",
    backend_id: model.backend_id,
    prompt: direction.prompt,
    references: [],
    params,
    n_outputs: 1,
    instruction: "",
    source_asset_id: null,
    planner_version: null,
  };
  return spec;
}

/** The estimate of several launches together: their sum, the first cap one of them would
 * overshoot, and a confirmation when one asks for it or the sum passes the threshold. */
export function totalEstimate(
  estimates: readonly (Estimate | undefined)[],
): Pick<Estimate, "estimated_usd" | "blocking" | "requires_confirmation"> | undefined {
  if (estimates.length === 0 || estimates.some((e) => e === undefined)) return undefined;
  const all = estimates as readonly Estimate[];
  const usd = all.reduce((sum, e) => sum + e.estimated_usd, 0);
  return {
    estimated_usd: usd,
    blocking: all.find((e) => e.blocking)?.blocking ?? null,
    requires_confirmation:
      all.some((e) => e.requires_confirmation) || usd > all[0]!.confirm_above_usd,
  };
}
