import { describe, expect, it } from "vitest";
import {
  DEFAULT_FILTERS,
  capsuleLine,
  filtersToSearch,
  isFiltered,
  kindTabs,
  libraryQuery,
  parseFilters,
  thumbnailRatio,
  toggle,
  libraryView,
} from "./library";

const parse = (search: string) => parseFilters(new URLSearchParams(search));

describe("library views", () => {
  it("say the five lifecycles in three words, and drafts are shown by default (ST-21)", () => {
    expect(DEFAULT_FILTERS.lifecycles).toContain("draft");
    expect(libraryView(DEFAULT_FILTERS)).toBe("all");
    expect(libraryView({ lifecycles: ["canonical", "approved"] })).toBe("canon");
    expect(libraryView({ lifecycles: ["draft", "candidate"] })).toBe("progress");
    expect(libraryView({ lifecycles: ["candidate"] })).toBeNull();
  });
});

describe("library filters in the URL", () => {
  it("leaves the defaults out", () => {
    expect(filtersToSearch(DEFAULT_FILTERS)).toBe("");
    expect(parse("")).toEqual(DEFAULT_FILTERS);
    expect(isFiltered(DEFAULT_FILTERS)).toBe(false);
  });

  it("round-trips kind, lifecycles, tags and text", () => {
    const filters = {
      kind: "character",
      lifecycles: ["draft" as const, "canonical" as const],
      tags: ["écharpe rouge", "nuit"],
      q: "mira",
    };
    const search = filtersToSearch(filters);
    expect(search).toBe(
      "?kind=character&lifecycle=draft&lifecycle=canonical&tag=%C3%A9charpe+rouge&tag=nuit&q=mira",
    );
    expect(parse(search)).toEqual(filters);
    expect(isFiltered(filters)).toBe(true);
    // The kind is a tab, not a filter to clear.
    expect(isFiltered({ ...DEFAULT_FILTERS, kind: "location" })).toBe(false);
  });

  it("keeps an empty lifecycle choice and drops unknown values", () => {
    const none = { ...DEFAULT_FILTERS, lifecycles: [] };
    expect(filtersToSearch(none)).toBe("?lifecycle=none");
    expect(parse("?lifecycle=none").lifecycles).toEqual([]);
    expect(parse("?kind=dragon&lifecycle=lost&lifecycle=approved")).toEqual({
      ...DEFAULT_FILTERS,
      lifecycles: ["approved"],
    });
  });

  it("asks the API for what is filtered", () => {
    expect(libraryQuery(DEFAULT_FILTERS)).toEqual({
      lifecycle: ["draft", "candidate", "approved", "canonical"],
    });
    expect(
      libraryQuery({ kind: "prop", lifecycles: ["canonical"], tags: ["nuit"], q: " sock " }),
    ).toEqual({ kind: ["prop"], lifecycle: ["canonical"], tag: ["nuit"], q: "sock" });
  });

  it("toggles a value in a list", () => {
    expect(toggle(["a", "b"], "a")).toEqual(["b"]);
    expect(toggle(["b"], "a")).toEqual(["b", "a"]);
  });
});

describe("library cards", () => {
  it("offers the main kinds, then the others some entity has", () => {
    const tabs = kindTabs({ kinds: { character: 2, creature: 1 }, lifecycles: {}, tags: [] });
    expect(tabs.map((t) => t.kind)).toEqual([
      "character",
      "location",
      "prop",
      "outfit",
      "voice",
      "creature",
    ]);
    expect(tabs[0]).toEqual({ kind: "character", count: 2 });
    expect(tabs[1]).toEqual({ kind: "location", count: 0 });
  });

  it("draws the main image at its ratio, 3:4 without one", () => {
    expect(thumbnailRatio({ thumbnail_width: 768, thumbnail_height: 1024 })).toBe(0.75);
    expect(thumbnailRatio({ thumbnail_width: 1920, thumbnail_height: 1080 })).toBeCloseTo(16 / 9);
    expect(thumbnailRatio({ thumbnail_width: null, thumbnail_height: null })).toBe(0.75);
  });

  it("says what backs the entity", () => {
    expect(capsuleLine({ references: 14, anchors: 2, candidates: 0 })).toBe(
      "14 réf. · 2 officielles",
    );
    expect(capsuleLine({ references: 1, anchors: 1, candidates: 3 })).toBe(
      "1 réf. · 1 officielle · 3 à valider",
    );
    expect(capsuleLine({ references: 0, anchors: 0, candidates: 0 })).toBe("Aucune référence");
  });
});
