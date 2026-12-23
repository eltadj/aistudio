/**
 * References and capsule (docs/plan.md 17.7 steps 10 and 12, S9, S16; L1-08): references
 * grouped by role, the review queue walked with the keyboard, the reasons of a rejection, the
 * outputs of a sheet still to propose, and what the capsule build says is missing. Pure, so
 * unit-tested.
 */
import type { components } from "@studio/ts-types/api";
import { yawLabel } from "./format";
import type { GenerationOutput } from "./lab";
import { EXPRESSIONS, POSES } from "./meta";

type Schemas = components["schemas"];
export type CapsuleItem = Schemas["CapsuleItemOut"];
export type CapsuleRole = CapsuleItem["role"];
export type CapsuleBuild = Schemas["CapsuleBuildOut"];
export type CapsuleCheck = Schemas["CapsuleCheckOut"];
export type CapsuleBuildEstimate = Schemas["CapsuleBuildEstimateOut"];
export type InboxReference = Schemas["InboxReferenceOut"];
export type IdentityComparison = Schemas["CompareIdentityOut"];
export type IdentityAspect = Schemas["IdentityAspectOut"];
export type SheetSetRequest = Schemas["SheetSetRequest"];

/** Order of the groups on the board: identity first, then what shots draw on. */
export const ROLE_ORDER: readonly CapsuleRole[] = [
  "anchor",
  "view",
  "expression",
  "outfit",
  "detail",
  "motion",
  "voice",
  "style",
  "plate",
  "negative",
];

/** Group titles (plural). */
export const ROLE_GROUPS: Record<CapsuleRole, string> = {
  anchor: "Référence officielle",
  view: "Vues",
  expression: "Expressions",
  outfit: "Tenues",
  detail: "Détails",
  motion: "Mouvement",
  voice: "Voix",
  style: "Style",
  plate: "Plaques",
  negative: "Négatifs",
};

/** One reference's name (singular). */
export const ROLE_NAMES: Record<CapsuleRole, string> = {
  anchor: "Officielle",
  view: "Vue",
  expression: "Expression",
  outfit: "Tenue",
  detail: "Détail",
  motion: "Mouvement",
  voice: "Voix",
  style: "Style",
  plate: "Plaque",
  negative: "Négatif",
};

/**
 * Why a reference is rejected (docs/plan.md 17.7: « R rejeter (raisons 1-9) »): keys 1 to 9.
 * The reason is stored as written on the decision (`reviews`).
 */
export const REJECT_REASONS: readonly string[] = [
  "Identité différente",
  "Angle incorrect",
  "Proportions",
  "Tenue incorrecte",
  "Couleurs fausses",
  "Artefacts",
  "Flou ou bruit",
  "Expression fausse",
  "Doublon",
];

/** Where a view sits around the character: front, then left and right alternately, back last. */
function yawRank(yaw: number | null | undefined): number {
  if (yaw === null || yaw === undefined) return 1000;
  const a = Math.abs(yaw);
  return a * 2 + (yaw > 0 ? 1 : 0);
}

/** « Trois-quarts gauche »: an angle in words, with its side. */
function sidedYaw(yaw: number): string {
  const label = yawLabel(yaw);
  return label === "Face" || label === "Dos" ? label : `${label} ${yaw < 0 ? "gauche" : "droit"}`;
}

/** The French name of a known value, else the words a person typed. */
function choiceLabel(choices: readonly { value: string; label: string }[], value: string): string {
  return choices.find((c) => c.value === value)?.label ?? value;
}

/** The caption of a reference: role, angle (or expression, pose), outfit. */
export function referenceLabel(
  item: Pick<CapsuleItem, "role" | "is_anchor" | "view_yaw" | "attrs" | "outfit_slug" | "tags">,
): string {
  const parts: string[] = [
    item.is_anchor && item.role !== "anchor" ? "Officielle" : ROLE_NAMES[item.role],
  ];
  if (item.view_yaw !== null && item.view_yaw !== undefined) {
    parts.push(sidedYaw(item.view_yaw));
  }
  if (item.attrs.expression) parts.push(choiceLabel(EXPRESSIONS, item.attrs.expression));
  if (item.attrs.pose) parts.push(choiceLabel(POSES, item.attrs.pose));
  if (item.outfit_slug) parts.push(item.outfit_slug);
  // A view or a detail of a place has no angle: its sheet cell named it, last tag (ST-23).
  const named = item.tags.at(-1);
  const saysMore = item.role === "view" || item.role === "detail" || item.role === "motion";
  if (parts.length === 1 && named && saysMore) {
    parts.push(named.charAt(0).toLocaleUpperCase("fr") + named.slice(1));
  }
  return parts.join(" · ");
}

