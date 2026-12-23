/**
 * Creative Lab screens (docs/plan.md 17.5, S3 and S4; L1-06): explorations, the composer's
 * model parameters and spec draft, the gallery's filters and media. Pure, so unit-tested.
 */
import type { components } from "@studio/ts-types/api";
import { assetContentUrl } from "./browser-api";
import type { MediaItem } from "./media";

type Schemas = components["schemas"];
export type Exploration = Schemas["ExplorationOut"];
export type ExplorationKind = Exploration["kind"];
export type Generation = Schemas["GenerationOut"];
export type GenerationOutput = Schemas["GenerationOutputOut"];
export type Model = Schemas["ModelOut"];
export type Param = Schemas["ParamOut"];
export type GenerationSpec = Schemas["GenerationSpec"];
export type ReferencePlan = Schemas["ReferencePlanOut"];
export type PlannedReference = Schemas["PlannedReferenceOut"];
export type ReferenceOverride = Schemas["ReferenceOverride"];
export type Asset = Schemas["AssetOut"];
export type Estimate = Schemas["EstimateOut"];
export type Delivery = Schemas["DeliveryOut"];

/** The tags of references the request would not carry (ST-16): never launched. */
export function lostTags(delivery: Delivery | null | undefined): string[] {
  return (delivery?.references ?? []).filter((r) => r.fields.length === 0).map((r) => r.tag);
}
export type Operator = GenerationSpec["operator"];
export type OutputState = GenerationOutput["state"];
export type ParamValue = number | string | boolean;

// ------------------------------------------------------------------ explorations (S3)
export const EXPLORATION_KINDS = [
  "character",
  "location",
  "prop",
  "outfit",
  "voice",
  "scene",
  "style",
  "free",
] as const satisfies readonly ExplorationKind[];

export const EXPLORATION_KIND_LABELS: Record<ExplorationKind, string> = {
  character: "Personnage",
  location: "Lieu",
  prop: "Accessoire",
  outfit: "Tenue",
  voice: "Voix",
  scene: "Scène",
  style: "Style",
  free: "Libre",
};

/** Labels of the "Nouveau…" menu. */
export const NEW_EXPLORATION_LABELS: Record<ExplorationKind, string> = {
  character: "Personnage",
  location: "Lieu",
  prop: "Accessoire",
  outfit: "Tenue",
  voice: "Voix",
  scene: "Scène",
  style: "Direction artistique",
  free: "Exploration libre",
};

export interface ExplorationFilters {
  kind: ExplorationKind | null;
  archived: boolean;
}

export const DEFAULT_EXPLORATION_FILTERS: ExplorationFilters = { kind: null, archived: false };

function isKind(value: string | null): value is ExplorationKind {
  return value !== null && (EXPLORATION_KINDS as readonly string[]).includes(value);
}

/** Filters of the grid, read from the URL (`?kind=&status=archived`). */
export function parseExplorationFilters(params: URLSearchParams): ExplorationFilters {
  const kind = params.get("kind");
  return { kind: isKind(kind) ? kind : null, archived: params.get("status") === "archived" };
}

/** The URL query for `filters`, defaults left out. */
export function explorationFiltersToSearch(filters: ExplorationFilters): string {
  const params = new URLSearchParams();
  if (filters.kind) params.set("kind", filters.kind);
  if (filters.archived) params.set("status", "archived");
  const search = params.toString();
  return search ? `?${search}` : "";
}

/** "3 générations", "1 génération", "Aucune génération". */
export function generationCount(n: number): string {
  if (n === 0) return "Aucune génération";
  return `${n} génération${n > 1 ? "s" : ""}`;
}

const DAY = new Intl.DateTimeFormat("fr-FR", { day: "numeric", month: "short", timeZone: "UTC" });
const CLOCK = new Intl.DateTimeFormat("fr-FR", {
  hour: "2-digit",
  minute: "2-digit",
  timeZone: "UTC",
});

/** "19 déc." (UTC: the same on every machine, and in the captures). */
export function formatDay(iso: string): string {
  return DAY.format(new Date(iso));
}

/** "12:04" (UTC). */
export function formatClock(iso: string): string {
  return CLOCK.format(new Date(iso));
}

