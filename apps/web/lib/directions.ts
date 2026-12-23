/**
 * Directions: Claude proposes takes that really differ, each with its own prompt, and each
 * direction kept is one generation. Of a place (ST-20: architecture, composition, mood, light)
 * or of the whole universe's style (L2-06: line, colour, light, texture). Pure, so unit-tested.
 */
import type { components } from "@studio/ts-types/api";
import { framedLike } from "./animate";
import { journeyWords } from "./journey-words";
import {
  type Estimate,
  type GenerationSpec,
  type Model,
  type ParamValue,
  splitValues,
} from "./lab";

export type LocationDirection = components["schemas"]["LocationDirectionOut"];
export type StyleDirection = components["schemas"]["StyleDirectionOut"];
export type Direction = LocationDirection | StyleDirection;
export type DirectionAxis = Direction["axis"];
/** What is asked of Claude: the body of both the estimate and the action. */
export type DirectionsBody =
  | (Omit<components["schemas"]["LocationDirectionsIn"], "confirm_usd" | "action"> & {
      action: "location_directions";
    })
  | (Omit<components["schemas"]["StyleDirectionsIn"], "confirm_usd" | "action"> & {
      action: "style_directions";
    });

type Frame = { width: number; height: number };

/** A place is wide: its images open on the widest common frame, as a ratio or as a size. */
const PLACE_FRAME = journeyWords("location").frame!;

export const AXIS_LABELS: Record<DirectionAxis, string> = {
  architecture: "Architecture",
  composition: "Composition",
  mood: "Ambiance",
  light: "Lumière",
  line: "Trait",
  colour: "Couleurs",
  texture: "Matière",
};

/** Directions asked by default. */
export const DIRECTIONS = 4;

/** One image of one direction: its prompt alone, wide unless another frame is asked, the
 * rest as the model is set to work (`manner`), else at its defaults. */
export function directionSpec(
  model: Model,
  direction: Pick<Direction, "prompt">,
  frame: Frame = PLACE_FRAME,
  manner: Readonly<Record<string, ParamValue>> = {},
) {
  const { params } = splitValues(model, "generate", {
    n_outputs: 1,
    ...framedLike(model.params, frame),
    ...manner,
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
