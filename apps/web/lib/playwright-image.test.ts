import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import { describe, expect, it } from "vitest";

const require = createRequire(import.meta.url);

describe("visual regression image", () => {
  it("is the Playwright image of the installed @playwright/test", () => {
    const version = (require("@playwright/test/package.json") as { version: string }).version;
    const ci = readFileSync(
      path.resolve(import.meta.dirname, "../../../.github/workflows/ci.yml"),
      "utf8",
    );
    const tags = [...ci.matchAll(/mcr\.microsoft\.com\/playwright:v([\d.]+)-noble/g)].map(
      (m) => m[1],
    );
    expect(tags.length).toBeGreaterThan(0);
    expect(new Set(tags)).toEqual(new Set([version]));
  });
});