// ------------------------------------------------------------------ models and parameters
/** Models of a medium, in the catalog's order: the first is the default (Muse Image 2 when
 * its key is set, docs/plan.md 20 revision 2). */
export function modelsOf(models: readonly Model[], media: "image" | "video" | "voice"): Model[] {
  return models.filter((m) => m.kind === media);
}

/** What the composer makes (L1-11): images, or a video shot. */
export type ComposerMedia = "image" | "video";

export const COMPOSER_MEDIA: {
  value: ComposerMedia;
  label: string;
  placeholder: string;
  noModel: string;
}[] = [
  {
    value: "image",
    label: "Image",
    placeholder: "Décrivez l’image ; @ pour mentionner un personnage, un lieu, un accessoire…",
    noModel: "Aucun modèle d’image n’est disponible ici.",
  },
  {
    value: "video",
    label: "Vidéo",
    placeholder: "Décrivez le plan : l’action, le mouvement, la caméra ; @ pour mentionner…",
    noModel: "Aucun modèle de vidéo n’est disponible ici.",
  },
];

export function modelLabel(
  model: Pick<Model, "backend_id" | "model" | "fake"> & { label?: string | null },
): string {
  const name = model.label ?? model.model ?? model.backend_id;
  return model.fake ? `${model.backend_id} (test)` : name;
}

/** The parameters the picker offers for `operator`, in the catalog's order. */
export function paramsFor(model: Model, operator: Operator): Param[] {
  return model.params.filter((p) => !p.operators || p.operators.includes(operator));
}

/** Every offered parameter at its default (unset optional ones are left out). */
export function defaultValues(model: Model, operator: Operator): Record<string, ParamValue> {
  const values: Record<string, ParamValue> = {};
  for (const p of paramsFor(model, operator)) {
    if (p.default !== null && p.default !== undefined) values[p.name] = p.default;
  }
  return values;
}

/** Why `value` is refused, as `studio_core.providers.params.ParamSpec.refuse` says; null when
 * accepted. */
export function paramError(param: Param, value: unknown): string | null {
  switch (param.type) {
    case "int":
    case "number": {
      if (typeof value !== "number" || !Number.isFinite(value)) return "un nombre est attendu";
      if (param.type === "int" && !Number.isInteger(value)) return "un entier est attendu";
      if (param.min !== null && value < param.min) return `au moins ${param.min}`;
      if (param.max !== null && value > param.max) return `au plus ${param.max}`;
      return null;
    }
    case "enum":
      return typeof value === "string" && (param.values ?? []).includes(value)
        ? null
        : "valeur hors de la liste";
    case "bool":
      return typeof value === "boolean" ? null : "oui ou non";
    case "text":
      if (typeof value !== "string") return "du texte est attendu";
      return param.max_length !== null && value.length > param.max_length
        ? `au plus ${param.max_length} caractères`
        : null;
  }
}

/** Picker values kept for the model and the operator, split as the spec stores them:
 * `n_outputs` is the spec's own field, the rest goes to `params`. */
export function splitValues(
  model: Model,
  operator: Operator,
  values: Readonly<Record<string, ParamValue>>,
): { params: Record<string, ParamValue>; n_outputs: number } {
  const params: Record<string, ParamValue> = {};
  let n = 1;
  for (const p of paramsFor(model, operator)) {
    const value = values[p.name] ?? p.default;
    if (value === null || value === undefined || paramError(p, value) !== null) continue;
    if (p.name === "n_outputs") n = Number(value);
    else params[p.name] = value;
  }
  return { params, n_outputs: Math.min(n, model.limits.max_outputs) };
}

/** Width / height of the images a size like "832x1216" produces, else null. */
export function sizeRatio(size: unknown): number | null {
  if (typeof size !== "string") return null;
  const [w, h] = size.split("x").map(Number);
  return w && h ? w / h : null;
}

/** Width / height of a ratio like "16:9", else null. */
export function aspectRatio(value: unknown): number | null {
  if (typeof value !== "string") return null;
  const [w, h] = value.split(":").map(Number);
  return w && h ? w / h : null;
}

/** The ratio the outputs of a generation will have, from its parameters: an image's size or
 * a video's ratio (the outputs still awaited are drawn at it). */
