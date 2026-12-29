import { afterEach, expect, test, vi } from "vitest";

import { FilmFiles } from "./film-player";

afterEach(() => vi.unstubAllGlobals());

test("a file the browser kept from another screen is asked again, from the storage", async () => {
  const bytes = new Response("clip");
  const asked = vi
    .fn<typeof fetch>()
    .mockRejectedValueOnce(new TypeError("Failed to fetch"))
    .mockResolvedValueOnce(bytes);
  vi.stubGlobal("fetch", asked);
  const files = new FilmFiles((id) => `/api/v1/assets/${id}/content`);
  expect(await (await files.blob("a")).text()).toBe("clip");
  expect(asked.mock.calls).toEqual([
    ["/api/v1/assets/a/content"],
    ["/api/v1/assets/a/content", { cache: "reload" }],
  ]);
  // Read once: the player, the pictures of the pieces and the colours share it.
  await files.blob("a");
  expect(asked).toHaveBeenCalledTimes(2);
});

test("a file that is not there is said, and asked again the next time", async () => {
  const asked = vi.fn<typeof fetch>().mockResolvedValue(new Response("", { status: 404 }));
  vi.stubGlobal("fetch", asked);
  const files = new FilmFiles((id) => `/${id}`);
  await expect(files.blob("a")).rejects.toThrow("HTTP 404");
  await expect(files.blob("a")).rejects.toThrow("HTTP 404");
  expect(asked).toHaveBeenCalledTimes(2);
});
