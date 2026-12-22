import { describe, expect, it } from "vitest";
import { formatAgo } from "./format";

describe("formatAgo", () => {
  const now = Date.parse("2026-12-22T17:20:00Z");
  it.each([
    ["2026-12-22T17:19:30Z", "à l’instant"],
    ["2026-12-22T17:21:00Z", "à l’instant"], // a clock a little ahead
    ["2026-12-22T17:15:00Z", "il y a 5 min"],
    ["2026-12-21T18:16:20.768Z", "il y a 23 h"],
    ["2026-12-20T18:16:00Z", "il y a 47 h"],
    ["2026-12-19T17:00:00Z", "il y a 3 j"],
  ])("%s is %s", (iso, words) => {
    expect(formatAgo(iso, now)).toBe(words);
  });
});
