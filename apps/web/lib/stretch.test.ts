import { describe, expect, it } from "vitest";
import { peaks, stretch } from "./stretch";

const RATE = 48_000;
const tone = (hz: number, seconds: number) =>
  Float32Array.from(
    { length: seconds * RATE },
    (_, n) => 0.5 * Math.sin((2 * Math.PI * hz * n) / RATE),
  );
const pitch = (wave: Float32Array) => {
  let rises = 0;
  for (let n = 1; n < wave.length; n++) if (wave[n - 1]! < 0 && wave[n]! >= 0) rises++;
  return (rises * RATE) / wave.length;
};

describe("a sound at another speed", () => {
  it.each([0.5, 0.8, 1.5, 2])("×%s: another length, the same note", (speed) => {
    const [wave] = stretch([tone(220, 1)], speed, RATE);
    expect(wave).toHaveLength(Math.round(RATE / speed));
    expect(Math.abs(pitch(wave!) - 220)).toBeLessThan(6);
    expect(Math.max(...wave!)).toBeGreaterThan(0.45);
    expect(Math.max(...wave!)).toBeLessThan(0.55);
  });

  it("keeps both channels, and nothing is made of nothing", () => {
    const both = stretch([tone(220, 0.2), new Float32Array(0.2 * RATE)], 2, RATE);
    expect(both.map((c) => c.length)).toEqual([4800, 4800]);
    expect(Math.max(...both[1]!)).toBe(0);
    expect(stretch([new Float32Array(0)], 2, RATE)[0]).toHaveLength(1);
  });

  it("draws how loud it is", () => {
    const wave = new Float32Array(RATE);
    wave.fill(0.8, RATE / 2);
    expect(peaks([wave], RATE, 4).map((x) => +x.toFixed(2))).toEqual([0, 0, 0.8, 0.8]);
  });
});
