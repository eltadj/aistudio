/**
 * Canon entry of a draft (docs/plan.md 17.7, steps 13 and 14; L1-10): which panel the step
 * shows, the change set read as a diff, the lint report in a few lines, and when it starts in
 * the story. Pure, so unit-tested.
 */
import type { components } from "@studio/ts-types/api";
import { kindName } from "./entity";
import { fieldLabel } from "./journey";
import { ALL_FIELDS } from "./journey-words";
import type { Lifecycle } from "./lifecycle";

type Schemas = components["schemas"];
export type CanonEntry = Schemas["CanonEntryOut"];
export type ChangeSet = Schemas["ChangeSetOut"];

/** Provisional slug of a draft (`studio_core/lab/drafts.py`). */
export const DRAFT_SLUG_PREFIX = "draft-";
/** Story positions: the episode sits above 48 bits (`studio_core/ir/base.py`). */
const EPISODE_UNIT = 2 ** 48;

/**
 * - `propose`: the draft can be proposed (or proposed again after a rejection);
 * - `review`: the change set waits for a person's approval;
 * - `done`: the entity is in the canon (step 14).
 */
export type CanonPhase = "propose" | "review" | "done";

export function canonPhase(lifecycle: Lifecycle, entry: CanonEntry | null | undefined): CanonPhase {
  if (lifecycle === "canonical" || lifecycle === "approved") return "done";
  const status = entry?.change_set.status;
  if (lifecycle === "candidate" && (status === "awaiting_approval" || status === "approved")) {
    return "review";
  }
  return "propose";
}

/** Why « Proposer au canon » is not offered yet, or null. */
export function proposeBlocked(slug: string, approvedReferences: number): string | null {
  if (slug.startsWith(DRAFT_SLUG_PREFIX)) {
    return "Son identifiant est encore provisoire : donnez-lui un nom dans sa fiche.";
  }
  if (approvedReferences === 0) {
    return "Aucune référence approuvée : sa capsule serait vide (étape Références).";
  }
  return null;
}

export interface DiffLine {
  /** The event type, shown as is ("EntityCreated"). */
  type: string;
  /** What it says, for a person. */
  detail: string;
}

function plural(n: number, one: string, many: string): string {
  return `${n} ${n > 1 ? many : one}`;
}

/** The name a person reads for an attribute (« Tenue »), else its key. */
function attrLabel(key: string): string {
  return fieldLabel(ALL_FIELDS, key);
}

/** One line of the diff card per op. `references` is the manifest's size, when known. */
export function diffLines(
  ops: readonly Record<string, unknown>[],
  references?: number,
  wearer?: string,
): DiffLine[] {
  // The entity it brings in; another one's capsule is its wearer's (L2-02).
  const created = ops
    .filter((op) => (op.event as { type?: string } | undefined)?.type === "EntityCreated")
    .map((op) => op.subject_id);
  return ops.map((op) => {
    const event = (op.event ?? {}) as Record<string, unknown>;
    const type = String(event.type ?? "?");
    switch (type) {
      case "EntityCreated": {
        const core = Object.keys((event.core ?? {}) as object).length;
        const parts = [
          kindName(String(event.kind)),
          String(event.slug),
          `« ${String(event.name)} »`,
          `noyau (${plural(core, "attribut", "attributs")})`,
        ];
        return { type, detail: parts.join(" · ") };
      }
      case "SurfaceAttributeSet":
        return { type, detail: `${attrLabel(String(event.attr))} : ${String(event.value)}` };
      case "CapsuleVersionPublished": {
        if (created.length > 0 && !created.includes(event.entity_id)) {
          return { type, detail: `v${String(event.version)} de ${wearer ?? "son personnage"}` };
        }
        const parts = [`v${String(event.version)}`];
        if (references !== undefined) parts.push(plural(references, "référence", "références"));
        return { type, detail: parts.join(" · ") };
      }
      case "OutfitChanged":
        return { type, detail: `${wearer ?? "le personnage"} la porte` };
      default:
        return { type, detail: "" };
    }
  });
}

/** The episode a story position falls in. */
export function episodeOf(storyPos: number): number {
  return Math.floor(storyPos / EPISODE_UNIT);
}

/** « épisode 0 (fondateur) », « épisode 3 ». */
export function episodeLabel(episode: number): string {
  return episode === 0 ? "épisode 0 (fondateur)" : `épisode ${episode}`;
}

/** Where the change set starts: the story position of its first op. */
export function entryEpisode(changeSet: ChangeSet): number {
  const first = changeSet.ops[0] as { story_pos?: number } | undefined;
  return episodeOf(first?.story_pos ?? 0);
}

export interface LintLine {
  tone: "ok" | "warning" | "error" | "info";
  text: string;
}

/**
 * The validation report in a few lines: errors and conflicts first, then the lint findings
 * (missing references among them), then « aucun conflit » when the change set can apply.
 */
export function lintLines(changeSet: ChangeSet): LintLine[] {
  const report = changeSet.validation;
  const lines: LintLine[] = [];
  for (const e of report.errors ?? []) lines.push({ tone: "error", text: e.message });
  for (const c of report.conflicts ?? []) {
    lines.push({ tone: "error", text: `Conflit : ${c.type} a déjà changé ${c.subject}` });
  }
  for (const f of report.lint ?? []) {
    if (f.rule_id === "capsule.coverage") {
      lines.push({ tone: "warning", text: `Manque accepté : ${f.evidence}` });
    } else {
      const tone = f.severity === "low" ? "info" : "warning";
      lines.push({ tone, text: `${f.message} (${f.rule_id})` });
    }
  }
  if (!(report.errors ?? []).length && !(report.conflicts ?? []).length) {
    lines.unshift({ tone: "ok", text: "Aucun conflit" });
  }
  return lines;
}

/** The gaps a proposal leaves out, in a sentence (step 12 said they could be accepted). */
export function gapsSentence(gaps: readonly string[]): string | null {
  if (gaps.length === 0) return null;
  return `La capsule entre sans : ${gaps.join(", ")}. Vous pourrez la compléter dans une version suivante.`;
}
