/**
 * The image model of the studio (ST-35, ADR 0021): one choice, changed from any screen at any
 * time, and what each model remembers of how it works (its quality, its resolution, how much it
 * thinks). What is launched next uses it; what is already made keeps its own. The server keeps
 * it (`GET /image-model`) and reads it by itself where it draws alone (Autopilot, storyboard).
 */
import type { components } from "@studio/ts-types/api";
import { framedLike } from "./animate";
import {
  type GenerationSpec,
  type Model,
  type Operator,
  type Param,
  type ParamValue,
  defaultValues,
  modelLabel,
  paramError,
  paramsFor,
  splitValues,
} from "./lab";

export type ImageChoice = components["schemas"]["ImageModelOut"];
export type Manner = Record<string, ParamValue>;

/** The settings that say how a model works, not what the picture is (`providers/params.py`). */
export const MANNER = ["quality", "resolution", "thinking"] as const;
const isManner = (name: string) => (MANNER as readonly string[]).includes(name);

/** The image models that can do `operator`, in the catalogue's order. */
export function imageModels(models: readonly Model[], operator: Operator = "generate"): Model[] {
  return models.filter((m) => m.kind === "image" && m.operators.includes(operator));
}

/** The model in force: the one chosen, else the first that can. */
export function modelInForce(
  models: readonly Model[],
  choice: ImageChoice | undefined,
): Model | null {
  return models.find((m) => m.backend_id === choice?.backend_id) ?? models[0] ?? null;
}

/** The settings a person can choose for this model. */
export function mannerParams(model: Model, operator: Operator = "generate"): Param[] {
  return paramsFor(model, operator).filter((p) => isManner(p.name));
}

/** How `model` works now: what it was last set to, else its own defaults. */
export function mannerOf(
  model: Model,
  choice: ImageChoice | undefined,
  operator: Operator = "generate",
): Manner {
  const said = choice?.params[model.backend_id] ?? {};
  const manner: Manner = {};
  for (const p of mannerParams(model, operator)) {
    const value = said[p.name];
    const kept = value !== undefined && paramError(p, value) === null ? value : p.default;
    if (kept !== null && kept !== undefined) manner[p.name] = kept as ParamValue;
  }
  return manner;
}

/** Of these values, the ones this model still takes: what was typed for another one is left. */
export function fitting(
  model: Model,
  operator: Operator,
  values: Readonly<Record<string, unknown>>,
): Record<string, ParamValue> {
  const kept: Record<string, ParamValue> = {};
  for (const p of paramsFor(model, operator)) {
    const value = values[p.name];
    if (value !== undefined && value !== null && paramError(p, value) === null) {
      kept[p.name] = value as ParamValue;
    }
  }
  return kept;
}

/** The words of a value: « Haute » for `high`. */
export function valueLabel(param: Param, value: unknown): string {
  return param.value_labels?.[String(value)] ?? String(value);
}

/** « ChatGPT Image 2.6 Flare · Haute »: the model without who serves it, and its quality (its
 * resolution when it has no quality to choose). */
export function imageModelSummary(model: Model, manner: Readonly<Manner>): string {
  const params = mannerParams(model);
  const shown =
    params.find((p) => p.name === "quality") ?? params.find((p) => p.name === "resolution");
  const name = modelLabel(model).replace(/ \((fal|Meta)\)$/, "");
  return shown && manner[shown.name] !== undefined
    ? `${name} · ${valueLabel(shown, manner[shown.name])}`
    : name;
}

/** One image at the model's usual frame: what the menu prices. */
export function samplePrice(model: Model, manner: Readonly<Manner>): GenerationSpec {
  const { params } = splitValues(model, "generate", {
    ...defaultValues(model, "generate"),
    ...manner,
    n_outputs: 1,
  });
  return {
    ir_version: "1",
    media: "image",
    operator: "generate",
    backend_id: model.backend_id,
    prompt: "An image",
    references: [],
    params,
    n_outputs: 1,
    instruction: "",
    source_asset_id: null,
    planner_version: null,
  };
}

/** The values of a new version of an image, for the model in force: the frame asked for it, else
 * the image's own; the model's settings as they are now. */
export function versionValues(
  parent: Pick<GenerationSpec, "params">,
  model: Model,
  operator: Operator,
  image: { width: number | null; height: number | null },
  manner: Readonly<Manner>,
): Record<string, ParamValue> {
  return {
    ...framedLike(model.params, image),
    ...fitting(model, operator, parent.params),
    ...manner,
  };
}
