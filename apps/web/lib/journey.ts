/**
 * The guided journeys "Nouveau personnage" (docs/plan.md 17.7, S5; L1-07) and "Nouveau lieu"
 * (ST-20, the same steps without the voice): the step rail, the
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

/** The rail (docs/plan.md S5): ten entries for fourteen steps. */
export const JOURNEY_RAIL: readonly RailEntry[] = [
  { key: "describe", label: "Description", step: 2, last: 2, available: true },
  { key: "structure", label: "Fiche", step: 3, last: 3, available: true },
  { key: "concepts", label: "Images", step: 4, last: 4, available: true },
  { key: "compare", label: "Comparer", step: 5, last: 6, available: true },
  { key: "sheet", label: "Images", step: 7, last: 7, available: true },
  { key: "tags", label: "Étiquettes", step: 8, last: 9, available: true },
  { key: "references", label: "Références", step: 10, last: 10, available: true },
  { key: "voice", label: "Voix", step: 11, last: 11, available: true },
  { key: "capsule", label: "Carte d’identité", step: 12, last: 12, available: true },
  { key: "canon", label: "Entrée au canon", step: 13, last: 14, available: true },
];

/** Kinds of exploration that are a guided journey. */
export const JOURNEY_KINDS = ["character", "location"] as const;
export type JourneyKind = (typeof JOURNEY_KINDS)[number];

export function isJourneyKind(kind: string | null | undefined): kind is JourneyKind {
  return (JOURNEY_KINDS as readonly string[]).includes(kind ?? "");
}

/** The rail of a kind: a place has no voice, and its sheet is its perspectives (ST-20). */
export function journeyRail(kind: string = "character"): readonly RailEntry[] {
  if (kind !== "location") return JOURNEY_RAIL;
  return JOURNEY_RAIL.filter((e) => e.key !== "voice").map((e) =>
    e.key === "sheet" ? { ...e, label: "Perspectives" } : e,
  );
}

/** The rail entry that shows `step` (step 1 shows as Décrire; a step the kind skips shows as
 * the entry before it). */
export function railEntry(step: number, kind: string = "character"): RailEntry {
  const rail = journeyRail(kind);
  const s = Math.max(FIRST_STEP, step);
  return (
    rail.find((e) => s >= e.step && s <= e.last) ??
    [...rail].reverse().find((e) => e.step <= s) ??
    rail[0]!
  );
}

/** The entry after the one showing `step`, or null at the end. */
export function nextEntry(step: number, kind: string = "character"): RailEntry | null {
  const rail = journeyRail(kind);
  const i = rail.findIndex((e) => e.key === railEntry(step, kind).key);
  return rail.slice(i + 1).find((e) => e.available) ?? null;
}

/** A phase of the journey (ST-21): what a person sees of its steps, four or five names. */
export interface JourneyPhase {
  key: "idea" | "concepts" | "sheet" | "voice" | "canon";
  label: string;
  /** The rail entries it holds, in order; its first step opens it. */
  entries: readonly RailEntry[];
}

const PHASES: readonly { key: JourneyPhase["key"]; label: string; place: string; of: string[] }[] =
  [
    { key: "idea", label: "Idée", place: "Idée", of: ["describe", "structure"] },
    { key: "concepts", label: "Concepts", place: "Directions", of: ["concepts", "compare"] },
    { key: "sheet", label: "Planche", place: "Perspectives", of: ["sheet", "tags", "references"] },
    { key: "voice", label: "Voix", place: "Voix", of: ["voice"] },
    { key: "canon", label: "Canon", place: "Canon", of: ["capsule", "canon"] },
  ];

/** The phases of a kind, each with its rail entries: a place has no voice. */
export function journeyPhases(kind: string = "character"): JourneyPhase[] {
  const rail = journeyRail(kind);
  return PHASES.map((p) => ({
    key: p.key,
    label: kind === "location" ? p.place : p.label,
    entries: rail.filter((e) => p.of.includes(e.key)),
  })).filter((p) => p.entries.length > 0);
}

/** Where `step` is among the phases of its kind (0-based). */
export function phaseIndex(step: number, kind: string = "character"): number {
  const entry = railEntry(step, kind);
  return journeyPhases(kind).findIndex((p) => p.entries.some((e) => e.key === entry.key));
}

