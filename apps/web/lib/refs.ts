import type { SpecReference } from "@studio/ts-types/ir";

export type RefSource = SpecReference["source"];
export type RefScope = SpecReference["scope"];

/** How a reference chip looks (docs/plan.md 17.4): who chose it, and whether it lasts. */
export interface RefLook {
  /** "auto": picked by the planner or Claude (violet edge); "manual": picked by a person. */
  origin: "auto" | "manual";
  /** Temporary references are hatched: for this generation only, or pinned on the exploration. */
  temporary: "this_generation" | "pinned" | null;
}

export function refLook(source: RefSource, scope: RefScope): RefLook {
  if (source === "pinned") return { origin: "manual", temporary: "pinned" };
  return {
    origin: source === "auto" ? "auto" : "manual",
    temporary: scope === "temporary" ? "this_generation" : null,
  };
}

export const TEMPORARY_LABELS: Record<NonNullable<RefLook["temporary"]>, string> = {
  this_generation: "cette génération",
  pinned: "épinglée",
};

export type RefRole = SpecReference["item"]["role"];

export const REF_ROLE_LABELS: Record<RefRole, string> = {
  identity: "identité",
  outfit: "tenue",
  detail: "détail",
  prop: "accessoire",
  location_plate: "décor",
  keyframe: "image clé",
  style: "style",
  continuity: "continuité",
  voice: "voix",
  motion: "mouvement",
};
