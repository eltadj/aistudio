import type { EntityProfile } from "@studio/ts-types/ir";

export type EntityKind = EntityProfile["kind"];

export const ENTITY_KIND_LABELS: Record<EntityKind, string> = {
  character: "Personnage",
  location: "Lieu",
  prop: "Accessoire",
  outfit: "Tenue",
  voice: "Voix",
  creature: "Créature",
  faction: "Faction",
};

export function isEntityKind(kind: string): kind is EntityKind {
  return kind in ENTITY_KIND_LABELS;
}

/** Singular name of a kind ("Personnage"); an unknown kind is shown as is. */
export function kindName(kind: string): string {
  return isEntityKind(kind) ? ENTITY_KIND_LABELS[kind] : kind;
}

/** Stable hue in [0, 360) for an id: placeholder thumbnails keep their colour across renders. */
export function seedHue(seed: string): number {
  let hash = 2166136261; // FNV-1a
  for (let i = 0; i < seed.length; i += 1) {
    hash ^= seed.charCodeAt(i);
    hash = Math.imul(hash, 16777619);
  }
  return (hash >>> 0) % 360;
}

/** Up to two initials: "Mira" → "M", "Le Vieux Gus" → "LG". */
export function initials(name: string): string {
  const words = name.trim().split(/\s+/).filter(Boolean);
  if (words.length === 0) return "?";
  const first = words[0]!.charAt(0);
  const last = words.length > 1 ? words[words.length - 1]!.charAt(0) : "";
  return (first + last).toUpperCase();
}