/** « Planche · étape 3 sur 5 »: where a journey was left, on its card. */
export function phaseLabel(step: number, kind: string = "character"): string {
  const phases = journeyPhases(kind);
  const at = phaseIndex(step, kind);
  return `${phases[at]!.label} · étape ${at + 1} sur ${phases.length}`;
}

/** What the journey makes, as a sentence says it: « Décrire le lieu ». */
export function journeySubject(kind: string = "character"): string {
  return kind === "location" ? "le lieu" : "le personnage";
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
export type CellState = "waiting" | "running" | "done" | "failed" | "cancelled";
export type SheetChoice = Schemas["SheetChoiceOut"];
export type CellIssueCode = "grid" | "several" | "duplicate" | "old_sheet";

/** What a person checks before an image takes a cell (ADR 0008). */
export const ISSUE_TEXT: Record<CellIssueCode, string> = {
  grid: "Ressemble à une grille de plusieurs vues",
  several: "Semble montrer plusieurs silhouettes",
  duplicate: "Presque identique à une autre image",
  old_sheet: "Ancienne planche : la case n’est qu’une proposition",
};

/** A generation made for several cells at once (before ADR 0008). */
export function isOldSheet(g: Pick<Generation, "sheet">): boolean {
  return (g.sheet?.cells.length ?? 0) > 1;
}

/** The warnings of an image, from what the studio read when it was stored. */
export function outputIssues(
  output: Pick<GenerationOutput, "id" | "composition">,
  generation: Pick<Generation, "sheet"> | null,
): CellIssueCode[] {
  const issues: CellIssueCode[] = [];
  if (generation && isOldSheet(generation)) issues.push("old_sheet");
  const c = output.composition;
  if (c?.suspect) issues.push(c.suspect);
  if (c?.duplicate_of && c.duplicate_of !== output.id) issues.push("duplicate");
  return issues;
}

export interface SheetCellView {
  set: string;
  key: string;
  label: string;
  attrs: OutputAttrs;
  /** Shown: the image a person kept, else the newest made for the cell. */
  output: GenerationOutput | null;
  chosen: boolean;
  /** Of the cell's newest generation: a cell regenerating still shows its image. */
  state: CellState;
  /** Images made for this cell, newest first. */
  versions: GenerationOutput[];
  generation: Generation | null;
  issues: CellIssueCode[];
  /** Whether the shown image is a reference of the character (`withReferences`, ST-15). */
  reference?: CellReference;
  /** The concept the image shown was made from; null when it was not recorded. */
  concept?: string | null;
  /** A version made after the person validated this cell, still without an answer (ST-25). */
  fresh?: GenerationOutput | null;
  /** The last « Refaire » failed: the image shown is the one from before (ST-25). */
  missed?: boolean;
}

export type CellReference = "approved" | "candidate" | null;

export interface SheetSetView {
  set: string;
  label: string;
  cells: SheetCellView[];
}

/** An image of an old sheet, with the cell its rank proposes; never used until kept. */
export interface OldSheetImage {
  set: string;
  setLabel: string;
  key: string;
  label: string;
  output: GenerationOutput;
  generation: Generation;
}

export interface SheetBoard {
  sets: SheetSetView[];
  old: OldSheetImage[];
  /** The newest launch: pause, resume and cancel go to it. */
  latestSheetId: string | null;
  running: boolean;
}

function cellState(generation: Generation, output: GenerationOutput | null): CellState {
  if (isActive(generation)) return generation.status === "queued" ? "waiting" : "running";
  if (output) return "done";
  if (generation.status === "cancelled") return "cancelled";
  if (generation.status === "failed" || generation.status === "budget_blocked") return "failed";
  return "done";
}

/** Launch order: one launch's generations share created_at, their rank orders them. */
const byAge = (a: Generation, b: Generation) =>
  a.created_at.localeCompare(b.created_at) ||
  (a.sheet?.rank ?? 0) - (b.sheet?.rank ?? 0) ||
  a.id.localeCompare(b.id);

/** Marks each cell whose shown image is a live reference of the character: approved wins
 * over candidate; a retired reference counts for nothing (ST-15). Without a character to give
 * references to (`null`), the image kept is the validated one. */
export function withReferences(
  board: SheetBoard,
  items: readonly { status: string; asset: { id: string } }[] | null,
): SheetBoard {
  if (items === null) {
    return {
      ...board,
      sets: board.sets.map((s) => ({
        ...s,
        cells: s.cells.map((c) => ({ ...c, reference: c.chosen ? "approved" : null })),
      })),
    };
  }
  const state = new Map<string, CellReference>();
  for (const i of items) {
    if (i.status === "approved") state.set(i.asset.id, "approved");
    else if (i.status === "candidate" && !state.has(i.asset.id)) state.set(i.asset.id, "candidate");
  }
  return {
    ...board,
    sets: board.sets.map((s) => ({
      ...s,
      cells: s.cells.map((c) => ({
        ...c,
        reference: c.output ? (state.get(c.output.asset.id) ?? null) : null,
      })),
    })),
  };
}

/** Every image a cell can show: its versions, newest first, and the one taken from elsewhere. */
export function cellImages(cell: SheetCellView): GenerationOutput[] {
  const { output, versions } = cell;
  return output && !versions.some((v) => v.id === output.id) ? [output, ...versions] : versions;
}

/** A cell with something to answer: an image not validated, or a new version of one that is. */
export function awaitsAnswer(cell: SheetCellView): boolean {
  return cell.output !== null && (cell.reference !== "approved" || Boolean(cell.fresh));
}

/**
 * The cells of every sheet of the exploration (ADR 0008): a cell gathers the generations made
 * for it (one image each) and shows the image a person kept, else its newest. Sets and cells
 * follow `order` (the kind's presets), then the cells people added. A generation of several
 * cells is an old sheet: its images are listed apart until a person keeps one for a cell.
 */
export function sheetBoard(
  generations: readonly Generation[],
  choices: readonly SheetChoice[] = [],
  order: readonly SheetSet[] = [],
): SheetBoard {
  const sheets = generations.filter((g) => g.sheet).sort(byAge);
  const outputs = new Map<string, { output: GenerationOutput; generation: Generation }>();
  for (const g of generations)
    for (const o of g.outputs) outputs.set(o.id, { output: o, generation: g });
  const chosen = new Map(choices.map((c) => [`${c.set}.${c.cell}`, c]));
  const chosenIds = new Set(choices.map((c) => c.output_id));

  type Draft = { set: string; label: string; cells: Map<string, SheetCellView> };
  const sets = new Map<string, Draft>();
  for (const s of order) sets.set(s.set, { set: s.set, label: s.label, cells: new Map() });
  const ensureSet = (set: string, label: string) => {
    if (!sets.has(set)) sets.set(set, { set, label, cells: new Map() });
    return sets.get(set)!;
  };
  const presetCell = (set: string, key: string) =>
    order.find((s) => s.set === set)?.cells.find((c) => c.key === key);
  const blank = (set: string, key: string, label: string, attrs: OutputAttrs): SheetCellView => ({
    set,
    key,
    label,
    attrs,
    output: null,
    chosen: false,
    state: "done",
    versions: [],
    generation: null,
    issues: [],
  });

  const old: OldSheetImage[] = [];
  for (const g of sheets) {
    const sheet = g.sheet!;
    if (isOldSheet(g)) {
      for (const o of g.outputs) {
        const cell = sheet.cells[o.index];
        if (cell && !chosenIds.has(o.id))
          old.push({
            set: sheet.set,
            setLabel: sheet.label,
            key: cell.key,
            label: cell.label,
            output: o,
            generation: g,
          });
      }
      continue;
    }
    const [cell] = sheet.cells;
    if (!cell) continue;
    const draft = ensureSet(sheet.set, sheet.label);
    const view = draft.cells.get(cell.key) ?? blank(sheet.set, cell.key, cell.label, cell.attrs);
    view.generation = g; // generations are read oldest first: the last one wins
    view.versions = [...g.outputs, ...view.versions];
    draft.cells.set(cell.key, view);
  }
  for (const c of choices) {
    const draft = ensureSet(c.set, order.find((s) => s.set === c.set)?.label ?? c.set);
    if (draft.cells.has(c.cell)) continue;
    const preset = presetCell(c.set, c.cell);
    draft.cells.set(
      c.cell,
      blank(c.set, c.cell, preset?.label ?? c.cell, preset?.attrs ?? ({} as OutputAttrs)),
    );
  }

  const result: SheetSetView[] = [];
  for (const draft of sets.values()) {
    if (draft.cells.size === 0) continue;
    const preset = order.find((s) => s.set === draft.set)?.cells.map((c) => c.key) ?? [];
    const rank = (key: string) => {
      const i = preset.indexOf(key);
      return i === -1 ? preset.length : i;
    };
    const cells = [...draft.cells.values()]
      .map((view, i) => ({ view, i }))
      .sort((a, b) => rank(a.view.key) - rank(b.view.key) || a.i - b.i)
      .map(({ view }) => {
        const choice = chosen.get(`${view.set}.${view.key}`);
        const keptId = choice?.output_id;
        const sinceChoice = (at: string) =>
          !choice || Date.parse(at) > Date.parse(choice.chosen_at);
        const kept = keptId ? outputs.get(keptId) : undefined;
        const output = kept?.output ?? view.versions[0] ?? null;
        const latestOutput = view.generation?.outputs[0] ?? null;
        const state = view.generation ? cellState(view.generation, latestOutput) : "done";
        const newest = view.versions[0];
        return {
          ...view,
          output,
          chosen: keptId !== undefined,
          concept: output
            ? ((kept ?? outputs.get(output.id))?.generation.sheet?.concept_asset_id ?? null)
            : null,
          state,
          fresh:
            choice && newest && newest.id !== keptId && sinceChoice(newest.created_at)
              ? newest
              : null,
          missed: state === "failed" && output !== null && sinceChoice(view.generation!.created_at),
          issues: output
            ? outputIssues(output, (kept ?? outputs.get(output.id))?.generation ?? null).filter(
                (code) => !(keptId && code === "old_sheet"),
              )
            : [],
        } satisfies SheetCellView;
      });
    result.push({ set: draft.set, label: draft.label, cells });
  }
  const latest = sheets.at(-1)?.sheet?.sheet_id ?? null;
  return {
    sets: result,
    old,
    latestSheetId: latest,
    running: sheets.some((g) => isActive(g)),
  };
}

/** The cells whose image was made from another concept than the one chosen now (ST-21). */
export function datedCells(sets: readonly SheetSetView[], concept: string | null): SheetCellView[] {
  return sets
    .flatMap((s) => s.cells)
    .filter((c) => concept && c.output && c.concept && c.concept !== concept);
}

/** "4/11 cases": cells with an image. */
export function sheetProgress(sets: readonly SheetSetView[]): { done: number; total: number } {
  const cells = sets.flatMap((s) => s.cells);
  return { done: cells.filter((c) => c.output).length, total: cells.length };
}

/** The cells to make again when the sheet is relaunched: every one a person did not keep. */
export function unkeptRequest(sets: readonly SheetSetView[]): SheetSetRequest[] {
  return sets
    .map((s) => ({
      set: s.set,
      extra: [],
      only: s.cells
        .filter((c) => !c.chosen && c.reference !== "approved" && !c.key.startsWith("free_"))
        .map((c) => c.key),
    }))
    .filter((r) => r.only.length > 0);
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

/** The permanent features of a place, then what may change (ST-20): the keys Claude is asked
 * for in `agents/prompts/assist/structure_profile.md`. */
export const PLACE_CORE_FIELDS: { key: string; label: string }[] = [
  { key: "architecture", label: "Architecture" },
  { key: "layout", label: "Plan" },
  { key: "materials", label: "Matières" },
  { key: "light", label: "Lumière" },
  { key: "elements", label: "Éléments fixes" },
];

export const PLACE_SURFACE_FIELDS: { key: string; label: string }[] = [
  { key: "time", label: "Moment" },
  { key: "weather", label: "Météo" },
  { key: "objects", label: "Objets mobiles" },
];

/** The rows a profile card shows for a kind. */
export function profileFields(kind: string) {
  return kind === "location"
    ? { core: PLACE_CORE_FIELDS, surface: PLACE_SURFACE_FIELDS }
    : { core: CORE_FIELDS, surface: SURFACE_FIELDS };
}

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
