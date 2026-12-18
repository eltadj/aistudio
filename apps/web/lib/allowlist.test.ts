import { describe, expect, it } from "vitest";
import { isAllowed, parseAllowlist } from "./allowlist";

describe("allowlist", () => {
  it("parses a comma-separated list, case-insensitively", () => {
    expect(parseAllowlist(" Creator@Example.com, ,b@x.io ")).toEqual([
      "creator@example.com",
      "b@x.io",
    ]);
    expect(parseAllowlist(undefined)).toEqual([]);
  });

  it("accepts only listed e-mails", () => {
    const list = ["creator@example.com"];
    expect(isAllowed("CREATOR@example.com", list)).toBe(true);
    expect(isAllowed("intruder@example.com", list)).toBe(false);
    expect(isAllowed(undefined, list)).toBe(false);
    expect(isAllowed("anyone@example.com", [])).toBe(false);
  });
});
