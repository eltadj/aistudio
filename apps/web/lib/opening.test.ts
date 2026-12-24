import { describe, expect, it } from "vitest";
import type { GenerationSpec, PlannedReference, ReferencePlan } from "./lab";
import { openingWords, partOf, startsFromItsImage } from "./opening";

const ref = (id: string, over: { source?: string; entity?: object | null } = {}) =>
  ({
    reference: {
      source: over.source ?? "manual",
      item: { asset_id: id, media: "image", role: "style", entity: over.entity ?? null },
    },
  }) as unknown as PlannedReference;

const plan = (
  references: PlannedReference[],
  opening: Partial<NonNullable<ReferencePlan["opening"]>> | null,
) =>
  ({
    references,
    opening: opening && {
      first_asset_id: "a",
      last_asset_id: null,
      alone: true,
      left_out: [],
      ...opening,
    },
  }) as unknown as ReferencePlan;

const SHEET = ref("mira", { source: "auto", entity: { entity_id: "m" } });

describe("what an image is to a video", () => {
  it("is its start, its end, or an inspiration; the sheet of somebody is none of them", () => {
    const p = plan([ref("a"), ref("b"), ref("c"), SHEET], { last_asset_id: "b" });
    expect(p.references.map((r) => partOf(p, r))).toEqual(["start", "end", "inspiration", null]);
    expect(partOf(plan([], null), ref("style", { source: "auto" }))).toBeNull();
  });
});

describe("how a video starts, in words", () => {
  it("says nothing when no image was placed", () => {
    expect(openingWords(plan([SHEET], null), false)).toBeNull();
  });

  it("says that the image goes alone, and offers the references left behind", () => {
    expect(openingWords(plan([ref("a")], {}), false)).toEqual({
      said: "La vidéo part exactement de cette image.",
      bring: null,
    });
    const alone = openingWords(plan([ref("a")], { left_out: ["Mira"] }), false)!;
    expect(alone.said).toContain("où Mira est déjà");
    expect(alone.bring).toEqual({ label: "Envoyer aussi les références", value: true });
  });

  it("says that other references may pull it away, and how to go back", () => {
    const both = openingWords(plan([ref("a"), SHEET], { alone: false }), true)!;
    expect(both.said).toContain("peuvent l’en éloigner");
    expect(both.bring).toEqual({ label: "Ne garder que l’image", value: false });
    const beside = plan([ref("a"), ref("b")], { alone: false, left_out: ["Mira", "Gus"] });
    expect(openingWords(beside, false)!.bring!.label).toContain("Mira, Gus");
  });

  it("says when images only inspire it", () => {
    expect(openingWords(plan([ref("a"), SHEET], null), false)!.said).toContain("de cette image");
    expect(openingWords(plan([ref("a"), ref("b")], null), false)!.said).toContain("ces images");
  });
});

describe("a request that starts from its image", () => {
  const spec = (over: object, ...roles: string[]) =>
    ({
      media: "video",
      operator: "generate",
      references: roles.map((role) => ({ item: { role } })),
      ...over,
    }) as unknown as GenerationSpec;

  it("is a new video sent its key image alone", () => {
    expect(startsFromItsImage(spec({}, "keyframe"))).toBe(true);
    expect(startsFromItsImage(spec({}, "keyframe", "identity"))).toBe(false);
    expect(startsFromItsImage(spec({}))).toBe(false);
    expect(startsFromItsImage(spec({ media: "image" }, "keyframe"))).toBe(false);
    expect(startsFromItsImage(null)).toBe(false);
  });
});
