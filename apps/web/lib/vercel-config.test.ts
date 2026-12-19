import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const config = JSON.parse(readFileSync(new URL("../../../vercel.json", import.meta.url), "utf8"));

describe("Vercel Services configuration", () => {
  it("keeps all public traffic on the authenticated Next.js console", () => {
    expect(config.rewrites).toEqual([{ source: "/(.*)", destination: { service: "web" } }]);
    expect(config.services.web.root).toBe("apps/web");
    expect(config.services.api.root).toBe(".");
    expect(config.services.core).toBeUndefined();
  });

  it("binds the web service to the private API", () => {
    expect(config.services.web.bindings).toEqual([
      { type: "service", service: "api", format: "url", env: "STUDIO_API_INTERNAL_URL" },
    ]);
  });
});
