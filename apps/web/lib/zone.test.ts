import { describe, expect, it } from "vitest";
import {
  type Point,
  boxOf,
  extend,
  pointAt,
  regionOf,
  settled,
  svgPoints,
  withBound,
} from "./zone";

describe("drawing a zone", () => {
  const rect = { left: 100, top: 50, width: 200, height: 400 };

  it("reads the pointer in fractions of the picture, never outside it", () => {
    expect(pointAt(150, 250, rect)).toEqual([0.25, 0.5]);
    expect(pointAt(0, 999, rect)).toEqual([0, 1]);
  });

  it("a rectangle is its two corners, in any direction", () => {
    const drawn = extend("rect", extend("rect", [], [0.6, 0.7]), [0.2, 0.3]);
    expect(drawn).toHaveLength(4);
    const box = boxOf(drawn)!;
    expect(box.map((v) => Math.round(v * 100) / 100)).toEqual([0.2, 0.3, 0.4, 0.4]);
  });

  it("a lasso keeps its path, without points on top of each other", () => {
    const path: Point[] = [[0.1, 0.1]];
    expect(extend("lasso", path, [0.101, 0.1])).toHaveLength(1);
    expect(extend("lasso", path, [0.2, 0.1])).toHaveLength(2);
  });

  it("a slip of the hand is no zone", () => {
    expect(settled(extend("rect", [[0.5, 0.5]], [0.505, 0.9]))).toEqual([]);
    expect(settled(extend("rect", [[0.5, 0.5]], [0.7, 0.9]))).toHaveLength(4);
    expect(settled([[0.1, 0.1]])).toEqual([]);
  });

  it("draws at the size on screen", () => {
    expect(
      svgPoints(
        [
          [0, 0.5],
          [1, 1],
        ],
        200,
        100,
      ),
    ).toBe("0.0,50.0 200.0,100.0");
  });
});

describe("the region of a request", () => {
  const zone = extend("rect", [[0.25, 0.5]], [1, 1]);

  it("has the mask and its box, which stays inside the picture", () => {
    expect(regionOf(zone, "m1")).toEqual({
      ir_version: "1",
      box: [0.25, 0.5, 0.75, 0.5],
      mask_asset_id: "m1",
      t_start_ms: null,
      t_end_ms: null,
    });
  });

  it("a time range alone is enough for a video; nothing is no region", () => {
    expect(regionOf([], null, { startMs: 1000.4, endMs: 2500 })).toMatchObject({
      box: null,
      mask_asset_id: null,
      t_start_ms: 1000,
      t_end_ms: 2500,
    });
    expect(regionOf([], "m1")).toBeNull();
  });

  it("bounds are set one after the other", () => {
    const from = withBound(null, "start", 1000, 6000);
    expect(from).toEqual({ startMs: 1000, endMs: 6000 });
    expect(withBound(from, "end", 3000, 6000)).toEqual({ startMs: 1000, endMs: 3000 });
    expect(withBound({ startMs: 1000, endMs: 3000 }, "start", 4000, 6000)).toEqual({
      startMs: 4000,
      endMs: 6000,
    });
    expect(withBound({ startMs: 4000, endMs: 6000 }, "end", 2000, 6000)).toEqual({
      startMs: 0,
      endMs: 2000,
    });
  });
});
