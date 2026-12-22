/** The wardrobe of a character (L2-02). Pure, so unit-tested. */
import type { components } from "@studio/ts-types/api";

export type Outfit = components["schemas"]["LookOut"];
export type WardrobeChoice = components["schemas"]["WardrobeOut"];

/** Where an outfit stands, in a few words. */
export function lookLine(look: Pick<Outfit, "worn" | "since" | "images" | "lifecycle">): string {
  const since = look.since
    ? look.since.episode === 0
      ? "Depuis le début de l’histoire"
      : `À partir de l’épisode ${look.since.episode}`
    : null;
  if (since) return look.worn ? `${since} · portée` : since;
  if (look.lifecycle === "candidate") return "Attend votre décision";
  if (look.images > 0) return "Approuvée";
  return "En préparation dans le Lab";
}

/** `?outfit=<entity id>:<slug>`: the look a composer opens with. */
export function parseOutfit(search: string): Record<string, string> {
  const value = new URLSearchParams(search).get("outfit") ?? "";
  const cut = value.indexOf(":");
  return cut > 0 && cut < value.length - 1 ? { [value.slice(0, cut)]: value.slice(cut + 1) } : {};
}

/** The choice of one entity; null is its usual look, which needs no entry. */
export function withOutfit(
  outfits: Readonly<Record<string, string>>,
  entityId: string,
  slug: string | null,
): Record<string, string> {
  const next = { ...outfits };
  if (slug) next[entityId] = slug;
  else delete next[entityId];
  return next;
}
