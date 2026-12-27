/**
 * « À valider » (S16, docs/plan.md 17.5 and 17.11; M7-01): what waits for a person, of every
 * kind, in one queue walked with the keyboard. Pure, so unit-tested.
 */
import type { components } from "@studio/ts-types/api";
import { type AutopilotRun, largerBudget, runHref, stopWay, waitingFor } from "./autopilot";
import { type CanonEvent } from "./canon";
import type { ChangeSet } from "./canon-entry";
import { REJECT_REASONS, referenceLabel } from "./capsule";
import { NETWORK_NAMES } from "./distribution";
import { type Gate, episodeHref, theClip } from "./episode";
import { formatUsd } from "./format";

type Schemas = components["schemas"];
export type ReviewQueue = Schemas["ReviewQueueOut"];
export type ReviewCounts = Schemas["ReviewCountsOut"];
export type ReviewItem = ReviewQueue["items"][number];
export type ReviewKind = ReviewItem["kind"];
export type ReviewOf<K extends ReviewKind> = Extract<ReviewItem, { kind: K }>;

/** The tabs, in the order the queue asks: what holds the studio back first. */
export const REVIEW_TABS = [
  { key: "all", kind: null, label: "Tout", empty: "Rien n’attend votre décision." },
  {
    key: "gates",
    kind: "gate",
    label: "Épisodes",
    empty: "Aucun script, animatique ou montage n’attend votre accord.",
  },
  {
    key: "autopilot",
    kind: "autopilot",
    label: "Autopilot",
    empty: "L’Autopilot n’attend rien de vous.",
  },
  {
    key: "publications",
    kind: "publication",
    label: "Diffusion",
    empty: "Aucun envoi n’attend votre réponse.",
  },
  { key: "takes", kind: "take", label: "Clips", empty: "Aucun clip à regarder." },
  {
    key: "canon",
    kind: "canon",
    label: "Canon",
    empty: "Aucune entrée au canon n’attend votre accord.",
  },
  {
    key: "references",
    kind: "reference",
    label: "Références",
    empty: "Aucune référence à valider.",
  },
] as const satisfies readonly {
  key: string;
  kind: ReviewKind | null;
  label: string;
  empty: string;
}[];
export type ReviewTab = (typeof REVIEW_TABS)[number];

export function reviewTab(key: string | null | undefined): ReviewTab {
  return REVIEW_TABS.find((t) => t.key === key) ?? REVIEW_TABS[0];
}

export function waitingCount(counts: ReviewCounts, kind: ReviewKind | null = null): number {
  return kind ? counts[kind] : Object.values(counts).reduce((sum, n) => sum + n, 0);
}

/** What waits, in a sentence of the home page. */
export function waitingLabel(kind: ReviewKind, n: number): string {
  const many = n > 1;
  switch (kind) {
    case "gate":
      return many ? "étapes d’épisode à approuver" : "étape d’épisode à approuver";
    case "autopilot":
      return many ? "parcours où l’Autopilot vous attend" : "parcours où l’Autopilot vous attend";
    case "publication":
      return many ? "envois à vérifier" : "envoi à vérifier";
    case "take":
      return many ? "clips à regarder" : "clip à regarder";
    case "canon":
      return many ? "entrées au canon à approuver" : "entrée au canon à approuver";
    case "reference":
      return many ? "références à valider" : "référence à valider";
  }
}

// ------------------------------------------------------------------ items
/** The entity a change set creates, when it is a canon entry. */
export function createdBy(changeSet: Pick<ChangeSet, "ops">) {
  for (const op of changeSet.ops) {
    const event = op.event as CanonEvent | undefined;
    if (event?.type === "EntityCreated") {
      return { id: String(op.subject_id ?? ""), name: event.name, kind: event.kind };
    }
  }
  return null;
}

export const GATE_NAMES: Record<Gate, string> = {
  script: "Script",
  animatic: "Animatique",
  final: "Montage",
};

/** What an item is, in the queue. */
export function reviewTitle(item: ReviewItem): string {
  switch (item.kind) {
    case "gate":
      return `Épisode ${item.episode.number}, ${GATE_NAMES[item.gate].toLowerCase()}`;
    case "autopilot":
      return item.run.exploration_title;
    case "publication":
      return `Épisode ${item.episode.number}, ${NETWORK_NAMES[item.publication.network]}`;
    case "take":
      return `Épisode ${item.episode.number}, ${theClip(item.unit_key).replace(/^le /, "")}`;
    case "canon": {
      const created = createdBy(item.change_set);
      return created ? `${created.name} veut entrer au canon` : "Changement du canon";
    }
    case "reference":
      return `${item.reference.entity.name}, ${referenceLabel(item.reference.item)}`;
  }
}

