import { describe, expect, it } from "vitest";
import { releaseMismatch, shortRelease } from "./release";

describe("release check", () => {
  it("warns only when both sides know their commit and they differ", () => {
    expect(releaseMismatch("abc", "abc")).toBe(false);
    expect(releaseMismatch("abc", "def")).toBe(true);
    expect(releaseMismatch(null, "def")).toBe(false);
    expect(releaseMismatch("abc", null)).toBe(false);
    expect(releaseMismatch(undefined, undefined)).toBe(false);
  });

  it("shortens a commit like git does", () => {
    expect(shortRelease("288cc35a1b2c3d4e5f")).toBe("288cc35");
  });
});
