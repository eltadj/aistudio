import { describe, expect, it } from "vitest";
import {
  type ImageChoice,
  fitting,
  imageModelSummary,
  imageModels,
  mannerOf,
  mannerParams,
  modelInForce,
  samplePrice,
  valueLabel,
  versionValues,
} from "./image-model";
import type { Model, Param } from "./lab";

const param = (p: Partial<Param> & Pick<Param, "name">): Param => ({
  type: "enum",
  label: p.name,
  help: null,
  default: null,
  min: null,
  max: null,
  max_length: null,
  values: null,
  value_labels: null,
  operators: null,
  ...p,
});

const QUALITY = param({
  name: "quality",
  values: ["low", "high", "max"],
  value_labels: { low: "Basse", high: "Haute" },
  default: "high",
});
const RATIO = param({
  name: "ratio",
  values: ["3:4", "16:9"],
  default: "3:4",
  operators: ["generate"],
});
const RESOLUTION = param({
  name: "resolution",
  values: ["1K", "2K"],
  default: "1K",
  operators: ["generate"],
});
const SIZE = param({ name: "size", values: ["832x1216", "1280x720"], default: "832x1216" });
const COUNT = param({ name: "n_outputs", type: "int", min: 1, max: 4, default: 2 });

const model = (backend_id: string, params: Param[], over: Partial<Model> = {}): Model =>
  ({
    backend_id,
    kind: "image",
    label: `${backend_id} (fal)`,
    model: backend_id,
    fake: false,
    operators: ["generate", "edit", "variation"],
    params,
    limits: { max_outputs: 4 },
    ...over,
  }) as unknown as Model;

const NANO = model("nano", [RATIO, RESOLUTION, COUNT]);
const GPT = model("gpt", [QUALITY, RATIO, RESOLUTION, COUNT]);
const MUSE = model("muse", [SIZE, COUNT], { operators: ["generate"] });
const FILM = model("film", [], { kind: "video" });
const ALL = [NANO, FILM, GPT, MUSE];

const chosen = (backend_id: string | null, params: ImageChoice["params"] = {}): ImageChoice => ({
  backend_id,
  params,
});

describe("the model in force", () => {
  it("is the one chosen, else the first that can do it", () => {
    expect(imageModels(ALL)).toEqual([NANO, GPT, MUSE]);
    expect(modelInForce(imageModels(ALL), chosen("gpt"))).toBe(GPT);
    expect(modelInForce(imageModels(ALL), undefined)).toBe(NANO);
    // Chosen, but it edits nothing: another one does the edit.
    expect(modelInForce(imageModels(ALL, "edit"), chosen("muse"))).toBe(NANO);
    expect(modelInForce([], chosen("gpt"))).toBeNull();
  });

  it("works as it was last set, each model on its own", () => {
    const choice = chosen("gpt", { gpt: { quality: "max" }, nano: { resolution: "2K" } });
    expect(mannerOf(GPT, choice)).toEqual({ quality: "max", resolution: "1K" });
    expect(mannerOf(NANO, choice)).toEqual({ resolution: "2K" });
    expect(mannerOf(MUSE, choice)).toEqual({});
    // An edit keeps the frame of its source: only the quality is left to choose.
    expect(mannerOf(GPT, choice, "edit")).toEqual({ quality: "max" });
    expect(mannerParams(GPT, "edit")).toEqual([QUALITY]);
  });

  it("forgets a value the model does not take any more", () => {
    expect(mannerOf(GPT, chosen("gpt", { gpt: { quality: "ultra" } })).quality).toBe("high");
  });

  it("is said with its quality, in words", () => {
    expect(imageModelSummary(GPT, { quality: "high" })).toBe("gpt · Haute");
    expect(imageModelSummary(NANO, { resolution: "2K" })).toBe("nano · 2K");
    expect(imageModelSummary(MUSE, {})).toBe("muse");
    expect(valueLabel(QUALITY, "max")).toBe("max");
  });

  it("is priced for one image at its usual frame", () => {
    expect(samplePrice(GPT, { quality: "low" })).toMatchObject({
      backend_id: "gpt",
      operator: "generate",
      n_outputs: 1,
      params: { quality: "low", ratio: "3:4", resolution: "1K" },
    });
  });
});

describe("a new version of an image by another model", () => {
  const wide = { width: 1280, height: 720 };

  it("keeps the frame that was asked for, else the image's own", () => {
    const parent = { params: { ratio: "3:4", quality: "low", seed: 4 } };
    expect(versionValues(parent, GPT, "generate", wide, { quality: "max" })).toEqual({
      ratio: "3:4",
      quality: "max",
    });
    expect(versionValues(parent, MUSE, "generate", wide, {})).toEqual({ size: "1280x720" });
  });

  it("leaves what was typed for another model", () => {
    expect(fitting(MUSE, "generate", { ratio: "3:4", size: "10x10", n_outputs: 3 })).toEqual({
      n_outputs: 3,
    });
  });
});
