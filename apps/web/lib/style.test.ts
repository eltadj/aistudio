import { describe, expect, it } from "vitest";
import {
  leadStyleImage,
  replacedImages,
  styleFacts,
  styleGuideOf,
  styleImages,
  universeFrame,
  withStyleImage,
  withoutStyleImage,
} from "./style";

const image = (id: string) => ({ asset_id: id, sha256: id, width: 90, height: 160 });
const [a, b, c, d] = ["a", "b", "c", "d"].map(image) as [
  ReturnType<typeof image>,
  ReturnType<typeof image>,
  ReturnType<typeof image>,
  ReturnType<typeof image>,
];

describe("the universe's style", () => {
  it("reads the images, the guide and the frame, whatever is missing", () => {
    expect(styleImages(undefined)).toEqual([]);
    expect(styleImages({ anchors: [a, { sha256: "x" }] })).toEqual([a]);
    expect(styleGuideOf({ guide: "Encre." })).toBe("Encre.");
    expect(styleGuideOf({})).toBe("");
    expect(universeFrame({ format: "9:16" })).toEqual({ width: 9, height: 16 });
    expect(universeFrame({})).toEqual({ width: 16, height: 9 });
  });

  it("holds three images at most, once each, the first leading", () => {
    expect(withStyleImage([a], a)).toEqual([a]);
    expect(withStyleImage([a, b, c], d)).toEqual([a, b, c]);
    expect(leadStyleImage([a, b, c], c)).toEqual([c, a, b]);
    expect(withoutStyleImage([a, b], a)).toEqual([b]);
    expect(replacedImages([a, b], [b, c])).toEqual([a]);
  });

  it("says what is done and what remains", () => {
    const facts = { images: 0, coming: 0, official: false, chosen: 0 };
    expect(styleFacts(facts).done).toBe("Aucun style dessiné");
    expect(styleFacts({ ...facts, coming: 4 }).done).toBe("4 styles en cours");
    expect(styleFacts({ ...facts, images: 4, chosen: 1 }).left).toContain("Adoptez l’image");
    expect(styleFacts({ ...facts, images: 4, chosen: 2 }).left).toContain("2 images choisies");
    expect(styleFacts({ ...facts, images: 1, chosen: 1, official: true }).left).toContain(
      "style officiel",
    );
  });
});
