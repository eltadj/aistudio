/**
 * The guided journey "Nouveau personnage" (docs/plan.md 17.7, S5; L1-07): the step rail, the
 * step read from the URL, the concepts picked for comparison, tag suggestions, the sheet's
 * progress cell by cell and global edits. Pure, so unit-tested.
 */
import type { components } from "@studio/ts-types/api";
import type { Generation, GenerationOutput, GenerationSpec, Model } from "./lab";
import { isActive } from "./lab";

type Schemas = components["schemas"];
export type Profile = Schemas["EntityProfile"];
export type OutputAttrs = Schemas["ReferenceAttrs"];
export type SheetEstimate = Schemas["SheetEstimateOut"];
export type SheetSet = Schemas["SheetSetOut"];
export type SheetSetRequest = Schemas["SheetSetRequest"];

/** Steps of the journey (docs/plan.md 17.7). */
export const JOURNEY_STEPS = 14;
/** Where a journey opens before any step was recorded: Décrire (step 1 is the creation). */
export const FIRST_STEP = 2;

export interface RailEntry {
  key: string;
  label: string;
  /** The step it opens. */
  step: number;
  /** The last step it covers (Comparer covers 5 and 6). */
  last: number;
  /** False until its ticket lands: shown, not clickable. */
  available: boolean;
}

/** The rail (docs/plan.md S5): ten entries for fourteen steps; the voice (step 11) arrives with
 * L1-09, the canon (13 and 14) with L1-10. */
export const JOURNEY_RAIL: readonly RailEntry[] = [
  { key: "describe", label: "Décrire", step: 2, last: 2, available: true },
  { key: "structure", label: "Structurer", step: 3, last: 3, available: true },
  { key: "concepts", label: "Concepts", step: 4, last: 4, available: true },
  { key: "compare", label: "Comparer", step: 5, last: 6, available: true },
  { key: "sheet", label: "Planche", step: 7, last: 7, available: true },
  { key: "tags", label: "Tags", step: 8, last: 9, available: true },
  { key: "references", label: "Références", step: 10, last: 10, available: true },
  { key: "voice", label: "Voix", step: 11, last: 11, available: false },
  { key: "capsule", label: "Capsule", step: 12, last: 12, available: true },
  { key: "canon", label: "Canon", step: 13, last: 14, available: false },
];

/** The rail entry that shows `step` (step 1 shows as Décrire). */
export function railEntry(step: number): RailEntry {
  const s = Math.max(FIRST_STEP, step);
  return JOURNEY_RAIL.find((e) => s >= e.step && s <= e.last) ?? JOURNEY_RAIL[0]!;
}

function isStep(value: number): boolean {
  return Number.isInteger(value) && value >= 1 && value <= JOURNEY_STEPS;
}

/** The step to show: `?step=` when valid, else the one recorded on the exploration, else
 * Décrire. */
export function parseStep(params: URLSearchParams, recorded: number | null | undefined): number {
  const raw = params.get("step");
  const asked = raw === null || raw.trim() === "" ? NaN : Number(raw);
  if (isStep(asked)) return asked;
  if (recorded !== null && recorded !== undefined && isStep(recorded)) return recorded;
  return FIRST_STEP;
}

/** The URL query with `step` set; the other parameters (gallery filter, output…) kept, except
 * those `drop` names. */
export function withStep(search: string, step: number, drop: readonly string[] = []): string {
  const params = new URLSearchParams(search);
  for (const name of drop) params.delete(name);
  params.set("step", String(step));
  return `?${params.toString()}`;
}

/** "étape 7/14". */
export function stepLabel(step: number): string {
  return `étape ${step}/${JOURNEY_STEPS}`;
}

// ------------------------------------------------------------------ comparison (step 5)
export const COMPARE_MIN = 2;
export const COMPARE_MAX = 4;

/** Outputs picked for comparison, read from the URL (`?compare=a,b,c`). */
export function parseCompare(params: URLSearchParams): string[] {
  const raw = params.get("compare");
  if (!raw) return [];
  return [...new Set(raw.split(",").filter(Boolean))].slice(0, COMPARE_MAX);
}

/** The URL query with the comparison set (removed when empty). */
export function withCompare(search: string, ids: readonly string[]): string {
  const params = new URLSearchParams(search);
  if (ids.length) params.set("compare", ids.join(","));
  else params.delete("compare");
  const s = params.toString();
  return s ? `?${s}` : "";
}

/** Adds or removes `id`; a fifth pick is refused (the selection stays as it was). */
export function toggleCompare(ids: readonly string[], id: string): string[] {
  if (ids.includes(id)) return ids.filter((x) => x !== id);
  if (ids.length >= COMPARE_MAX) return [...ids];
  return [...ids, id];
}

