import { describe, expect, it } from "vitest";
import {
  COMPARE_MAX,
  JOURNEY_RAIL,
  acceptTag,
  addTag,
  attrMismatches,
  canCompare,
  cleanHex,
  cleanTag,
  commonAttr,
  commonTags,
  compactFields,
  editSpec,
  latestSheetId,
  parseCompare,
  parseStep,
  profileRows,
  railEntry,
  refuseTag,
  removeTag,
  sheetProgress,
  sheetRequest,
  sheetRunning,
  sheetSets,
  slugify,
  splitList,
  stepLabel,
  tickedTotal,
  toggleCompare,
  withCompare,
  withStep,
} from "./journey";
import type { Generation, GenerationOutput, GenerationSpec, Model } from "./lab";

const ATTRS = {
  ir_version: "1",
  view_yaw: null,
  expression: null,
  pose: null,
  framing: null,
  lighting: null,
  preset: null,
} as GenerationOutput["attrs"];

function output(over: Partial<GenerationOutput> = {}): GenerationOutput {
  return {
    id: "o1",
    generation_id: "g1",
    index: 0,
    asset: {} as GenerationOutput["asset"],
    state: "new",
    rating: null,
    tags: [],
    suggested_tags: [],
    attrs: ATTRS,
    detected_attrs: null,
    note: null,
    created_at: "2026-12-19T10:00:00Z",
    ...over,
  };
}

function generation(over: Partial<Generation> = {}): Generation {
  return {
    id: "g1",
    status: "completed",
    created_at: "2026-12-19T10:00:00Z",
    outputs: [],
    n_outputs: 1,
    sheet: null,
    ...over,
  } as Generation;
}

describe("step rail", () => {
  it("covers the fourteen steps once, in order", () => {
    const covered = JOURNEY_RAIL.flatMap((e) =>
      Array.from({ length: e.last - e.step + 1 }, (_, i) => e.step + i),
    );
    expect(covered).toEqual(Array.from({ length: 13 }, (_, i) => i + 2));
    expect(JOURNEY_RAIL.filter((e) => e.available).map((e) => e.label)).toEqual([
      "Décrire",
      "Structurer",
      "Concepts",
      "Comparer",
      "Planche",
      "Tags",
      "Références",
      "Voix",
      "Capsule",
      "Canon",
    ]);
  });

  it("finds the entry of a step", () => {
    expect(railEntry(1).key).toBe("describe");
    expect(railEntry(6).key).toBe("compare");
    expect(railEntry(9).key).toBe("tags");
    expect(railEntry(14).key).toBe("canon");
  });

  it("reads the step from the URL, else the recorded one, else Décrire", () => {
    expect(parseStep(new URLSearchParams("step=7"), 3)).toBe(7);
    expect(parseStep(new URLSearchParams("step=15"), 3)).toBe(3);
    expect(parseStep(new URLSearchParams("step=abc"), null)).toBe(2);
    expect(parseStep(new URLSearchParams("step="), 8)).toBe(8);
    expect(parseStep(new URLSearchParams(""), undefined)).toBe(2);
  });

  it("writes the step into the query, keeping the rest", () => {
    expect(withStep("state=kept&output=o1", 5)).toBe("?state=kept&output=o1&step=5");
    expect(withStep("step=4&output=o1", 7, ["output"])).toBe("?step=7");
    expect(stepLabel(7)).toBe("étape 7/14");
  });
});

describe("comparison", () => {
  it("reads and writes the picked outputs", () => {
    expect(parseCompare(new URLSearchParams("compare=a,b,a,,c,d,e"))).toEqual(["a", "b", "c", "d"]);
    expect(withCompare("step=5", ["a", "b"])).toBe("?step=5&compare=a%2Cb");
    expect(withCompare("step=5&compare=a", [])).toBe("?step=5");
  });

  it("toggles up to four outputs", () => {
    let ids: string[] = [];
    for (const id of ["a", "b", "c", "d", "e"]) ids = toggleCompare(ids, id);
    expect(ids).toEqual(["a", "b", "c", "d"]);
    expect(ids).toHaveLength(COMPARE_MAX);
    expect(toggleCompare(ids, "b")).toEqual(["a", "c", "d"]);
    expect(canCompare(["a"])).toBe(false);
    expect(canCompare(["a", "b"])).toBe(true);
  });
});

describe("tags", () => {
  it("cleans what was typed", () => {
    expect(cleanTag("  #pull moutarde ")).toBe("pull-moutarde");
    expect(cleanTag("##")).toBeNull();
    expect(cleanTag("")).toBeNull();
  });

  it("accepts and refuses suggestions, whatever the case", () => {
    const o = output({ tags: ["nuit"], suggested_tags: ["Nuit", "souriant"] });
    expect(acceptTag(o, "souriant")).toEqual({
      tags: ["nuit", "souriant"],
      suggested_tags: ["Nuit"],
    });
    expect(acceptTag(o, "Nuit")).toEqual({ tags: ["nuit"], suggested_tags: ["souriant"] });
    expect(refuseTag(o, "SOURIANT")).toEqual({ suggested_tags: ["Nuit"] });
    expect(addTag(["a"], "A")).toEqual(["a"]);
    expect(removeTag(["a", "b"], "B")).toEqual(["a"]);
  });

  it("finds what a selection shares", () => {
    const a = output({
      tags: ["nuit", "dos"],
      attrs: { ...ATTRS, view_yaw: 180, framing: "wide" },
    });
    const b = output({ tags: ["Nuit"], attrs: { ...ATTRS, view_yaw: 90, framing: "wide" } });
    expect(commonTags([a, b])).toEqual(["nuit"]);
    expect(commonTags([])).toEqual([]);
    expect(commonAttr([a, b], "framing")).toBe("wide");
    expect(commonAttr([a, b], "view_yaw")).toBeUndefined();
  });

  it("flags what the archivist saw differently", () => {
    const o = output({
      attrs: { ...ATTRS, view_yaw: 45, expression: "joy" },
      detected_attrs: { ...ATTRS, view_yaw: 90, expression: "joy", pose: "sit" },
    });
    expect(attrMismatches(o)).toEqual(["view_yaw"]);
    expect(attrMismatches(output())).toEqual([]);
  });
});

