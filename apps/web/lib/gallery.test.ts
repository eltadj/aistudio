import { describe, expect, it } from "vitest";
import {
  EMPTY_GALLERY,
  type GalleryFilters,
  costLabel,
  dateLabel,
  galleryLabel,
  galleryQuery,
  galleryToSearch,
  isGalleryFiltered,
  parseCost,
  parseGallery,
  savedFilters,
  selectedOutputs,
  toSaved,
} from "./gallery";

const parse = (search: string) => parseGallery(new URLSearchParams(search));
const MIRA = "a1111111-1111-4111-8111-111111111111";
const FULL: GalleryFilters = {
  entity: [MIRA],
  media: "image",
  state: "kept",
  model: ["fal.one"],
  use: "reference",
  cost_min: 0.05,
  cost_max: 1,
  period: null,
  since: "2026-12-01",
  until: "2026-12-05",
  q: "pluie",
};

describe("the gallery's filters (L2-11)", () => {
  it("live in the URL, defaults left out", () => {
    expect(galleryToSearch(EMPTY_GALLERY)).toBe("");
    expect(parse("")).toEqual(EMPTY_GALLERY);
    expect(isGalleryFiltered(EMPTY_GALLERY)).toBe(false);
    expect(parse(galleryToSearch(FULL).slice(1))).toEqual(FULL);
    expect(galleryToSearch(EMPTY_GALLERY, MIRA)).toBe(`?like=${MIRA}`);
  });

  it("drop what the URL says wrong", () => {
    expect(
      parse(
        "entity=nope&media=gif&state=x&use=y&cost_min=-1&cost_max=abc&since=2026-13-40&period=z",
      ),
    ).toEqual(EMPTY_GALLERY);
  });

  it("are asked in the person's days: the last one is included, a period starts at midnight", () => {
    const now = new Date(2026, 11, 22, 15, 30);
    const dated = galleryQuery(FULL, now);
    expect(dated.since).toBe(new Date(2026, 11, 1).toISOString());
    expect(dated.until).toBe(new Date(2026, 11, 6).toISOString());
    expect(dated).toMatchObject({ entity_id: [MIRA], state: ["kept"], cost_min: 0.05, q: "pluie" });
    const week = galleryQuery({ ...EMPTY_GALLERY, period: "week" }, now);
    expect(week).toEqual({ since: new Date(2026, 11, 15).toISOString() });
    // « Tout » leaves the rejected ones out, which the server does by itself.
    expect(galleryQuery(EMPTY_GALLERY, now)).toEqual({});
  });

  it("are kept under a name and come back as they were", () => {
    const stored = toSaved(FULL);
    expect(stored).toMatchObject({ media: ["image"], entity: [MIRA] });
    expect(savedFilters({ filters: stored } as Parameters<typeof savedFilters>[0])).toEqual(FULL);
  });

  it("say cost and date in words", () => {
    expect(costLabel(EMPTY_GALLERY)).toBeNull();
    expect(costLabel({ cost_min: 0.05, cost_max: null })).toMatch(/^0,05\s\$ et plus$/);
    expect(costLabel({ cost_min: null, cost_max: 1 })).toMatch(/^jusqu’à 1,00\s\$$/);
    expect(dateLabel({ period: "week", since: null, until: null })).toBe("7 derniers jours");
    expect(dateLabel(FULL)).toBe("du 1 déc. au 5 déc.");
    expect(dateLabel(EMPTY_GALLERY)).toBeNull();
    expect(parseCost("0,5")).toBe(0.5);
    expect(parseCost("")).toBeNull();
    expect(parseCost("beaucoup")).toBeNull();
  });
});

describe("an output of the gallery", () => {
  it("is named by where it was made and what was asked", () => {
    expect(galleryLabel({ exploration_title: "Mira", prompt: "sous la pluie" })).toBe(
      "Mira · sous la pluie",
    );
    expect(galleryLabel({ exploration_title: null, prompt: " " })).toBe("Sans titre");
  });

  it("is what grouped actions apply to, whatever else Claude is shown", () => {
    const item = { label: "", thumbUrl: null, ratio: null };
    expect(
      selectedOutputs([
        { ...item, kind: "output", id: "o1" },
        { ...item, kind: "entity", id: "e1" },
      ]),
    ).toEqual(["o1"]);
  });
});
