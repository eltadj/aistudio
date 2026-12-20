import { describe, expect, it } from "vitest";
import { studioApiBaseUrl } from "./api-base";

describe("studio API base URL", () => {
  it("uses the deployment-specific binding before other URLs", () => {
    expect(
      studioApiBaseUrl({
        STUDIO_API_INTERNAL_URL: "https://internal.example",
        API_URL: "https://external.example",
        NEXT_PUBLIC_API_URL: "http://localhost:8000",
        VERCEL: "1",
      }),
    ).toBe("https://internal.example");
  });

  it("preserves explicit server and legacy local URLs", () => {
    expect(studioApiBaseUrl({ API_URL: "http://api:8000" })).toBe("http://api:8000");
    expect(studioApiBaseUrl({ NEXT_PUBLIC_API_URL: "http://localhost:9000" })).toBe(
      "http://localhost:9000",
    );
    expect(studioApiBaseUrl({})).toBe("http://localhost:8000");
  });

  it("fails closed in deployed environments without an API URL", () => {
    expect(() => studioApiBaseUrl({ VERCEL: "1" })).toThrow("binding");
    expect(() => studioApiBaseUrl({ STUDIO_ENV: "prod" })).toThrow("binding");
  });
});
