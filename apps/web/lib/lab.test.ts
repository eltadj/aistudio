import { describe, expect, it } from "vitest";
import {
  DEFAULT_EXPLORATION_FILTERS,
  type GenerationSpec,
  aspectRatio,
  type Model,
  type Param,
  explorationFiltersToSearch,
  filterStates,
  galleryParamsToSearch,
  generationCount,
  modelLabel,
  modelsOf,
  neighbourOutput,
  outputLabel,
  paramError,
  parseExplorationFilters,
  paramsRatio,
  parseGalleryParams,
  pendingOutputs,
  removeOverride,
  sizeRatio,
  specDraft,
  splitValues,
  uploadOverride,
  variationSpec,
  videoSummary,
  withoutReference,
} from "./lab";

function param(p: Partial<Param> & Pick<Param, "name" | "type">): Param {
  return {
    label: p.name,
    help: null,
    default: null,
    min: null,
    max: null,
    max_length: null,
    values: null,
    operators: null,
    value_labels: null,
    ...p,
  };
}

const SIZE = param({
  name: "size",
  type: "enum",
  values: ["1024x1024", "832x1216"],
  default: "832x1216",
  operators: ["generate"],
});
const OUTPUTS = param({ name: "n_outputs", type: "int", min: 1, max: 10, default: 4 });
const SEED = param({ name: "seed", type: "int", min: 0, max: 1000 });

const FAKE = {
  backend_id: "fake.image",
  kind: "image",
  model: null,
  fake: true,
  operators: ["generate", "variation"],
  params: [SIZE, OUTPUTS, SEED],
  limits: { max_outputs: 6 },
} as unknown as Model;
const MUSE = { ...FAKE, backend_id: "meta.muse-image-2", model: "muse-image-2", fake: false };

describe("exploration filters in the URL", () => {
  const parse = (s: string) => parseExplorationFilters(new URLSearchParams(s));

  it("leaves the defaults out and round-trips the rest", () => {
    expect(explorationFiltersToSearch(DEFAULT_EXPLORATION_FILTERS)).toBe("");
    expect(parse("")).toEqual(DEFAULT_EXPLORATION_FILTERS);
    const filters = { kind: "character" as const, archived: true };
    const search = explorationFiltersToSearch(filters);
    expect(search).toBe("?kind=character&status=archived");
    expect(parse(search.slice(1))).toEqual(filters);
  });

  it("ignores an unknown kind", () => {
    expect(parse("kind=spaceship").kind).toBeNull();
  });

  it("counts generations in French", () => {
    expect(generationCount(0)).toBe("Aucune génération");
    expect(generationCount(1)).toBe("1 génération");
    expect(generationCount(3)).toBe("3 générations");
  });
});

describe("models and parameters", () => {
  it("keeps the catalog's order for a medium and names fakes as such", () => {
    const video = { ...FAKE, backend_id: "fake.video", kind: "video" } as Model;
    expect(modelsOf([MUSE, video, FAKE], "image").map((m) => m.backend_id)).toEqual([
      "meta.muse-image-2",
      "fake.image",
    ]);
    expect(modelLabel(FAKE)).toBe("fake.image (test)");
    expect(modelLabel(MUSE)).toBe("muse-image-2");
  });

  it("refuses what the server would refuse", () => {
    expect(paramError(SIZE, "832x1216")).toBeNull();
    expect(paramError(SIZE, "512x512")).toBe("valeur hors de la liste");
    expect(paramError(OUTPUTS, 0)).toBe("au moins 1");
    expect(paramError(OUTPUTS, 11)).toBe("au plus 10");
    expect(paramError(OUTPUTS, 2.5)).toBe("un entier est attendu");
    expect(paramError(param({ name: "hd", type: "bool" }), "yes")).toBe("oui ou non");
    expect(paramError(param({ name: "note", type: "text", max_length: 3 }), "abcd")).toBe(
      "au plus 3 caractères",
    );
  });

  it("splits n_outputs from params, drops refused values and caps the outputs", () => {
    expect(splitValues(FAKE, "generate", { size: "1024x1024", n_outputs: 2, seed: 7 })).toEqual({
      params: { size: "1024x1024", seed: 7 },
      n_outputs: 2,
    });
    // A refused value is left out; n_outputs above the model's limit is capped.
    expect(splitValues(FAKE, "generate", { size: "512x512", n_outputs: 10 })).toEqual({
      params: {},
      n_outputs: 6,
    });
    // Defaults fill what the picker did not set.
    expect(splitValues(FAKE, "generate", {})).toEqual({
      params: { size: "832x1216" },
      n_outputs: 4,
    });
  });

  it("reads a size's ratio", () => {
    expect(sizeRatio("832x1216")).toBeCloseTo(832 / 1216);
    expect(sizeRatio("auto")).toBeNull();
  });

  it("reads the ratio of awaited outputs from an image size or a video ratio (L1-11)", () => {
    expect(aspectRatio("16:9")).toBeCloseTo(16 / 9);
    expect(aspectRatio("16x9")).toBeNull();
    expect(paramsRatio({ size: "1280x720" })).toBeCloseTo(16 / 9);
    expect(paramsRatio({ duration: 6, ratio: "9:16" })).toBeCloseTo(9 / 16);
    expect(paramsRatio({})).toBeNull();
    expect(videoSummary({ duration: 6, ratio: "9:16" })).toBe("6 s · 9:16");
    expect(videoSummary({ size: "1024x1024" })).toBeNull();
  });
});

