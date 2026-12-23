import { describe, expect, it } from "vitest";
import { sinceOf } from "./cost-queries";
import {
  type CostReport,
  backendName,
  correctionsUsd,
  dayLabel,
  groupingOf,
  groupsOf,
  otherCalls,
  periodOf,
  repricingDelta,
  signedUsd,
} from "./costs";
import { formatUsd } from "./format";
import type { Model } from "./lab";

const totals = (over: Partial<CostReport["totals"]> = {}): CostReport["totals"] => ({
  generations: 1,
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

  it("picks the groups of a grouping", () => {
    const group = { key: "fal.muse-video-2", label: "fal.muse-video-2", totals: totals() };
    const report = {
      since: "2026-12-01T00:00:00Z",
      totals: totals(),
      by_day: [],
      by_model: [group],
      by_entity: [],
      by_exploration: [],
      by_episode: [],
      other_calls: [
        { key: "claude-x", label: "claude-x", totals: totals({ spent_usd: 0.03, generations: 5 }) },
        { key: "embed", label: "embed", totals: totals({ spent_usd: 0.01, generations: 1 }) },
      ],
      generations: [],
    } satisfies CostReport;
    expect(groupsOf(report, "model")).toEqual([group]);
    expect(groupsOf(report, "day")).toEqual([]);
    // What Claude cost is said apart: it belongs to no generation (ST-24).
    expect(otherCalls(report).usd).toBeCloseTo(0.04);
    expect(otherCalls(report).calls).toBe(6);
    expect(otherCalls(report).claude).toBeCloseTo(0.03);
    expect(otherCalls(report).services).toBeCloseTo(0.01);
  });

  it("names a back end as the composer names its model", () => {
    const model = { backend_id: "fal.nano-banana-3", label: "Nano Banana 3 (fal)", model: "x" };
    const models = [{ ...model, fake: false }] as unknown as Model[];
    expect(backendName("fal.nano-banana-3", models)).toBe("Nano Banana 3 (fal)");
    expect(backendName("fal.gone", models)).toBe("fal.gone");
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
