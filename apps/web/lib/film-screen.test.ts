import { describe, expect, it } from "vitest";
import { placeOf } from "./film-screen";

const VIEW = { ir_version: "1" as const, zoom: 1, x: 0, y: 0, fit: "whole" as const };
const TALL = 9 / 16;
const near = (box: number[]) => box.map((v) => +v.toFixed(4));

describe("what of a picture is seen", () => {
  it("is all of it when it has the shape of the film, or almost", () => {
    expect(near(placeOf(VIEW, TALL, TALL, 0.03))).toEqual([0, 0, 1, 1]);
    // 768x1344: a hair of its edges is cut, no bar.
    expect(near(placeOf(VIEW, 768 / 1344, TALL, 0.03))).toEqual([0.0078, 0, 0.9844, 1]);
  });

  it("has bars, or fills the frame, when its shape is another", () => {
    expect(near(placeOf(VIEW, 1, TALL, 0.03))).toEqual([0, -0.3889, 1, 1.7778]);
    expect(near(placeOf({ ...VIEW, fit: "fill" }, 1, TALL, 0.03))).toEqual([0.2188, 0, 0.5625, 1]);
    expect(near(placeOf({ ...VIEW, fit: "fill" }, 0.4, TALL, 0.03))).toEqual([
      0, 0.1444, 1, 0.7111,
    ]);
  });

  it("comes closer, to a side or the other", () => {
    expect(near(placeOf({ ...VIEW, zoom: 2 }, TALL, TALL, 0.03))).toEqual([0.25, 0.25, 0.5, 0.5]);
    expect(near(placeOf({ ...VIEW, zoom: 2, x: -1, y: 1 }, TALL, TALL, 0.03))).toEqual([
      0, 0.5, 0.5, 0.5,
    ]);
  });
});