export function paramsRatio(params: Readonly<Record<string, unknown>>): number | null {
  return sizeRatio(params.size) ?? aspectRatio(params.ratio);
}

/** "6 s · 9:16" for a video's parameters, else null. */
export function videoSummary(params: Readonly<Record<string, unknown>>): string | null {
  const parts = [
    typeof params.duration === "number" ? `${params.duration} s` : null,
    typeof params.ratio === "string" ? params.ratio : null,
  ].filter((p) => p !== null);
  return parts.length ? parts.join(" · ") : null;
}

// ------------------------------------------------------------------ spec draft
export interface Source {
  outputId: string;
  generationId: string;
  assetId: string;
}

/** The spec the composer launches: the plan's provider text and references, the picker's
 * values. `source` makes it a variation of an output. */
export function specDraft({
  model,
  plan,
  values,
  operator = "generate",
  source = null,
}: {
  model: Model;
  plan: Pick<ReferencePlan, "prompt" | "references" | "planner_version">;
  values: Readonly<Record<string, ParamValue>>;
  operator?: Operator;
  source?: Pick<Source, "assetId"> | null;
}): GenerationSpec {
  const { params, n_outputs } = splitValues(model, operator, values);
  return {
    ir_version: "1",
    media: model.kind === "voice" ? "audio" : model.kind,
    operator,
    backend_id: model.backend_id,
    prompt: plan.prompt,
    references: plan.references.map((r) => r.reference),
    params,
    n_outputs,
    instruction: "",
    source_asset_id: source?.assetId ?? null,
    planner_version: plan.planner_version,
  };
}

/** A variation of an output: the parent's prompt and references, the output as source, by
 * `model` with `values` (`versionValues` for an image; the parent's own for a clip, where a size
 * only sets a new picture). */
export function variationSpec(
  parent: Omit<GenerationSpec, "region">,
  model: Model,
  sourceAssetId: string,
  values: Readonly<Record<string, unknown>> = parent.params,
): GenerationSpec {
  const operator = "variation";
  const known: Record<string, ParamValue> = { n_outputs: parent.n_outputs };
  for (const [name, value] of Object.entries(values)) {
    if (typeof value === "number" || typeof value === "string" || typeof value === "boolean") {
      known[name] = value;
    }
  }
  const { params, n_outputs } = splitValues(model, operator, known);
  return {
    ...parent,
    backend_id: model.backend_id,
    operator,
    params,
    n_outputs,
    source_asset_id: sourceAssetId,
    region: null,
    instruction: "",
  };
}

/** Kinds of asset a generation can take as a reference. */
export type ReferenceMedia = "image" | "video" | "audio";

export function referenceMedia(kind: Asset["kind"]): ReferenceMedia | null {
  return kind === "image" || kind === "video" || kind === "audio" ? kind : null;
}

/** A file imported for this generation: an `add` override of the reference planner. */
export function uploadOverride(
  asset: Pick<Asset, "id" | "sha256">,
  media: ReferenceMedia,
  name: string,
) {
  const label = name.replace(/\.[^.]+$/, "") || "import";
  return {
    ir_version: "1",
    op: "add",
    target_asset_id: null,
    note: "",
    item: {
      ir_version: "1",
      asset_id: asset.id,
      sha256: asset.sha256,
      media,
      role: "style",
      label,
      reason: "import",
      entity: null,
    },
  } satisfies ReferenceOverride;
}

/** The image that stands for an exploration: the last one made, else what it starts from. */
export function coverOf(
  e: Pick<Exploration, "cover_asset_id"> & Partial<Pick<Exploration, "concept_asset_id" | "brief">>,
): string | null {
  return e.concept_asset_id ?? e.cover_asset_id ?? e.brief?.asset_ids?.[0] ?? null;
}

/** The images an exploration starts from (« Ouvrir dans le Lab »): what it composes like. */
export function startOverrides(
  assets: readonly Pick<Asset, "id" | "sha256">[],
  label = "Image du plan",
): ReferenceOverride[] {
  return assets.map((asset) => {
    const added = uploadOverride(asset, "image", label);
    return { ...added, item: { ...added.item, role: "keyframe", reason: "point de départ" } };
  });
}