export interface RoleGroup {
  role: CapsuleRole;
  label: string;
  items: CapsuleItem[];
}

function compare(a: CapsuleItem, b: CapsuleItem): number {
  return (
    yawRank(a.view_yaw) - yawRank(b.view_yaw) ||
    a.created_at.localeCompare(b.created_at) ||
    a.id.localeCompare(b.id)
  );
}

/** Live references (candidates and approved) by role, in board order; retired ones are left
 * out. Views go around the character, the others by age. */
export function groupByRole(items: readonly CapsuleItem[]): RoleGroup[] {
  const live = items.filter((i) => i.status !== "retired");
  return ROLE_ORDER.flatMap((role) => {
    const of = live.filter((i) => i.role === role).sort(compare);
    return of.length ? [{ role, label: ROLE_GROUPS[role], items: of }] : [];
  });
}

/** Approved anchors (role anchor, or any approved reference marked as one). */
export function anchorsOf(items: readonly CapsuleItem[]): CapsuleItem[] {
  return items.filter((i) => i.status === "approved" && i.is_anchor).sort(compare);
}

/** The candidates in board order: what J and K walk through. */
export function reviewQueue(items: readonly CapsuleItem[]): CapsuleItem[] {
  return groupByRole(items).flatMap((g) => g.items.filter((i) => i.status === "candidate"));
}

/** The reference shown: the one picked if it is still live, else the first candidate, else
 * the first live reference. */
export function currentItem(
  items: readonly CapsuleItem[],
  picked: string | null,
): CapsuleItem | null {
  const live = groupByRole(items).flatMap((g) => g.items);
  return live.find((i) => i.id === picked) ?? reviewQueue(items)[0] ?? live[0] ?? null;
}

/** The next (or previous) reference on the board from `id`, candidates and approved alike;
 * null at either end. */
export function neighbour(items: readonly CapsuleItem[], id: string, step: 1 | -1): string | null {
  const live = groupByRole(items).flatMap((g) => g.items);
  const at = live.findIndex((i) => i.id === id);
  if (at < 0) return live[0]?.id ?? null;
  return live[at + step]?.id ?? null;
}

/** After deciding on `id`: the next candidate in the queue, else the one before, else none. */
export function nextCandidate(items: readonly CapsuleItem[], id: string): string | null {
  const queue = reviewQueue(items);
  const at = queue.findIndex((i) => i.id === id);
  if (at < 0) return queue[0]?.id ?? null;
  return queue[at + 1]?.id ?? queue[at - 1]?.id ?? null;
}

export type ReviewAction =
  | { kind: "next" }
  | { kind: "previous" }
  | { kind: "approve" }
  | { kind: "anchor" }
  | { kind: "reject" }
  | { kind: "fix" }
  | { kind: "reason"; reason: string }
  | { kind: "cancel" };

/**
 * What a key does on the board (docs/plan.md 17.7): J next, K previous, A approve, ⇧A anchor
 * (asks for a confirmation), R reject, then 1 to 9 picks the reason, E (or F) has a part of it
 * done again; Escape cancels.
 */
export function reviewKey(
  event: Pick<KeyboardEvent, "key" | "shiftKey">,
  rejecting: boolean,
): ReviewAction | null {
  if (event.key === "Escape") return { kind: "cancel" };
  if (rejecting && /^[1-9]$/.test(event.key)) {
    const reason = REJECT_REASONS[Number(event.key) - 1];
    return reason ? { kind: "reason", reason } : null;
  }
  const key = event.key.toLowerCase();
  if (key === "j") return { kind: "next" };
  if (key === "k") return { kind: "previous" };
  if (key === "a") return event.shiftKey ? { kind: "anchor" } : { kind: "approve" };
  if (key === "r" && !event.shiftKey) return { kind: "reject" };
  if ((key === "e" || key === "f") && !event.shiftKey) return { kind: "fix" };
  return null;
}

/** Sheet outputs that can still be proposed: not rejected, not already a reference (even a
 * retired one: its decision stands). */
