import { describe, expect, it } from "vitest";
import { devUiEnabled } from "./dev-ui";
import { initials, seedHue } from "./entity";
import { formatPercent, formatUsd, formatYaw, yawLabel } from "./format";
import { JOB_STATUSES, jobIsActive, jobPhase } from "./jobs";
import { LIFECYCLES, LIFECYCLE_LABELS, lifecycleName } from "./lifecycle";
import { stepYaw } from "./meta";
import { refLook } from "./refs";

const NNBSP = "\u202f";

describe("formatUsd", () => {
  it("writes French amounts with a narrow no-break space before $", () => {
    expect(formatUsd(0.16)).toBe(`0,16${NNBSP}$`);
    expect(formatUsd(12.4)).toBe(`12,40${NNBSP}$`);
    expect(formatUsd(0)).toBe(`0,00${NNBSP}$`);
  });

  it("never shows a positive cost as zero", () => {
    expect(formatUsd(0.004)).toBe(`<${NNBSP}0,01${NNBSP}$`);
    expect(formatUsd(0.005)).toBe(`0,01${NNBSP}$`);
  });

  it("refuses non-finite amounts", () => {
    expect(() => formatUsd(Number.NaN)).toThrow(RangeError);
  });
});

describe("formatPercent", () => {
  it("rounds and clamps", () => {
    expect(formatPercent(0.7)).toBe(`70${NNBSP}%`);
    expect(formatPercent(1.4)).toBe(`100${NNBSP}%`);
    expect(formatPercent(-1)).toBe(`0${NNBSP}%`);
  });
});

describe("yaw", () => {
  it("names the eight views", () => {
    expect([0, 45, -45, 90, -90, 135, 180, -180].map(yawLabel)).toEqual([
      "Face",
      "Trois-quarts",
      "Trois-quarts",
      "Profil",
      "Profil",
      "Trois-quarts dos",
      "Dos",
      "Dos",
    ]);
    expect(yawLabel(22)).toBe("Face");
    expect(yawLabel(23)).toBe("Trois-quarts");
  });

  it("writes negative angles with a true minus sign", () => {
    expect(formatYaw(45)).toBe("45°");
    expect(formatYaw(-90)).toBe("\u221290°");
    expect(formatYaw(0)).toBe("0°");
  });

  it("refuses values outside view_yaw", () => {
    expect(() => yawLabel(181)).toThrow(RangeError);
    expect(() => yawLabel(12.5)).toThrow(RangeError);
  });

  it("steps by 45° and wraps around the back", () => {
    expect(stepYaw(45, 1)).toBe(90);
    expect(stepYaw(180, 1)).toBe(-135);
    expect(stepYaw(-135, -1)).toBe(180);
    expect(stepYaw(10, 1)).toBe(45);
  });
});

describe("lifecycle", () => {
  it("has one French label per state", () => {
    expect(LIFECYCLES.map((l) => LIFECYCLE_LABELS[l])).toEqual([
      "Brouillon",
      "Candidat",
      "Approuvé",
      "Canon",
      "Archivé",
    ]);
  });

  it("shows the capsule version only on canonical", () => {
    expect(lifecycleName("canonical", 2)).toBe("Canon v2");
    expect(lifecycleName("approved", 2)).toBe("Approuvé");
    expect(lifecycleName("canonical")).toBe("Canon");
    expect(() => lifecycleName("canonical", 0)).toThrow(RangeError);
  });
});

describe("refLook", () => {
  it("maps source and scope to origin and temporariness", () => {
    expect(refLook("auto", "canonical")).toEqual({ origin: "auto", temporary: null });
    expect(refLook("manual", "approved")).toEqual({ origin: "manual", temporary: null });
    expect(refLook("manual", "temporary")).toEqual({
      origin: "manual",
      temporary: "this_generation",
    });
    expect(refLook("auto", "temporary")).toEqual({
      origin: "auto",
      temporary: "this_generation",
    });
    expect(refLook("pinned", "temporary")).toEqual({ origin: "manual", temporary: "pinned" });
  });
});

describe("jobs", () => {
  it("gives every status a phase", () => {
    expect(JOB_STATUSES.map(jobPhase)).toEqual([
      "waiting",
      "waiting",
      "running",
      "done",
      "failed",
      "cancelled",
      "budget",
    ]);
  });

  it("can pause or cancel only waiting and running jobs", () => {
    expect(JOB_STATUSES.filter(jobIsActive)).toEqual(["queued", "submitted", "running"]);
  });
});

describe("placeholders", () => {
  it("keeps a stable hue per seed", () => {
    expect(seedHue("mira")).toBe(seedHue("mira"));
    expect(seedHue("mira")).not.toBe(seedHue("gus"));
    expect(seedHue("mira")).toBeGreaterThanOrEqual(0);
    expect(seedHue("mira")).toBeLessThan(360);
  });

  it("takes up to two initials", () => {
    expect(initials("Mira")).toBe("M");
    expect(initials("le vieux Gus")).toBe("LG");
    expect(initials("  ")).toBe("?");
  });
});

describe("devUiEnabled", () => {
  it("is off only in production", () => {
    expect(devUiEnabled({})).toBe(true);
    expect(devUiEnabled({ STUDIO_ENV: "dev" })).toBe(true);
    expect(devUiEnabled({ STUDIO_ENV: "test" })).toBe(true);
    expect(devUiEnabled({ STUDIO_ENV: "prod" })).toBe(false);
    expect(devUiEnabled({ STUDIO_ENV: " PROD " })).toBe(false);
  });
});

describe("formatUsdShort", () => {
  it("drops the decimals of a round amount", async () => {
    const { formatUsdShort } = await import("./format");
    expect(formatUsdShort(30)).toBe(`30${NNBSP}$`);
    expect(formatUsdShort(4.2)).toBe(`4,20${NNBSP}$`);
  });
});
