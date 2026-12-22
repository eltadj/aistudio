/**
 * What the person can ask Claude about what is on screen (ST-22): short requests offered in
 * the panel, that they complete and send. Each one gives an answer or a card to launch.
 */
import type { SelectedItem } from "./selection";

export type SubjectKind = "character" | "location" | "other";

export interface CopilotContext {
  items: readonly Pick<SelectedItem, "kind" | "media">[];
  subject: SubjectKind | null;
}

const ABOUT_IMAGE: Record<SubjectKind, readonly string[]> = {
  character: ["Change sa veste", "Montre-le de profil", "Anime cette image"],
  location: ["Crée une autre version de ce lieu", "Montre ce lieu la nuit", "Anime cette image"],
  other: ["Change la lumière", "Crée une autre version", "Anime cette image"],
};

export function suggestions({ items, subject }: CopilotContext): string[] {
  const media = items.filter((i) => i.kind !== "entity" && i.media !== "audio");
  if (media.length > 1) return ["Compare ces images", "Laquelle garder, et pourquoi ?"];
  if (media.length === 1) {
    // A video is seen by its poster: nothing to modify in it.
    if (media[0]!.media === "video") return ["Propose un autre mouvement", "Propose 3 variantes"];
    return [...ABOUT_IMAGE[subject ?? "other"], "Qu’est-ce qu’on peut améliorer ?"];
  }
  return ["Propose 3 variantes", "Par où commencer ?"];
}
