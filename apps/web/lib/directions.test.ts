import { describe, expect, it } from "vitest";
import { directionSpec, totalEstimate } from "./directions";
import type { Estimate, Model } from "./lab";

const model = (ratios: string[]): Model =>
  ({
    backend_id: "fal.image",
    kind: "image",
    operators: ["generate"],
    limits: { max_outputs: 4 },
    params: [
      { name: "ratio", type: "enum", values: ratios, default: "3:4", operators: null },
      { name: "n_outputs", type: "int", min: 1, max: 4, default: 4, operators: null },
    ],
  }) as unknown as Model;

const estimate = (usd: number, over: Partial<Estimate> = {}): Estimate =>
  ({
    estimated_usd: usd,
    blocking: null,
    requires_confirmation: false,
    confirm_above_usd: 0.3,
    ...over,
  }) as Estimate;

describe("directions of a place", () => {
  it("makes one wide image per direction, from its own prompt", () => {
    const spec = directionSpec(model(["3:4", "16:9"]), { prompt: "a brick laundromat" });
    expect(spec).toMatchObject({
      media: "image",
      operator: "generate",
      backend_id: "fal.image",
      prompt: "a brick laundromat",
      references: [],
      params: { ratio: "16:9" },
      n_outputs: 1,
    });
    // A model without this ratio: the widest it has.
    expect(directionSpec(model(["3:4", "4:3"]), { prompt: "x" }).params).toEqual({ ratio: "4:3" });
  });

  it("prices the kept directions together", () => {
    expect(totalEstimate([])).toBeUndefined();
    expect(totalEstimate([estimate(0.1), undefined])).toBeUndefined();
    expect(totalEstimate([estimate(0.1), estimate(0.1)])).toMatchObject({
      estimated_usd: 0.2,
      requires_confirmation: false,
    });
    // Each is under the threshold, the sum is not: a confirmation is asked.
    expect(totalEstimate([estimate(0.2), estimate(0.2)])?.requires_confirmation).toBe(true);
    expect(totalEstimate([estimate(0.1), estimate(0.1, { blocking: "lab" })])?.blocking).toBe(
      "lab",
    );
  });
});
