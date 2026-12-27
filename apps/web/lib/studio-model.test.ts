import { describe, expect, it } from "vitest";
import {
  type ModelChoice,
  fitting,
  modelSummary,
  ableModels,
  mannerOf,
  mannerParams,
  modelInForce,
  samplePrice,
  shortName,
  valueLabel,
  versionValues,
} from "./studio-model";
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
const DURATION = param({ name: "duration", type: "int", min: 4, max: 15, default: 6 });
const ENHANCEMENT = param({
  name: "enhancement",
  values: ["disabled", "turbo"],
  default: "disabled",
});
const FILM = model("film", [DURATION], { kind: "video" });
const HEYGEN = model("heygen", [DURATION, RESOLUTION, ENHANCEMENT], {
  kind: "video",
  operators: ["generate"],
});
const ALL = [NANO, FILM, GPT, MUSE];

const chosen = (backend_id: string | null, params: ModelChoice["params"] = {}): ModelChoice => ({
  backend_id,
  params,
});

describe("the model in force", () => {
  it("is the one chosen, else the first that can do it", () => {
    const images = ableModels(ALL, "image");
    expect(images).toEqual([NANO, GPT, MUSE]);
    expect(modelInForce(images, chosen("gpt"))).toBe(GPT);
    expect(modelInForce(images, undefined)).toBe(NANO);
    // Chosen, but it edits nothing: another one does the edit.
    expect(modelInForce(ableModels(ALL, "image", "edit"), chosen("muse"))).toBe(NANO);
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
    expect(modelSummary(GPT, { quality: "high" })).toBe("gpt · Haute");
    expect(modelSummary(NANO, { resolution: "2K" })).toBe("nano · 2K");
    expect(modelSummary(MUSE, {})).toBe("muse");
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

describe("the model that films", () => {
  const films = ableModels([...ALL, HEYGEN], "video");

  it("is one of its own; a clip is changed by one that can", () => {
    expect(films).toEqual([FILM, HEYGEN]);
    expect(modelInForce(films, chosen("heygen"))).toBe(HEYGEN);
    expect(modelInForce(ableModels([...ALL, HEYGEN], "video", "edit"), chosen("heygen"))).toBe(
      FILM,
    );
  });

  it("left to the studio, is the first of the catalogue", () => {
    const left: ModelChoice = { backend_id: null, chosen: false, params: {} };
    expect(modelInForce(films, left)).toBe(FILM);
  });

  it("works with its own settings, said with its definition", () => {
    const manner = mannerOf(HEYGEN, chosen("heygen", { heygen: { enhancement: "turbo" } }));
    expect(manner).toEqual({ resolution: "1K", enhancement: "turbo" });
    expect(modelSummary(HEYGEN, manner)).toBe("heygen · 1K");
    expect(shortName("HeyGen Video 1 (fal)")).toBe("HeyGen Video 1");
  });

  it("is priced for a new clip of five seconds", () => {
    expect(samplePrice(HEYGEN, { resolution: "2K" })).toMatchObject({
      media: "video",
      backend_id: "heygen",
      params: { duration: 5, resolution: "2K", enhancement: "disabled" },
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