export function proposable<T extends Pick<GenerationOutput, "id" | "state" | "asset">>(
  outputs: readonly T[],
  items: readonly Pick<CapsuleItem, "source_output_id" | "asset">[],
): T[] {
  const promoted = new Set(items.map((i) => i.source_output_id).filter(Boolean));
  const assets = new Set(items.map((i) => i.asset.id));
  return outputs.filter(
    (o) => o.state !== "rejected" && !promoted.has(o.id) && !assets.has(o.asset.id),
  );
}

// ------------------------------------------------------------------ identity
export const ASPECT_LABELS: Record<IdentityAspect["aspect"], string> = {
  face: "Visage",
  silhouette: "Silhouette",
  hair: "Cheveux",
  clothes: "Vêtements",
  style: "Style",
};

export const VERDICT_LABELS: Record<IdentityAspect["verdict"], string> = {
  same: "Identique",
  differs: "Diffère",
  unclear: "Pas visible",
};

/** The aspects Claude saw differ, in the order it gave them. */
export function differing(comparison: Pick<IdentityComparison, "aspects">): IdentityAspect[] {
  return comparison.aspects.filter((a) => a.verdict === "differs");
}

/** "0,91". */
export function formatScore(score: number): string {
  return score.toLocaleString("fr-FR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

/** The identity score of a reference in a build, if it was measured. */
export function scoreOf(
  build: Pick<CapsuleBuild, "coherence"> | null | undefined,
  itemId: string,
): { identity: number; below: boolean } | null {
  const score = build?.coherence.scores.find((s) => s.item_id === itemId);
  return score ? { identity: score.identity, below: score.below } : null;
}

/** The references the build flags (under the threshold), lowest first. */
export function flagged(
  build: Pick<CapsuleBuild, "coherence">,
): { item_id: string; identity: number }[] {
  return build.coherence.scores
    .filter((s) => s.below)
    .sort((a, b) => a.identity - b.identity)
    .map((s) => ({ item_id: s.item_id, identity: s.identity }));
}

// ------------------------------------------------------------------ checklist (step 12)
/** Approved references that fill no line of the build's checklist (no angle or expression of a
 * cell, a role the checklist does not count): still in the capsule, said apart (ST-15). */
export function outsideChecklist(
  build: Pick<CapsuleBuild, "checks">,
  items: readonly CapsuleItem[],
): Set<string> {
  const approved = items.filter((i) => i.status === "approved");
  const covered = new Set(
    build.checks.flatMap((c) => c.slots.flatMap((s) => (s.covered_by ? [s.covered_by] : []))),
  );
  const keys = new Set(build.checks.map((c) => c.key));
  for (const i of approved) {
    if (keys.has("anchor") && i.is_anchor) covered.add(i.id);
    if (keys.has("voice") && i.role === "voice") covered.add(i.id);
  }
  return new Set(approved.filter((i) => !covered.has(i.id)).map((i) => i.id));
}

/** "4/6". */
export function coverage(check: Pick<CapsuleCheck, "covered" | "needed">): string {
  return `${Math.min(check.covered, check.needed)}/${check.needed}`;
}

/** The cells to generate so that every unmet line with a sheet set is met: the missing cells,
 * only as many as the line still needs (4 expressions of 8: the first missing ones). */
export function missingRequest(checks: readonly CapsuleCheck[]): SheetSetRequest[] {
  const bySet = new Map<string, string[]>();
  for (const check of checks) {
    if (check.ok || !check.sheet_set) continue;
    const missing = check.slots.filter((s) => s.covered_by === null).map((s) => s.key);
    const wanted = missing.slice(0, Math.max(0, check.needed - check.covered));
    if (!wanted.length) continue;
    const keys = bySet.get(check.sheet_set) ?? [];
    bySet.set(check.sheet_set, [...keys, ...wanted.filter((k) => !keys.includes(k))]);
  }
  return [...bySet].map(([set, only]) => ({ set, extra: [], only }));
}

/** How many cells `missingRequest` asks for. */
export function missingCount(request: readonly SheetSetRequest[]): number {
  return request.reduce((n, r) => n + r.only.length, 0);
}

/** "3f2a…9c01": a SHA-256 shortened for display. */
export function shortSha(sha: string): string {
  return sha.length > 12 ? `${sha.slice(0, 4)}…${sha.slice(-4)}` : sha;
}

/** Whether approved references changed since `build` (its checklist no longer holds):
 * compared on what the manifest holds, negatives aside. */
export function staleBuild(
  build: Pick<CapsuleBuild, "manifest">,
  items: readonly Pick<CapsuleItem, "status" | "role" | "is_anchor" | "asset">[],
): boolean {
  const approved = items.filter((i) => i.status === "approved" && i.role !== "negative");
  const now = new Set(approved.map((i) => i.asset.id));
  const then = new Set(build.manifest.items.map((i) => i.asset_id));
  const anchorsNow = new Set(approved.filter((i) => i.is_anchor).map((i) => i.asset.id));
  const anchorsThen = new Set(build.manifest.anchors);
  const same = (a: Set<string>, b: Set<string>) =>
    a.size === b.size && [...a].every((x) => b.has(x));
  return !same(now, then) || !same(anchorsNow, anchorsThen);
}

// ---------------------------------------------------------------- « Ajouter aux références »
/** A role offered by « Ajouter aux références » (ST-19), named for the entity's kind. */
export interface AddRole {
  role: CapsuleRole;
  label: string;
  /** What the role asks next: an angle, an expression, or nothing. */
  asks: "yaw" | "expression" | null;
}

const CHARACTER_ROLES: AddRole[] = [
  { role: "view", label: "Vue", asks: "yaw" },
  { role: "expression", label: "Expression", asks: "expression" },
  { role: "outfit", label: "Tenue", asks: null },
  { role: "detail", label: "Détail", asks: null },
  { role: "anchor", label: "Référence officielle", asks: null },
  { role: "style", label: "Style", asks: null },
];

const LOCATION_ROLES: AddRole[] = [
  { role: "plate", label: "Plan du lieu", asks: null },
  { role: "view", label: "Perspective", asks: "yaw" },
  { role: "detail", label: "Élément fixe", asks: null },
  { role: "anchor", label: "Référence officielle", asks: null },
  { role: "style", label: "Style", asks: null },
];

const OTHER_ROLES: AddRole[] = [
  { role: "view", label: "Vue", asks: "yaw" },
  { role: "detail", label: "Détail", asks: null },
  { role: "anchor", label: "Référence officielle", asks: null },
  { role: "style", label: "Style", asks: null },
];

/** What a clip becomes (L2-08): how the character moves. */
const CLIP_ROLES: AddRole[] = [{ role: "motion", label: "Mouvement", asks: null }];

/** The roles an image (or a clip) can take for an entity of `kind`, the usual one first. */
export function addRoles(kind: string, media: "image" | "video" = "image"): AddRole[] {
  if (media === "video") return CLIP_ROLES;
  if (kind === "character" || kind === "creature") return CHARACTER_ROLES;
  if (kind === "location") return LOCATION_ROLES;
  return OTHER_ROLES;
}

export interface AddReferenceChoice {
  entityId: string;
  role: CapsuleRole;
  yaw: number | null;
  expression: string | null;
}

/** The request « Ajouter et approuver » sends: a Lab output is promoted (its tags and
 * metadata come along), any other stored image is added by its asset. Both approve at once. */
export function addReferenceRequest(
  media: { assetId: string; outputId?: string | null },
  choice: AddReferenceChoice,
):
  | {
      kind: "output";
      outputId: string;
      body: Schemas["PromoteIn"];
    }
  | { kind: "asset"; entityId: string; body: Schemas["CapsuleItemIn"] } {
  const attrs: Schemas["ReferenceAttrs"] = { ir_version: "1" };
  const asks = [...CHARACTER_ROLES, ...LOCATION_ROLES].find((r) => r.role === choice.role)?.asks;
  if (asks === "yaw" && choice.yaw !== null) attrs.view_yaw = choice.yaw;
  if (asks === "expression" && choice.expression) attrs.expression = choice.expression;
  const said = Object.keys(attrs).length > 1 ? attrs : null;
  if (media.outputId) {
    return {
      kind: "output",
      outputId: media.outputId,
      body: { entity_id: choice.entityId, role: choice.role, attrs: said, approve: true },
    };
  }
  return {
    kind: "asset",
    entityId: choice.entityId,
    body: { asset_id: media.assetId, role: choice.role, attrs: said, approve: true },
  };
}
