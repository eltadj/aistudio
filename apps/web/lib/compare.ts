/**
 * What changes between two results (docs/plan.md 17.5, comparison; L2-04): the words of the
 * prompt, the references, the settings; and two videos kept on the same frame. Pure and
 * unit-tested; the screen is `components/media/compare-stage.tsx` and `compare-panel.tsx`.
 */
import { type GenerationSpec, type Model, modelLabel } from "./lab";
import { frameAt } from "./media";
import type { ApiPromptDoc } from "./prompt-doc";

// ------------------------------------------------------------------ prompt
export interface DiffPart {
  text: string;
  /** Where the words are: in both, only in A (removed), only in B (added). */
  side: "both" | "a" | "b";
}

/** Past this, comparing word by word is slow and unreadable: the two texts are shown whole. */
const MAX_WORDS = 1500;

export function wordDiff(a: string, b: string): DiffPart[] {
  const words = (s: string) => s.split(/\s+/).filter(Boolean);
  const [x, y] = [words(a), words(b)];
  if (x.length > MAX_WORDS || y.length > MAX_WORDS) {
    return a === b ? [{ text: a, side: "both" }] : [side(x, "a"), side(y, "b")];
  }
  // Longest common subsequence, from the end.
  const table = Array.from({ length: x.length + 1 }, () => new Uint16Array(y.length + 1));
  for (let i = x.length - 1; i >= 0; i--) {
    for (let j = y.length - 1; j >= 0; j--) {
      table[i]![j] =
        x[i] === y[j] ? table[i + 1]![j + 1]! + 1 : Math.max(table[i + 1]![j]!, table[i]![j + 1]!);
    }
  }
  const parts: DiffPart[] = [];
  const push = (word: string, where: DiffPart["side"]) => {
    const last = parts[parts.length - 1];
    if (last?.side === where) last.text += ` ${word}`;
    else parts.push({ text: word, side: where });
  };
  let [i, j] = [0, 0];
  while (i < x.length && j < y.length) {
    if (x[i] === y[j]) {
      push(x[i]!, "both");
      i++;
      j++;
    } else if (table[i + 1]![j]! >= table[i]![j + 1]!) push(x[i++]!, "a");
    else push(y[j++]!, "b");
  }
  while (i < x.length) push(x[i++]!, "a");
  while (j < y.length) push(y[j++]!, "b");
  return parts;
}

function side(words: string[], where: "a" | "b"): DiffPart {
  return { text: words.join(" "), side: where };
}

/** What a person reads of a prompt: the names of the mentions, not their tags. */
export function promptText(
  doc: ApiPromptDoc | null | undefined,
  spec: Pick<GenerationSpec, "prompt" | "instruction">,
): string {
  const written = doc?.segments
    .map((s) =>
      s.kind === "text" ? s.text : s.kind === "mention" ? `@${s.label}` : "[image jointe]",
    )
    .join("")
    .trim();
  return [written || spec.prompt, spec.instruction].filter((t) => t.trim()).join(" ");
}

// ------------------------------------------------------------------ references and settings
export interface ReferenceShown {
  assetId: string;
  label: string;
  media: "image" | "video" | "audio";
}

export interface ReferencesDiff {
  onlyA: ReferenceShown[];
  onlyB: ReferenceShown[];
  both: number;
}

/** References by their image: the same picture under another label is the same reference. */
export function referencesDiff(
  a: Pick<GenerationSpec, "references" | "source_asset_id">,
  b: Pick<GenerationSpec, "references" | "source_asset_id">,
): ReferencesDiff {
  const shown = (spec: typeof a): Map<string, ReferenceShown> => {
    const all = new Map<string, ReferenceShown>();
    if (spec.source_asset_id)
      all.set(spec.source_asset_id, {
        assetId: spec.source_asset_id,
        label: "image de départ",
        media: "image",
      });
    for (const { item } of spec.references) {
      if (!all.has(item.asset_id))
        all.set(item.asset_id, { assetId: item.asset_id, label: item.label, media: item.media });
    }
    return all;
  };
  const [x, y] = [shown(a), shown(b)];
  return {
    onlyA: [...x.values()].filter((r) => !y.has(r.assetId)),
    onlyB: [...y.values()].filter((r) => !x.has(r.assetId)),
    both: [...x.keys()].filter((k) => y.has(k)).length,
  };
}

export interface SettingDiff {
  label: string;
  a: string;
  b: string;
}

const show = (value: unknown): string =>
  value === undefined || value === null || value === ""
    ? "—"
    : typeof value === "boolean"
      ? value
        ? "oui"
        : "non"
      : String(value);

/** The settings that differ, by the name the picker gives them. */
export function settingsDiff(
  a: Pick<GenerationSpec, "backend_id" | "params" | "n_outputs">,
  b: Pick<GenerationSpec, "backend_id" | "params" | "n_outputs">,
  models: readonly Model[],
): SettingDiff[] {
  const model = (id: string) => models.find((m) => m.backend_id === id);
  const name = (id: string) => {
    const found = model(id);
    return found ? modelLabel(found) : "modèle retiré";
  };
  const rows: SettingDiff[] = [];
  if (a.backend_id !== b.backend_id)
    rows.push({ label: "Modèle", a: name(a.backend_id), b: name(b.backend_id) });
  const offered = [...(model(a.backend_id)?.params ?? []), ...(model(b.backend_id)?.params ?? [])];
  for (const key of new Set([...Object.keys(a.params), ...Object.keys(b.params)])) {
    const [x, y] = [show(a.params[key]), show(b.params[key])];
    // A setting the picker does not offer is an internal one: it is not named here.
    const label = offered.find((p) => p.name === key)?.label;
    if (x !== y && label) rows.push({ label, a: x, b: y });
  }
  return rows;
}

// ------------------------------------------------------------------ two videos, one clock
/** A follower further than this (seconds) is moved at once; closer, its speed catches up. */
const JUMP_S = 0.25;
const MAX_NUDGE = 0.1;

/**
 * How the follower of two videos catches up with the leader while they play: nothing within
 * half a frame, a slightly different speed up to a quarter of a second, a jump past it.
 */
export function catchUp(leader: number, follower: number, fps: number) {
  const late = leader - follower;
  if (Math.abs(late) <= 0.5 / fps) return { rate: 1, jump: false };
  if (Math.abs(late) > JUMP_S) return { rate: 1, jump: true };
  return { rate: 1 + Math.max(-MAX_NUDGE, Math.min(MAX_NUDGE, late)), jump: false };
}

/** The time both stop on: the middle of the leader's frame, never between two frames. */
export function settleOn(time: number, fps: number, duration: number): number {
  const last = Math.max(0, Math.ceil(duration * fps - 1e-6) - 1);
  return (Math.min(frameAt(time, fps), last) + 0.5) / fps;
}
