import { describe, expect, it } from "vitest";
import { sinceOf } from "./cost-queries";
import {
  type CostReport,
  barText,
  correctionsUsd,
  dayAt,
  dayBars,
  dayLabel,
  groupingOf,
  modelName,
  periodOf,
  repricingDelta,
  rowsOf,
  signedUsd,
  topOf,
} from "./costs";
import { formatUsd } from "./format";

const totals = (over: Partial<CostReport["totals"]> = {}): CostReport["totals"] => ({
  calls: 1,
  estimated_usd: 0.96,
  reserved_usd: 0,
  spent_usd: 0.48,
  settled: { estimate: 0.96 },
  adjusted: { repricing: -0.48 },
  provider_usd: 0,
  ...over,
});

describe("costs", () => {
  it("reads grouping and period from the URL, with defaults", () => {
    expect(groupingOf("entity")).toBe("entity");
    expect(groupingOf("nope")).toBe("model");
    expect(groupingOf(null)).toBe("model");
    expect(periodOf("7")).toBe(7);
    expect(periodOf("12")).toBe(30);
  });

  it("sums corrections of every basis and signs them", () => {
    const t = totals({ adjusted: { repricing: -0.48, reconciliation: 0.02 } });
    expect(correctionsUsd(t)).toBeCloseTo(-0.46);
    expect(signedUsd(-0.46, formatUsd)).toBe("−0,46\u202f$");
    expect(signedUsd(0.02, formatUsd)).toBe("+0,02\u202f$");
    expect(signedUsd(0, formatUsd)).toBe("0,00\u202f$");
  });

  const report = (over: Partial<CostReport> = {}): CostReport => ({
    since: "2026-12-18T22:30:00Z",
    timezone: "Europe/Paris",
    totals: totals(),
    by_day: [],
    by_space: [],
    by_model: [],
    by_entity: [],
    by_exploration: [],
    by_episode: [],
    unassigned: null,
    generations: [],
    ...over,
  });
  const group = (over: Partial<CostReport["by_model"][number]>) => ({
    key: "",
    label: null,
    universe: null,
    slug: null,
    number: null,
    totals: totals(),
    ...over,
  });

  it("names each line of a breakdown and opens what it is about", () => {
    const u = { universe: "moon" };
    const all = report({
      by_space: [group({ key: "episode" }), group({ key: "lab" })],
      by_episode: [group({ key: "e1", label: "La lettre", number: 14, ...u }), group({})],
      by_exploration: [group({ key: "x1", label: "Mira", ...u }), group({})],
      by_entity: [group({ key: "m1", label: "Mira", slug: "mira", ...u }), group({})],
      by_day: [{ day: "2026-12-21", totals: totals(), spaces: { lab: 0.48 } }],
    });
    const said = (by: Parameters<typeof rowsOf>[1]) => rowsOf(all, by).map((r) => [r.name, r.href]);
    expect(said("space")).toEqual([
      ["Production", null],
      ["Creative Lab", null],
    ]);
    expect(said("episode")).toEqual([
      ["Épisode 14 · La lettre", "/e/e1"],
      ["Hors épisode", null],
    ]);
    expect(said("exploration")[0]).toEqual(["Mira", "/u/moon/lab/x1"]);
    expect(said("entity")[0]).toEqual(["Mira", "/u/moon/library/mira"]);
    expect(said("day")[0]![0]).toMatch(/21 déc/);
  });

  it("names a model as the studio does, and Claude from its id", () => {
    expect(modelName("fal.nano-banana-3", "Nano Banana 3")).toBe("Nano Banana 3");
    expect(modelName("claude-x-5-5")).toBe("Claude X 5.5");
    expect(modelName("claude-x-4-20250514")).toBe("Claude X 4");
    expect(modelName("fal.gone")).toBe("fal.gone");
  });

  it("draws every day of the period, those without a call too, on the report's clock", () => {
    // 22:30 UTC is already 23:30 in Paris, and 23:30 UTC the next day there.
    expect(dayAt(Date.parse("2026-12-20T23:30:00Z"), "Europe/Paris")).toBe("2026-12-21");
    const bars = dayBars(
      report({
        by_day: [
          {
            day: "2026-12-21",
            totals: totals({ spent_usd: 1.2 }),
            spaces: { lab: 0.8, episode: 0.4 },
          },
          { day: "2026-12-19", totals: totals({ spent_usd: -0.1 }), spaces: { lab: -0.1 } },
        ],
      }),
      Date.parse("2026-12-20T23:30:00Z"),
    );
    expect(bars.map((b) => [b.day, b.usd])).toEqual([
      ["2026-12-18", 0],
      ["2026-12-19", -0.1],
      ["2026-12-20", 0],
      ["2026-12-21", 1.2],
    ]);
    expect(barText(bars[3]!, formatUsd)).toMatch(
      /21 déc.* : 1,20.*Creative Lab 0,80.*Production 0,40/,
    );
    expect(barText(bars[0]!, formatUsd)).toMatch(/ : rien$/);
    expect(topOf(bars)).toBe(2);
    expect(topOf([])).toBe(1);
    expect(topOf([{ day: "x", usd: 0.3, spaces: [{ id: "lab", label: "", usd: 0.3 }] }])).toBe(0.5);
  });

  it("totals what a repricing would write", () => {
    const item = { delta_usd: -0.48 } as Parameters<typeof repricingDelta>[0][number];
    expect(repricingDelta([item, { ...item, delta_usd: -0.12 }])).toBeCloseTo(-0.6);
  });

  it("labels a day in French and keeps an unknown key", () => {
    expect(dayLabel("2026-12-21")).toMatch(/21 déc/);
    expect(dayLabel("nope")).toBe("nope");
  });

  it("rounds the start of a period to the minute", () => {
    const now = Date.UTC(2026, 11, 21, 10, 30, 45);
    expect(sinceOf(7, now)).toBe("2026-12-14T10:30:00.000Z");
  });
});
