import { describe, expect, it } from "vitest";
import {
  type Calibration,
  type Learning,
  chartPoints,
  nearestPoint,
  percent,
  pointText,
  points,
  tilesOf,
  usedError,
} from "./learning";

const CALIBRATION: Calibration = {
  learned_at: "2026-12-23T03:17:00Z",
  decisions: 31,
  error_before: 0.356,
  error_after: 0.04,
  active: true,
  before: [
    { said: 0.9, kept: 0.52, clips: 23 },
    { said: 0.3, kept: 0, clips: 8 },
  ],
  after: [{ said: 0.5, kept: 0.52, clips: 23 }],
};

const LEARNING: Learning = {
  decisions: 31,
  needed: 30,
  calibration: CALIBRATION,
  first_pass: { right: 18, clips: 29 },
  first_pass_days: 90,
  audits: { right: 9, clips: 10 },
  audit_share: 0.1,
  accept_at: 0.85,
};

const tile = (learning: Learning, id: string) => tilesOf(learning).find((t) => t.id === id)!;

describe("learning", () => {
  it("says shares and distances as a person does", () => {
    expect(percent(0.523).replace(/\s/g, " ")).toBe("52 %");
    expect(points(0.284)).toBe("28 points");
    expect(points(0.012)).toBe("1 point");
  });

  it("sums up what was learned", () => {
    expect(tile(LEARNING, "first").value.replace(/\s/g, " ")).toBe("62 %");
    expect(tile(LEARNING, "first").hint).toBe("18 sur 29 clips en 90 jours");
    expect(tile(LEARNING, "error").value).toBe("4 points");
    expect(tile(LEARNING, "error").hint).toBe("36 points avant correction");
    expect(tile(LEARNING, "audits").hint).toBe("9 sur 10 clips étaient bons");
  });

  it("says what is missing before the first decisions", () => {
    const empty: Learning = {
      ...LEARNING,
      decisions: 4,
      calibration: null,
      first_pass: { right: 0, clips: 0 },
      audits: { right: 0, clips: 0 },
    };
    expect(tilesOf(empty).map((t) => t.value)).toEqual(["—", "4", "—", "—"]);
    expect(tile(empty, "decisions").hint).toBe(
      "Encore 26 avant que le studio corrige sa confiance",
    );
  });

  it("does not show a correction that is not used", () => {
    const useless = { ...CALIBRATION, active: false, error_after: 0.4 };
    expect(chartPoints(useless).map((p) => p.series)).toEqual(["before", "before"]);
    expect(usedError(useless)).toBe(0.356);
    expect(usedError(CALIBRATION)).toBe(0.04);
  });

  it("reads the points from the left to the right, and the nearest one", () => {
    const all = chartPoints(CALIBRATION);
    expect(all.map((p) => [p.series, p.said])).toEqual([
      ["before", 0.3],
      ["after", 0.5],
      ["before", 0.9],
    ]);
    expect(nearestPoint(all, 0.95, 0.4)).toBe(2);
    expect(nearestPoint(all, 0.45, 0.5)).toBe(1);
    expect(nearestPoint([], 0.5, 0.5)).toBeNull();
    expect(pointText(all[2]!).replace(/\s/g, " ")).toBe(
      "Le studio se disait sûr à 90 % ; vous avez gardé 52 % de ces 23 clips",
    );
  });
});
