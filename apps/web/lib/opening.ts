/** What a new video starts from (ST-37, ST-38, `lab/opening.py`).
 *
 * An image placed for a video is its first image and goes alone: whoever is mentioned is drawn
 * there already. The screen says so, and each image placed can be told to start the video or
 * only to inspire it.
 */
import type { GenerationSpec, PlannedReference, ReferencePlan } from "./lab";

/** The image a person says the video starts from, `none` of them; null: the studio's choice. */
export type FirstFrame = string | "none" | null;

export type VideoPart = "start" | "end" | "inspiration";

export const PART_LABELS: Record<VideoPart, string> = {
  start: "image de départ",
  end: "image d’arrivée",
  inspiration: "inspiration",
};

/** What an image somebody placed is to the video; null for a reference of an entity. */
export function partOf(plan: ReferencePlan, r: PlannedReference): VideoPart | null {
  const { asset_id: id, media, entity } = r.reference.item;
  if (id === plan.opening?.first_asset_id) return "start";
  if (id === plan.opening?.last_asset_id) return "end";
  return media === "image" && !entity && r.reference.source !== "auto" ? "inspiration" : null;
}

export interface OpeningWords {
  said: string;
  /** The references of whoever is mentioned: they can be sent too, or left again. */
  bring: { label: string; value: boolean } | null;
}

/** How the video starts, in a sentence; null when no image was placed for it. */
export function openingWords(plan: ReferencePlan, brought: boolean): OpeningWords | null {
  const { opening } = plan;
  const inspiring = plan.references.filter((r) => partOf(plan, r) === "inspiration").length;
  if (!opening) {
    if (!inspiring) return null;
    return {
      said:
        inspiring > 1
          ? "La vidéo s’inspire de ces images, sans partir de l’une d’elles."
          : "La vidéo s’inspire de cette image, sans partir d’elle.",
      bring: null,
    };
  }
  const behind = opening.left_out;
  if (!opening.alone)
    return {
      said: "La vidéo commence par cette image ; les autres références peuvent l’en éloigner.",
      bring: brought
        ? { label: "Ne garder que l’image", value: false }
        : behind.length
          ? { label: `Envoyer aussi les références : ${behind.join(", ")}`, value: true }
          : null,
    };
  const ends = opening.last_asset_id ? " et finit sur la seconde" : "";
  return {
    said: behind.length
      ? `La vidéo part exactement de cette image${ends}, où ${behind.join(", ")} ${behind.length > 1 ? "sont" : "est"} déjà : aucune autre référence ne part.`
      : `La vidéo part exactement de cette image${ends}.`,
    bring: behind.length ? { label: "Envoyer aussi les références", value: true } : null,
  };
}

/** A request for a new video that starts from its image, sent alone. */
export function startsFromItsImage(
  spec: Pick<GenerationSpec, "media" | "operator" | "references"> | null | undefined,
): boolean {
  const refs = spec?.references ?? [];
  return (
    spec?.media === "video" &&
    spec.operator === "generate" &&
    refs.length > 0 &&
    refs.every((r) => r.item.role === "keyframe")
  );
}