export function canCompare(ids: readonly string[]): boolean {
  return ids.length >= COMPARE_MIN && ids.length <= COMPARE_MAX;
}

// ------------------------------------------------------------------ tags (steps 8 and 9)
/** A tag as typed, cleaned: no leading #, spaces become dashes; null when nothing is left. */
export function cleanTag(text: string): string | null {
  const tag = text.trim().replace(/^#+/, "").trim().replace(/\s+/g, "-");
  return tag ? tag.slice(0, 64) : null;
}

function sameTag(a: string, b: string): boolean {
  return a.toLocaleLowerCase("fr") === b.toLocaleLowerCase("fr");
}

/** Adds `tag` (once, whatever its case) and drops it from the suggestions. */
export function acceptTag(
  output: Pick<GenerationOutput, "tags" | "suggested_tags">,
  tag: string,
): { tags: string[]; suggested_tags: string[] } {
  const tags = output.tags.some((t) => sameTag(t, tag)) ? [...output.tags] : [...output.tags, tag];
  return { tags, suggested_tags: output.suggested_tags.filter((t) => !sameTag(t, tag)) };
}

/** Drops `tag` from the suggestions; the tags stay. */
export function refuseTag(
  output: Pick<GenerationOutput, "suggested_tags">,
  tag: string,
): { suggested_tags: string[] } {
  return { suggested_tags: output.suggested_tags.filter((t) => !sameTag(t, tag)) };
}

export function addTag(tags: readonly string[], tag: string): string[] {
  return tags.some((t) => sameTag(t, tag)) ? [...tags] : [...tags, tag];
}

export function removeTag(tags: readonly string[], tag: string): string[] {
  return tags.filter((t) => !sameTag(t, tag));
}

/** Tags every output of a selection carries (the bulk editor shows them removable). */
export function commonTags(outputs: readonly Pick<GenerationOutput, "tags">[]): string[] {
  const [first, ...rest] = outputs;
  if (!first) return [];
  return first.tags.filter((t) => rest.every((o) => o.tags.some((x) => sameTag(x, t))));
}

/** A metadata value shared by the whole selection, else undefined (mixed). */
export function commonAttr<K extends keyof OutputAttrs>(
  outputs: readonly Pick<GenerationOutput, "attrs">[],
  field: K,
): OutputAttrs[K] | undefined {
  const [first, ...rest] = outputs;
  if (!first) return undefined;
  const value = first.attrs[field];
  return rest.every((o) => o.attrs[field] === value) ? value : undefined;
}

/** Fields where the archivist saw something other than what the output was made for (an
 * angle asked at 45° but seen at 90°). */
export function attrMismatches(
  output: Pick<GenerationOutput, "attrs" | "detected_attrs">,
): (keyof OutputAttrs)[] {
  const seen = output.detected_attrs;
  if (!seen) return [];
  const fields: (keyof OutputAttrs)[] = ["view_yaw", "expression", "pose", "framing", "lighting"];
  return fields.filter((f) => {
    const known = output.attrs[f];
    const detected = seen[f];
    return known !== null && known !== undefined && detected !== null && detected !== undefined
      ? known !== detected
      : false;
  });
}

// ------------------------------------------------------------------ sheet (step 7)
/** The latest sheet of an exploration: the newest generation that belongs to one. */
export function latestSheetId(generations: readonly Pick<Generation, "sheet">[]): string | null {
  return generations.find((g) => g.sheet)?.sheet?.sheet_id ?? null;
}

export type CellState = "waiting" | "running" | "done" | "failed" | "cancelled";

export interface SheetCellView {
  key: string;
  label: string;
  attrs: OutputAttrs;
  output: GenerationOutput | null;
  state: CellState;
}

export interface SheetSetView {
  set: string;
  label: string;
  generation: Generation;
  cells: SheetCellView[];
}

function cellState(generation: Generation, output: GenerationOutput | null): CellState {
  if (output) return "done";
  if (generation.status === "cancelled") return "cancelled";
  if (generation.status === "failed" || generation.status === "budget_blocked") return "failed";
  return generation.status === "queued" ? "waiting" : "running";
}

/** The sets of sheet `sheetId`, in launch order, each cell with its output once stored. */
export function sheetSets(generations: readonly Generation[], sheetId: string): SheetSetView[] {
  return generations
    .filter((g) => g.sheet?.sheet_id === sheetId)
    .sort((a, b) => a.created_at.localeCompare(b.created_at) || a.id.localeCompare(b.id))
    .map((g) => ({
      set: g.sheet!.set,
      label: g.sheet!.label,
      generation: g,
      cells: g.sheet!.cells.map((c, i) => {
        const output = g.outputs.find((o) => o.index === i) ?? null;
        return { ...c, output, state: cellState(g, output) };
      }),
    }));
}

/** "4/11 cases". */
export function sheetProgress(sets: readonly SheetSetView[]): { done: number; total: number } {
  const cells = sets.flatMap((s) => s.cells);
  return { done: cells.filter((c) => c.state === "done").length, total: cells.length };
}

export function sheetRunning(sets: readonly SheetSetView[]): boolean {
  return sets.some((s) => isActive(s.generation));
}

/** The request of each set ticked, with its free cells. */
export function sheetRequest(
  ticked: readonly string[],
  extras: Readonly<Record<string, readonly string[]>>,
): SheetSetRequest[] {
  return ticked.map((set) => ({ set, extra: [...(extras[set] ?? [])], only: [] }));
}

/** What the sets ticked cost, from an estimate of every set. */
export function tickedTotal(sets: readonly SheetSet[], ticked: readonly string[]): number {
  return sets
    .filter((s) => ticked.includes(s.set))
    .reduce((sum, s) => sum + (s.estimated_usd ?? 0), 0);
}

// ------------------------------------------------------------------ concept edits (step 6)
/** A global edit of an output (docs/plan.md 17.7, step 6): the parent's prompt and references,
 * the instruction, the output as source; the parameters that apply to an edit. */
export function editSpec(
  parent: Omit<GenerationSpec, "region">,
  model: Pick<Model, "params" | "limits">,
  sourceAssetId: string,
  instruction: string,
): GenerationSpec {
  const allowed = new Set(
    model.params.filter((p) => !p.operators || p.operators.includes("edit")).map((p) => p.name),
  );
  const params: GenerationSpec["params"] = {};
  for (const [name, value] of Object.entries(parent.params)) {
    if (allowed.has(name)) params[name] = value;
  }
  return {
    ...parent,
    operator: "edit",
    params,
    n_outputs: 1,
    source_asset_id: sourceAssetId,
    region: null,
    instruction: instruction.trim(),
  };
}

// ------------------------------------------------------------------ profile (step 3)
/** Profile fields shown as "key: value" rows, in the card's order. */
export const CORE_FIELDS: { key: string; label: string }[] = [
  { key: "silhouette", label: "Silhouette" },
  { key: "face", label: "Visage" },
  { key: "proportions", label: "Proportions" },
];

export const SURFACE_FIELDS: { key: string; label: string }[] = [
  { key: "outfit", label: "Tenue" },
  { key: "hair", label: "Cheveux" },
  { key: "accessories", label: "Accessoires" },
];

/** A row label: the known French name, else the key itself. */
export function fieldLabel(fields: readonly { key: string; label: string }[], key: string): string {
  return fields.find((f) => f.key === key)?.label ?? key;
}

/** Rows to show for a dictionary: the known keys first (even empty), then the others. */
export function profileRows(
  values: Readonly<Record<string, string>>,
  fields: readonly { key: string; label: string }[],
): { key: string; label: string; value: string }[] {
  const known = fields.map((f) => ({ ...f, value: values[f.key] ?? "" }));
  const others = Object.keys(values)
    .filter((k) => !fields.some((f) => f.key === k))
    .map((k) => ({ key: k, label: k, value: values[k] ?? "" }));
  return [...known, ...others];
}

/** The dictionary without empty values (what gets saved). */
export function compactFields(values: Readonly<Record<string, string>>): Record<string, string> {
  return Object.fromEntries(
    Object.entries(values)
      .map(([k, v]) => [k, v.trim()] as const)
      .filter(([, v]) => v !== ""),
  );
}

const HEX = /^#[0-9a-fA-F]{6}$/;

/** A colour as typed: "#c9a227" or "c9a227" → "#C9A227"; null when not a colour. */
export function cleanHex(text: string): string | null {
  const t = text.trim();
  const hex = t.startsWith("#") ? t : `#${t}`;
  return HEX.test(hex) ? hex.toUpperCase() : null;
}

/** A list typed as "a, b, c" (or one per line). */
export function splitList(text: string): string[] {
  return text
    .split(/[,\n]/)
    .map((s) => s.trim())
    .filter(Boolean);
}

/** The slug a name gives: lower case, no accents, dashes ("Arthur Penn" → "arthur-penn");
 * null when nothing is left. */
export function slugify(name: string): string | null {
  const slug = name
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 80)
    .replace(/-+$/, "");
  return slug || null;
}
