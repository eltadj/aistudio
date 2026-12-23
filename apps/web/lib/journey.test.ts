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
  parseCompare,
  parseStep,
  phaseIndex,
  phaseLabel,
  profileRows,
  railEntry,
  refuseTag,
  removeTag,
  sheetProgress,
  sheetRequest,
  sheetBoard,
  unkeptRequest,
  awaitsAnswer,
  cellImages,
  withReferences,
  outputIssues,
  isOldSheet,
  datedCells,
  journeyPhases,
  journeyRail,
  nextEntry,
  slugify,
  splitList,
  tickedTotal,
  toggleCompare,
  withCompare,
  withStep,
} from "./journey";
import { isJourneyKind, journeyWords, profileFields } from "./journey-words";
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
    composition: null,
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
      "Description",
      "Fiche",
      "Images",
      "Comparer",
      "Images",
      "Étiquettes",
      "Références",
      "Voix",
      "Carte d’identité",
      "Entrée au canon",
    ]);
  });

  it("finds the entry of a step", () => {
    expect(railEntry(1).key).toBe("describe");
    expect(railEntry(6).key).toBe("compare");
    expect(railEntry(9).key).toBe("tags");
    expect(railEntry(14).key).toBe("canon");
  });

  it("gives a place its own rail, without a voice, and always says what comes next (ST-20)", () => {
    expect(isJourneyKind("location") && isJourneyKind("character")).toBe(true);
    expect(isJourneyKind("free")).toBe(false);
    expect(journeyRail("location").map((e) => e.label)).toEqual([
      "Description",
      "Fiche",
      "Images",
      "Comparer",
      "Perspectives",
      "Étiquettes",
      "Références",
      "Carte d’identité",
      "Entrée au canon",
    ]);
    // A step a place does not have shows the one before it.
    expect(railEntry(11, "location").key).toBe("references");
    expect(nextEntry(10, "location")?.key).toBe("capsule");
    expect(nextEntry(10, "character")?.key).toBe("voice");
    expect(nextEntry(6)?.key).toBe("sheet");
    expect(nextEntry(14, "location")).toBeNull();
    expect(profileFields("location").core.map((f) => f.key)).toContain("architecture");
    expect(profileFields("character").core.map((f) => f.key)).toContain("face");
  });

  it("speaks of a prop with its own words, square images and no personality (L2-01)", () => {
    const words = journeyWords("prop");
    expect(isJourneyKind("prop")).toBe(true);
    expect(words.the).toBe("l’accessoire");
    expect(words.frame).toEqual({ width: 1, height: 1 });
    expect([words.voice, words.personality, words.directions]).toEqual([false, false, false]);
    expect(profileFields("prop").core.map((f) => f.key)).toEqual([
      "shape",
      "materials",
      "size",
      "signature",
      "function",
    ]);
    // Any other kind of exploration speaks as a character does, and is no journey.
    expect(journeyWords("free").the).toBe("le personnage");
  });

  it("groups the steps in phases a person reads, four for a place (ST-21)", () => {
    expect(journeyPhases("character").map((p) => p.label)).toEqual([
      "Idée",
      "Concepts",
      "Planche",
      "Voix",
      "Canon",
    ]);
    expect(journeyPhases("prop").map((p) => p.label)).toEqual([
      "Idée",
      "Concepts",
      "Planche",
      "Canon",
    ]);
    expect(journeyPhases("location").map((p) => p.label)).toEqual([
      "Idée",
      "Directions",
      "Perspectives",
      "Canon",
    ]);
    // Every rail entry is in exactly one phase, in order.
    for (const kind of ["character", "location", "prop"])
      expect(journeyPhases(kind).flatMap((p) => p.entries)).toEqual(journeyRail(kind));
    expect(phaseIndex(6)).toBe(1);
    expect(phaseIndex(12, "location")).toBe(3);
    expect(phaseLabel(8)).toBe("Planche · étape 3 sur 5");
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
  const cell = (key: string, label: string, yaw: number) => ({
    key,
    label,
    attrs: { ...ATTRS, view_yaw: yaw, preset: `views.${key}` },
  });
  const one = (
    id: string,
    at: string,
    key: string,
    label: string,
    yaw: number,
    status: Generation["status"],
    outputs: GenerationOutput[] = [],
    sheetId = "s1",
  ) =>
    generation({
      id,
      created_at: at,
      status,
      n_outputs: 1,
      outputs,
      sheet: {
        sheet_id: sheetId,
        set: "views",
        label: "Vues",
        cells: [cell(key, label, yaw)],
        rank: 0,
      },
    });
  const order = [
    {
      set: "views",
      label: "Vues",
      media: "image" as const,
      free: null,
      estimated_usd: null,
      cells: [cell("front", "Face", 0), cell("back", "Dos", 180)],
    },
  ];
  const front1 = output({ id: "front-1", generation_id: "g-front-1" });
  const front2 = output({ id: "front-2", generation_id: "g-front-2" });
  const back = output({ id: "back-1", generation_id: "g-back" });
  const feed = [
    one("g-back", "2026-12-19T10:00:01Z", "back", "Dos", 180, "completed", [back]),
    one("g-front-1", "2026-12-19T10:00:00Z", "front", "Face", 0, "completed", [front1]),
    one("g-front-2", "2026-12-19T11:00:00Z", "front", "Face", 0, "completed", [front2], "s2"),
    generation({ id: "free" }),
  ];

  it("tells the images made from another concept than the one chosen now (ST-21)", () => {
    const from = (g: Generation, concept: string | null) => ({
      ...g,
      sheet: { ...g.sheet!, concept_asset_id: concept },
    });
    const board = sheetBoard([from(feed[0]!, "old"), from(feed[2]!, "new")], [], order);
    expect(datedCells(board.sets, "new").map((c) => c.key)).toEqual(["back"]);
    expect(datedCells(board.sets, null)).toEqual([]);
    // Sheets made before the concept was recorded say nothing.
    expect(datedCells(sheetBoard(feed, [], order).sets, "new")).toEqual([]);
  });

  it("gathers the images made for each cell, newest first, in the presets' order", () => {
    const board = sheetBoard(feed, [], order);
    expect(board.latestSheetId).toBe("s2");
    expect(board.running).toBe(false);
    const [views] = board.sets;
    expect(views!.cells.map((c) => [c.key, c.output?.id, c.versions.length, c.chosen])).toEqual([
      ["front", "front-2", 2, false],
      ["back", "back-1", 1, false],
    ]);
    expect(sheetProgress(board.sets)).toEqual({ done: 2, total: 2 });
    expect(unkeptRequest(board.sets)).toEqual([
      { set: "views", extra: [], only: ["front", "back"] },
    ]);
  });

  it("shows the image a person kept, even another one, and relaunches only the others", () => {
    const spare = output({ id: "spare", generation_id: "free" });
    const withSpare = [...feed.slice(0, 3), generation({ id: "free", outputs: [spare] })];
    const choices = [
      { set: "views", cell: "front", output_id: "front-1", chosen_by: "a", chosen_at: "" },
      { set: "views", cell: "back", output_id: "spare", chosen_by: "a", chosen_at: "" },
    ];
    const board = sheetBoard(withSpare, choices, order);
    expect(board.sets[0]!.cells.map((c) => [c.output?.id, c.chosen])).toEqual([
      ["front-1", true],
      ["spare", true],
    ]);
    expect(unkeptRequest(board.sets)).toEqual([]);
  });

  it("marks the cells whose image is a reference: approved over candidate, retired ignored", () => {
    const a = (id: string) => ({ id }) as GenerationOutput["asset"];
    const f = output({ id: "front-2", generation_id: "g-front-2", asset: a("A-front") });
    const b = output({ id: "back-1", generation_id: "g-back", asset: a("A-back") });
    const board = sheetBoard(
      [
        one("g-back", "2026-12-19T10:00:01Z", "back", "Dos", 180, "completed", [b]),
        one("g-front-2", "2026-12-19T11:00:00Z", "front", "Face", 0, "completed", [f]),
      ],
      [],
      order,
    );
    const marked = withReferences(board, [
      { status: "candidate", asset: { id: "A-front" } },
      { status: "approved", asset: { id: "A-front" } },
      { status: "retired", asset: { id: "A-back" } },
    ]);
    expect(marked.sets[0]!.cells.map((c) => [c.key, c.reference])).toEqual([
      ["front", "approved"],
      ["back", null],
    ]);
    expect(
      withReferences(board, [{ status: "candidate", asset: { id: "A-back" } }]).sets[0]!.cells[1]!
        .reference,
    ).toBe("candidate");
  });

  it("offers a version made after the choice, until it is answered (ST-25)", () => {
    const at = (id: string, created_at: string) =>
      output({ id, generation_id: `g-${id}`, created_at });
    const old = at("front-1", "2026-12-19T10:00:05.123456Z");
    const redone = at("front-2", "2026-12-19T11:00:05Z");
    const feeds = [
      one("g-front-1", "2026-12-19T10:00:00Z", "front", "Face", 0, "completed", [old]),
      one("g-front-2", "2026-12-19T11:00:00Z", "front", "Face", 0, "completed", [redone], "s2"),
    ];
    const front = (output_id: string, chosen_at: string, extra: Generation[] = []) =>
      withReferences(
        sheetBoard(
          [...feeds, ...extra],
          [{ set: "views", cell: "front", output_id, chosen_by: "a", chosen_at }],
          order,
        ),
        null, // no character: the image kept is the validated one
      ).sets[0]!.cells[0]!;
    const remade = front("front-1", "2026-12-19T10:30:00Z");
    expect([remade.output?.id, remade.fresh?.id]).toEqual(["front-1", "front-2"]);
    expect([remade.reference, awaitsAnswer(remade)]).toEqual(["approved", true]);
    // « Garder l’ancienne » dates the choice again; « Valider la nouvelle » takes it.
    const former = front("front-1", "2026-12-19T11:30:00Z");
    expect([former.fresh, awaitsAnswer(former)]).toEqual([null, false]);
    expect(front("front-2", "2026-12-19T11:30:00Z").fresh).toBeNull();
    // A « Refaire » that failed is said on the image it leaves in place, until answered.
    const failed = one("g-front-3", "2026-12-19T12:00:00Z", "front", "Face", 0, "failed");
    expect(front("front-2", "2026-12-19T11:30:00Z", [failed]).missed).toBe(true);
    expect(front("front-2", "2026-12-19T12:30:00Z", [failed]).missed).toBe(false);
    // Every image the cell can show: another one of the exploration comes first.
    expect(cellImages(remade).map((o) => o.id)).toEqual(["front-2", "front-1"]);
    const spare = output({ id: "spare" });
    expect(cellImages({ ...remade, output: spare }).map((o) => o.id)).toEqual([
      "spare",
      "front-2",
      "front-1",
    ]);
    // An image approved among the references is not made again with « les non validées ».
    const set = { set: "views", label: "Vues", cells: [{ ...remade, chosen: false }] };
    expect(unkeptRequest([set])).toEqual([]);
  });

  it("keeps the image while a cell regenerates and marks failures", () => {
    const again = one("g-front-3", "2026-12-19T12:00:00Z", "front", "Face", 0, "running");
    const board = sheetBoard([again, ...feed], [], order);
    const front = board.sets[0]!.cells[0]!;
    expect([front.state, front.output?.id]).toEqual(["running", "front-2"]);
    expect(board.running).toBe(true);
    const failed = one("g-back-2", "2026-12-19T12:00:00Z", "back", "Dos", 180, "failed");
    expect(sheetBoard([failed], [], order).sets[0]!.cells[0]!.state).toBe("failed");
  });

  it("warns about a suspicious image and lists old sheets apart until kept", () => {
    const grid = output({
      id: "grid",
      composition: { columns: 3, rows: 2, suspect: "grid", duplicate_of: "back-1" },
    });
    expect(outputIssues(grid, null)).toEqual(["grid", "duplicate"]);
    const old = generation({
      id: "g-old",
      status: "completed",
      n_outputs: 2,
      outputs: [output({ id: "old-0", index: 0 }), output({ id: "old-1", index: 1 })],
      sheet: {
        sheet_id: "s0",
        set: "views",
        label: "Vues",
        cells: [cell("front", "Face", 0), cell("back", "Dos", 180)],
        rank: 0,
      },
    });
    expect(isOldSheet(old)).toBe(true);
    const board = sheetBoard([old], [], order);
    expect(board.sets).toEqual([]);
    expect(board.old.map((o) => [o.output.id, o.label])).toEqual([
      ["old-0", "Face"],
      ["old-1", "Dos"],
    ]);
    const kept = sheetBoard(
      [old],
      [{ set: "views", cell: "front", output_id: "old-0", chosen_by: "a", chosen_at: "" }],
      order,
    );
    expect(kept.old.map((o) => o.output.id)).toEqual(["old-1"]);
    expect(kept.sets[0]!.cells.map((c) => [c.key, c.output?.id, c.issues])).toEqual([
      ["front", "old-0", []],
    ]);
  });

  it("builds the request and the total of the sets ticked", () => {
    expect(sheetRequest(["views", "expressions"], { expressions: ["malicieux"] })).toEqual([
      { set: "views", extra: [], only: [] },
      { set: "expressions", extra: ["malicieux"], only: [] },
    ]);
    const priced = [
      {
        set: "views",
        label: "Vues",
        cells: [],
        media: "image" as const,
        free: null,
        estimated_usd: 0.24,
      },
      {
        set: "poses",
        label: "Poses",
        cells: [],
        media: "image" as const,
        free: "pose",
        estimated_usd: 0.2,
      },
    ];
    expect(tickedTotal(priced, ["views", "poses"])).toBeCloseTo(0.44);
    expect(tickedTotal(priced, [])).toBe(0);
  });
});

describe("edit spec", () => {
  it("keeps the parent's prompt and references and the parameters an edit takes", () => {
    const parent = {
      ir_version: "1",
      media: "image" as const,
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
      backend_id: "fake.other",
      params: [
        { name: "size", operators: ["generate"] },
        { name: "seed", operators: null },
      ],
      limits: { max_outputs: 4 },
    } as unknown as Model;
    expect(editSpec(parent, model, "asset-1", "  oreilles plus pointues ")).toMatchObject({
      operator: "edit",
      backend_id: "fake.other",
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
