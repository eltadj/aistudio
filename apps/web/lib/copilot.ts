/**
 * What the person can ask Claude about what is on screen (ST-22): short requests offered in
 * the panel, that they complete and send. Each one gives an answer or a card to launch.
 */
import { type JourneyKind, isJourneyKind, journeyWords } from "./journey-words";
import type { SelectedItem } from "./selection";

/** What a suggestion is about: a kind with its own journey, or anything else. */
export type SubjectKind = JourneyKind | "other";

export function subjectKind(kind: string | null | undefined): SubjectKind {
  return isJourneyKind(kind) ? kind : "other";
}

export interface CopilotContext {
  items: readonly Pick<SelectedItem, "kind" | "media">[];
  subject: SubjectKind | null;
  /** The step of a journey on screen, or the tab of an episode; undefined elsewhere. */
  view?: string;
}

/** At the steps that are not about an image, what helps there comes first (ST-23). */
const AT_STEP: Record<string, readonly string[]> = {
  describe: ["Aide-moi à préciser mon idée", "Pose-moi trois questions"],
  structure: ["Aide-moi à préciser mon idée", "Pose-moi trois questions"],
  voice: ["Quelle voix lui irait ?", "Écris-lui une réplique"],
  canon: ["Imagine une première scène", "Résume ce qui ne change jamais"],
};

/** Beside an episode, by its tab: the showrunner writes the script and has images redone. */
const IN_EPISODE: Record<string, readonly string[]> = {
  script: ["Rends la fin plus drôle", "Raccourcis les répliques", "Qu’est-ce qui manque ?"],
  storyboard: ["Refais ce plan de nuit", "Refais ce plan de plus près", "Le rythme tient-il ?"],
  clips: ["Quel clip refaire en premier ?", "Refais le clip A plus lentement"],
  montage: ["Le début accroche-t-il ?", "Refais ce plan plus lentement"],
};

const ABOUT_ANY = ["Change la lumière", "Crée une autre version", "Anime cette image"];

function aboutImage(subject: SubjectKind | null): readonly string[] {
  return subject === null || subject === "other" ? ABOUT_ANY : journeyWords(subject).asks;
}

export function suggestions({ items, subject, view }: CopilotContext): string[] {
  const here = view ? (AT_STEP[view] ?? IN_EPISODE[view]) : undefined;
  if (here) return [...here];
  const media = items.filter((i) => i.kind !== "entity" && i.media !== "audio");
  if (media.length > 1) return ["Compare ces images", "Laquelle garder, et pourquoi ?"];
  if (media.length === 1) {
    // A video is seen by its poster: nothing to modify in it.
    if (media[0]!.media === "video") return ["Propose un autre mouvement", "Propose 3 variantes"];
    return [...aboutImage(subject), "Qu’est-ce qu’on peut améliorer ?"];
  }
  return ["Propose 3 variantes", "Par où commencer ?"];
}