describe("spec drafts", () => {
  const reference = {
    ir_version: "1",
    tag: "@Image1",
    source: "auto",
    scope: "entity",
    item: {
      ir_version: "1",
      asset_id: "a1",
      sha256: "s1",
      media: "image",
      role: "identity",
      label: "Mira",
      reason: "mention",
      entity: null,
    },
  } as unknown as GenerationSpec["references"][number];
  const plan = {
    prompt: "@Image1 under the rain",
    planner_version: "refs-1",
    references: [{ reference }],
  } as unknown as Parameters<typeof specDraft>[0]["plan"];

  it("launches the plan's text and references with the picker's values", () => {
    const spec = specDraft({ model: FAKE, plan, values: { size: "1024x1024", n_outputs: 4 } });
    expect(spec).toMatchObject({
      ir_version: "1",
      media: "image",
      operator: "generate",
      backend_id: "fake.image",
      prompt: "@Image1 under the rain",
      references: [reference],
      params: { size: "1024x1024" },
      n_outputs: 4,
      source_asset_id: null,
      planner_version: "refs-1",
    });
  });

  it("makes a variation of an output: same prompt and references, the output as source", () => {
    const parent = specDraft({ model: FAKE, plan, values: { n_outputs: 3, seed: 9 } });
    const variation = variationSpec(parent, FAKE, "out-asset");
    expect(variation).toMatchObject({
      operator: "variation",
      prompt: parent.prompt,
      references: parent.references,
      n_outputs: 3,
      source_asset_id: "out-asset",
      region: null,
      instruction: "",
    });
    // The size only applies to "generate" in the catalog: a variation keeps the source's.
    expect(variation.params).toEqual({ seed: 9 });
  });

  it("makes the variation with another model when one is in force, with the values given", () => {
    const parent = specDraft({ model: FAKE, plan, values: { n_outputs: 3, seed: 9 } });
    const variation = variationSpec(parent, MUSE, "out-asset", { seed: 4 });
    expect(variation).toMatchObject({
      backend_id: "meta.muse-image-2",
      params: { seed: 4 },
      n_outputs: 3,
    });
  });
});

describe("reference overrides", () => {
  const upload = uploadOverride({ id: "u1", sha256: "h1" }, "image", "moodboard.final.png");

  it("adds an import as a style reference named after the file", () => {
    expect(upload).toMatchObject({
      op: "add",
      item: {
        asset_id: "u1",
        sha256: "h1",
        media: "image",
        role: "style",
        label: "moodboard.final",
      },
    });
  });

  it("removing an import drops it; removing a planned reference asks the planner", () => {
    expect(withoutReference([upload], "u1")).toEqual([]);
    expect(withoutReference([upload], "a1")).toEqual([upload, removeOverride("a1")]);
  });
});

describe("gallery", () => {
  it("keeps the filter and the inspected output in the URL", () => {
    expect(galleryParamsToSearch("all", null)).toBe("");
    expect(galleryParamsToSearch("kept", "o1")).toBe("?state=kept&output=o1");
    expect(parseGalleryParams(new URLSearchParams("state=kept&output=o1"))).toEqual({
      filter: "kept",
      output: "o1",
    });
    expect(parseGalleryParams(new URLSearchParams("state=lost")).filter).toBe("all");
  });

  it("sends no state for 'all', so generations without outputs yet stay listed", () => {
    expect(filterStates("all")).toEqual([]);
    expect(filterStates("rejected")).toEqual(["rejected"]);
  });

  it("labels outputs and counts the places still waiting", () => {
    expect(outputLabel(1, 4)).toBe("Image 2/4");
    expect(outputLabel(0, 1, "video")).toBe("Vidéo 1/1");
    expect(pendingOutputs({ status: "running", n_outputs: 4, outputs: [{}, {}] as never })).toBe(2);
    expect(pendingOutputs({ status: "failed", n_outputs: 4, outputs: [] })).toBe(0);
  });

  it("moves to the next output, else the previous one", () => {
    expect(neighbourOutput(["a", "b", "c"], "b")).toBe("c");
    expect(neighbourOutput(["a", "b", "c"], "c")).toBe("b");
    expect(neighbourOutput(["a"], "a")).toBeNull();
    expect(neighbourOutput(["a"], "z")).toBeNull();
  });
});