export function removeOverride(assetId: string): ReferenceOverride {
  return { ir_version: "1", op: "remove", target_asset_id: assetId, item: null, note: "" };
}

/** Drops the import of `assetId` if the creator added it, else asks the planner to leave it
 * out. */
export function withoutReference(
  overrides: readonly ReferenceOverride[],
  assetId: string,
): ReferenceOverride[] {
  const added = overrides.some((o) => o.op === "add" && o.item?.asset_id === assetId);
  return added
    ? overrides.filter((o) => !(o.op === "add" && o.item?.asset_id === assetId))
    : [...overrides, removeOverride(assetId)];
}

// ------------------------------------------------------------------ gallery (S4)
export type GalleryFilter = "all" | "kept" | "rejected";

export const GALLERY_FILTERS: { value: GalleryFilter; label: string }[] = [
  { value: "all", label: "Toutes" },
  { value: "kept", label: "Gardées" },
  { value: "rejected", label: "Rejetées" },
];

/** Output states the feed filters on. "all" sends none: the API then shows new and kept
 * outputs and keeps the generations that have none yet (queued, running, failed). */
export function filterStates(filter: GalleryFilter): OutputState[] {
  return filter === "all" ? [] : [filter];
}

/** Gallery filter and inspected output, read from the URL (`?state=kept&output=…`). */
export function parseGalleryParams(params: URLSearchParams): {
  filter: GalleryFilter;
  output: string | null;
} {
  const state = params.get("state");
  return {
    filter: state === "kept" || state === "rejected" ? state : "all",
    output: params.get("output"),
  };
}

export function galleryParamsToSearch(filter: GalleryFilter, output: string | null): string {
  const params = new URLSearchParams();
  if (filter !== "all") params.set("state", filter);
  if (output) params.set("output", output);
  const search = params.toString();
  return search ? `?${search}` : "";
}

/** An output as the media components show it; the grid draws its thumbnail. */
export function outputMedia(output: GenerationOutput, total: number): MediaItem {
  return {
    ...assetMedia(output.asset, outputLabel(output.index, total, output.asset.kind), output.id),
    outputId: output.id,
    generationId: output.generation_id,
  };
}

/** Any stored image, video or sound as the viewer shows it; `id` defaults to the asset's. */
export function assetMedia(a: Asset, label: string, id: string = a.id): MediaItem {
  return {
    id,
    assetId: a.id,
    kind: a.kind === "video" ? "video" : a.kind === "audio" ? "audio" : "image",
    label,
    src: assetContentUrl(a.id),
    thumbSrc: a.thumbnail_asset_id ? assetContentUrl(a.thumbnail_asset_id) : null,
    width: a.width,
    height: a.height,
    durationMs: a.duration_ms,
    fps: a.fps,
    mime: a.mime,
    bytes: a.bytes,
    sha256: a.sha256,
  };
}

const MEDIA_NAME: Record<string, string> = { video: "Vidéo", audio: "Son" };

/** "Image 2/4", "Vidéo 1/1". */
export function outputLabel(index: number, total: number, kind = "image"): string {
  return `${MEDIA_NAME[kind] ?? "Image"} ${index + 1}/${Math.max(total, index + 1)}`;
}

const ACTIVE = new Set<Generation["status"]>(["queued", "submitted", "running"]);

export function isActive(generation: Pick<Generation, "status">): boolean {
  return ACTIVE.has(generation.status);
}

/** Places still waiting for an output: skeletons while the job runs. */
export function pendingOutputs(generation: Pick<Generation, "status" | "n_outputs" | "outputs">) {
  return isActive(generation) ? Math.max(0, generation.n_outputs - generation.outputs.length) : 0;
}

/** "a3f9c2…" */
export function shortHash(hash: string, length = 6): string {
  return hash.length > length ? `${hash.slice(0, length)}…` : hash;
}

/** The output after `id` in reading order, else the one before: where the inspector goes
 * once `id` leaves the filtered gallery. */
export function neighbourOutput(ids: readonly string[], id: string): string | null {
  const at = ids.indexOf(id);
  if (at < 0) return null;
  return ids[at + 1] ?? ids[at - 1] ?? null;
}
