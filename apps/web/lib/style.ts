/**
 * The art direction of a universe (L2-06): its official style images, in order (the first one
 * follows every new Lab image), its written guide, and what the bar of a style exploration
 * says. Pure, so unit-tested.
 */
import { MAX_STYLE_IMAGES, type StyleImage } from "./start";

/** The official style images of `universes.style`. */
export function styleImages(style: Record<string, unknown> | undefined): StyleImage[] {
  const anchors = Array.isArray(style?.anchors) ? (style.anchors as Partial<StyleImage>[]) : [];
  return anchors.flatMap((a) =>
    a.asset_id
      ? [
          {
            asset_id: a.asset_id,
            sha256: a.sha256 ?? "",
            width: a.width ?? null,
            height: a.height ?? null,
          },
        ]
      : [],
  );
}

export function styleGuideOf(style: Record<string, unknown> | undefined): string {
  return typeof style?.guide === "string" ? style.guide : "";
}

/** The frame of the universe's episodes (« 9:16 »): a style is judged in the frame it will
 * have. Wide when the universe does not say. */
export function universeFrame(style: Record<string, unknown> | undefined) {
  const [width, height] = String(style?.format ?? "")
    .split(":")
    .map(Number);
  return width && height ? { width, height } : { width: 16, height: 9 };
}

const same = (a: StyleImage, b: StyleImage) => a.asset_id === b.asset_id;

export function withStyleImage(images: readonly StyleImage[], image: StyleImage): StyleImage[] {
  return images.some((i) => same(i, image)) || images.length >= MAX_STYLE_IMAGES
    ? [...images]
    : [...images, image];
}

export function withoutStyleImage(images: readonly StyleImage[], image: StyleImage): StyleImage[] {
  return images.filter((i) => !same(i, image));
}

/** Put first: the image every new Lab image follows. */
export function leadStyleImage(images: readonly StyleImage[], image: StyleImage): StyleImage[] {
  return [image, ...withoutStyleImage(images, image)];
}

/** The official images the choice would leave out. */
export function replacedImages(
  current: readonly StyleImage[],
  chosen: readonly StyleImage[],
): StyleImage[] {
  return current.filter((c) => !chosen.some((i) => same(i, c)));
}

/** The bar of a style exploration: what is done, what remains. */
export function styleFacts({
  images,
  coming,
  official,
  chosen,
}: {
  images: number;
  coming: number;
  /** The image on the stage is already an official one. */
  official: boolean;
  /** Images that « Adopter » would take. */
  chosen: number;
}): { done: string; left: string } {
  if (images === 0) {
    return coming > 0
      ? {
          done: `${coming} style${coming > 1 ? "s" : ""} en cours`,
          left: "Les images arrivent ici, une par style.",
        }
      : {
          done: "Aucun style dessiné",
          left: "Demandez des styles à Claude, ou décrivez le vôtre dans le prompt.",
        };
  }
  const done = `${images} image${images > 1 ? "s" : ""} dessinée${images > 1 ? "s" : ""}`;
  if (official && chosen < 2) {
    return { done, left: "Cette image est le style officiel de votre univers." };
  }
  return {
    done,
    left:
      chosen > 1
        ? `${chosen} images choisies : elles deviendront ensemble le style de l’univers.`
        : "Adoptez l’image affichée, ou choisissez-en jusqu’à trois avec Ctrl ou ⌘.",
  };
}
