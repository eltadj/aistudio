import { afterEach, describe, expect, it, vi } from "vitest";

// Outside a request there is nothing to wait for; the gate itself is what is tested.
vi.mock("next/server", () => ({ connection: async () => {} }));

const { default: DevLayout } = await import("./layout");

describe("/dev layout", () => {
  afterEach(() => {
    vi.unstubAllEnvs();
  });

  it("answers 404 in production", async () => {
    vi.stubEnv("STUDIO_ENV", "prod");
    await expect(DevLayout({ children: "gallery" })).rejects.toMatchObject({
      digest: "NEXT_HTTP_ERROR_FALLBACK;404",
    });
  });

  it("renders the gallery elsewhere", async () => {
    vi.stubEnv("STUDIO_ENV", "dev");
    await expect(DevLayout({ children: "gallery" })).resolves.toBe("gallery");
  });
});
