/**
 * The models of the studio, the one that draws (ST-35, ADR 0021) and the one that films (ST-51,
 * ADR 0024): one choice each, changed from any screen at any time, and what each model remembers
 * of how it works (its quality, its resolution, how much it thinks). What is launched next uses
 * it; what is already made keeps its own. The server keeps them (`GET /image-model`,
 * `GET /video-model`) and reads them by itself where it works alone (Autopilot, storyboard, the
 * clips of an episode).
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

/** What the studio makes with a model of a person's choice. */
export type StudioMedia = "image" | "video";
export type ImageChoice = components["schemas"]["ImageModelOut"];
export type VideoChoice = components["schemas"]["VideoModelOut"];
/** Which model, and the settings each one keeps; `chosen` false: the studio picks by itself. */
export type ModelChoice = ImageChoice & Partial<Pick<VideoChoice, "chosen">>;
export type Manner = Record<string, ParamValue>;

/** The settings that say how a model works, not what it makes (`providers/params.py`). */
export const MANNER = ["quality", "resolution", "thinking", "enhancement"] as const;
const isManner = (name: string) => (MANNER as readonly string[]).includes(name);

/** The models that make images, or videos, and can do `operator`, in the catalogue's order. */
export function ableModels(
  models: readonly Model[],
  media: StudioMedia,
  operator: Operator = "generate",
): Model[] {
  return models.filter((m) => m.kind === media && m.operators.includes(operator));
}

/** The model in force: the one chosen, else the first that can. */
export function modelInForce(
  models: readonly Model[],
  choice: ModelChoice | undefined,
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
  choice: ModelChoice | undefined,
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

/** « Muse Video 2 » for « Muse Video 2 (fal) »: a model without who serves it. */
export const shortName = (name: string) => name.replace(/ \((fal|Meta)\)$/, "");
export const shortLabel = (model: Model) => shortName(modelLabel(model));

/** « Haute », « 768p »: the quality a model works at, or its resolution when it has no quality to
 * choose; null when it has neither. */
export function mannerSummary(model: Model, manner: Readonly<Manner>): string | null {
  const params = mannerParams(model);
  const shown =
    params.find((p) => p.name === "quality") ?? params.find((p) => p.name === "resolution");
  return shown && manner[shown.name] !== undefined ? valueLabel(shown, manner[shown.name]) : null;
}

/** « ChatGPT Image 2.6 Flare · Haute », « HeyGen Video 1 · 768p ». */
export function modelSummary(model: Model, manner: Readonly<Manner>): string {
  const how = mannerSummary(model, manner);
  return how ? `${shortLabel(model)} · ${how}` : shortLabel(model);
}

/** How long is the video whose price the menu gives. */
export const SAMPLE_S = 5;

/** One image, or a video of five seconds, at the model's usual frame: what the menu prices. */
export function samplePrice(model: Model, manner: Readonly<Manner>): GenerationSpec {
  const video = model.kind === "video";
  const { params } = splitValues(model, "generate", {
    ...defaultValues(model, "generate"),
    ...manner,
    ...(video ? { duration: SAMPLE_S } : {}),
    n_outputs: 1,
  });
  return {
    ir_version: "1",
    media: video ? "video" : "image",
    operator: "generate",
    backend_id: model.backend_id,
    prompt: video ? "A video" : "An image",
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