describe("sheet", () => {
  const cells = [
    { key: "front", label: "Face", attrs: { ...ATTRS, view_yaw: 0 } },
    { key: "back", label: "Dos", attrs: { ...ATTRS, view_yaw: 180 } },
  ];
  const views = generation({
    id: "g-views",
    created_at: "2026-12-19T10:00:00Z",
    status: "completed",
    n_outputs: 2,
    outputs: [output({ id: "front", index: 0 }), output({ id: "back", index: 1 })],
    sheet: { sheet_id: "s1", set: "views", label: "Vues", cells },
  });
  const poses = generation({
    id: "g-poses",
    created_at: "2026-12-19T10:00:01Z",
    status: "queued",
    n_outputs: 2,
    sheet: { sheet_id: "s1", set: "poses", label: "Poses", cells },
  });

  it("finds the latest sheet and orders its sets as launched", () => {
    const feed = [generation({ id: "free" }), poses, views];
    expect(latestSheetId(feed)).toBe("s1");
    expect(latestSheetId([generation()])).toBeNull();
    const sets = sheetSets(feed, "s1");
    expect(sets.map((s) => s.set)).toEqual(["views", "poses"]);
    expect(sets[0]!.cells.map((c) => [c.label, c.state, c.output?.id])).toEqual([
      ["Face", "done", "front"],
      ["Dos", "done", "back"],
    ]);
    expect(sets[1]!.cells.map((c) => c.state)).toEqual(["waiting", "waiting"]);
    expect(sheetProgress(sets)).toEqual({ done: 2, total: 4 });
    expect(sheetRunning(sets)).toBe(true);
  });

  it("marks the cells of a cancelled or failed set", () => {
    const cancelled = sheetSets([{ ...poses, status: "cancelled" }], "s1");
    expect(cancelled[0]!.cells[0]!.state).toBe("cancelled");
    const failed = sheetSets([{ ...poses, status: "failed" }], "s1");
    expect(failed[0]!.cells[0]!.state).toBe("failed");
    expect(sheetRunning(failed)).toBe(false);
  });

  it("builds the request and the total of the sets ticked", () => {
    expect(sheetRequest(["views", "expressions"], { expressions: ["malicieux"] })).toEqual([
      { set: "views", extra: [], only: [] },
      { set: "expressions", extra: ["malicieux"], only: [] },
    ]);
    const priced = [
      { set: "views", label: "Vues", cells: [], free: null, estimated_usd: 0.24 },
      { set: "poses", label: "Poses", cells: [], free: "pose", estimated_usd: 0.2 },
    ];
    expect(tickedTotal(priced, ["views", "poses"])).toBeCloseTo(0.44);
    expect(tickedTotal(priced, [])).toBe(0);
  });
});

describe("edit spec", () => {
  it("keeps the parent's prompt and references and the parameters an edit takes", () => {
    const parent = {
      ir_version: "1",
      media: "image",
      operator: "generate",
      backend_id: "fake.image",
      prompt: "Arthur",
      references: [],
      params: { size: "832x1216", seed: 3 },
      n_outputs: 4,
      instruction: "",
      source_asset_id: null,
      planner_version: "p1",
    } as Omit<GenerationSpec, "region">;
    const model = {
      params: [
        { name: "size", operators: ["generate"] },
        { name: "seed", operators: null },
      ],
      limits: { max_outputs: 4 },
    } as unknown as Model;
    expect(editSpec(parent, model, "asset-1", "  oreilles plus pointues ")).toMatchObject({
      operator: "edit",
      params: { seed: 3 },
      n_outputs: 1,
      source_asset_id: "asset-1",
      instruction: "oreilles plus pointues",
      region: null,
      prompt: "Arthur",
    });
  });
});

describe("profile", () => {
  it("lists the known rows first, then the others", () => {
    const rows = profileRows({ hat: "béret", face: "rond" }, [
      { key: "silhouette", label: "Silhouette" },
      { key: "face", label: "Visage" },
    ]);
    expect(rows).toEqual([
      { key: "silhouette", label: "Silhouette", value: "" },
      { key: "face", label: "Visage", value: "rond" },
      { key: "hat", label: "hat", value: "béret" },
    ]);
    expect(compactFields({ a: " x ", b: "  " })).toEqual({ a: "x" });
  });

  it("derives the slug from the name", () => {
    expect(slugify("Arthur Penn")).toBe("arthur-penn");
    expect(slugify("  Élodie d’Aubigné! ")).toBe("elodie-d-aubigne");
    expect(slugify("???")).toBeNull();
  });

  it("reads colours and lists as typed", () => {
    expect(cleanHex("c9a227")).toBe("#C9A227");
    expect(cleanHex("#3b4a5a")).toBe("#3B4A5A");
    expect(cleanHex("moutarde")).toBeNull();
    expect(splitList("jamais de lunettes, pas de chapeau\nni gants")).toEqual([
      "jamais de lunettes",
      "pas de chapeau",
      "ni gants",
    ]);
  });
});