/** Where an item lives, to see it with what is around it. */
export function reviewHref(item: ReviewItem, universe: string | undefined): string | null {
  switch (item.kind) {
    case "gate":
      return episodeHref(item.episode.id);
    case "publication":
      return `${episodeHref(item.episode.id)}?tab=distribution`;
    case "take":
      return episodeHref(item.episode.id, "video");
    case "autopilot":
      return universe ? runHref(universe, item.run) : null;
    case "canon":
      return universe ? `/u/${universe}/world` : null;
    case "reference":
      return universe
        ? `/u/${universe}/library/${item.reference.entity.slug}?tab=references`
        : null;
  }
}

/** The item shown: the one picked if it still waits, else the first. */
export function currentItem(
  items: readonly ReviewItem[],
  picked: string | null,
): ReviewItem | null {
  return items.find((i) => i.id === picked) ?? items[0] ?? null;
}

/** The one shown once `id` is decided: the next, or the last one left. */
export function itemAfter(items: readonly ReviewItem[], id: string): string | null {
  const at = items.findIndex((i) => i.id === id);
  return items[at + 1]?.id ?? items[at - 1]?.id ?? null;
}

// ------------------------------------------------------------------ decisions
/** What a person says of a clip they set aside: keys 1 to 9. */
export const TAKE_REASONS: readonly string[] = [
  "Le personnage change",
  "Mauvaise action",
  "Main ou visage raté",
  "Mauvais décor ou objet",
  "Voix ou réplique ratée",
  "Mouvement peu naturel",
  "Cadrage",
  "Style différent",
  "Rythme",
];
export const CANON_REASONS: readonly string[] = [
  "Contredit l’histoire",
  "Trop tôt",
  "Références à revoir",
  "Description inexacte",
  "Doublon",
];
export { REJECT_REASONS };

export const GATE_DONE: Record<Gate, string> = {
  script: "Script approuvé : Claude le découpe en plans",
  animatic: "Animatique approuvée : les clips peuvent être générés",
  final: "Montage approuvé : les fichiers se préparent",
};

/** What the answer to a stop of the Autopilot is: go on with these limits, or look first. */
export type StopAnswer =
  | { kind: "open"; label: string }
  | { kind: "continue"; label: string; body: { budget_usd?: number; max_steps?: number } };

export function stopAnswer(run: AutopilotRun): StopAnswer {
  if (!run.stop) return { kind: "open", label: "Ouvrir" };
  const way = stopWay(run.stop.reason, run.stop.step);
  if (waitingFor(run) || run.stop.reason === "canon")
    return { kind: "open", label: way.look?.label ?? "Ouvrir" };
  // The same words would be refused again.
  if (run.stop.reason === "content_policy") return { kind: "open", label: "Changer la consigne" };
  switch (way.asks) {
    case "budget": {
      const usd = largerBudget(run);
      return {
        kind: "continue",
        label: `Porter le budget à ${formatUsd(usd)} et continuer`,
        body: { budget_usd: usd },
      };
    }
    case "actions": {
      const more = 10;
      return {
        kind: "continue",
        label: `Autoriser ${more} actions de plus et continuer`,
        body: { max_steps: Math.max(run.envelope.max_steps!, run.actions) + more },
      };
    }
    default:
      return { kind: "continue", label: way.go, body: {} };
  }
}

// ------------------------------------------------------------------ keys
export type DecisionKey =
  | { kind: "next" | "previous" | "approve" | "refuse" | "fix" | "note" | "play" | "cancel" }
  | { kind: "step"; frames: 1 | -1 }
  | { kind: "reason"; reason: string };

/**
 * What a key does in the queue (docs/plan.md 17.11): J next, K previous, A approve, R refuse then
 * 1 to 9 for the reason, F or E to have it done again, N to note what is wrong, the space bar and the arrows on a video.
 */
export function decisionKey(
  event: Pick<KeyboardEvent, "key" | "shiftKey">,
  refusing: boolean,
  reasons: readonly string[],
): DecisionKey | null {
  if (event.key === "Escape") return { kind: "cancel" };
  if (event.key === " ") return { kind: "play" };
  if (event.key === "ArrowRight") return { kind: "step", frames: 1 };
  if (event.key === "ArrowLeft") return { kind: "step", frames: -1 };
  if (refusing && /^[1-9]$/.test(event.key)) {
    const reason = reasons[Number(event.key) - 1];
    return reason ? { kind: "reason", reason } : null;
  }
  if (event.shiftKey) return null;
  switch (event.key.toLowerCase()) {
    case "j":
      return { kind: "next" };
    case "k":
      return { kind: "previous" };
    case "a":
      return { kind: "approve" };
    case "r":
      return { kind: "refuse" };
    case "f":
    case "e":
      return { kind: "fix" };
    case "n":
      return { kind: "note" };
    default:
      return null;
  }
}
