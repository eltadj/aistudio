import { expect, test, type Page } from "@playwright/test";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
import { login } from "./helpers";

// ST-02: on Vercel the stream is cut every few minutes and the browser reconnects. A job that
// ends while the stream is down, or before a reload, must show its real state in the drawer:
// on every connection the console reads GET /jobs back.

const drawer = (page: Page) => page.locator("#jobs-drawer");

async function universeId(page: Page, slug: string): Promise<string> {
  const response = await page.request.get("/api/v1/universes");
  const body = (await response.json()) as { items: { id: string; slug: string }[] };
  return body.items.find((u) => u.slug === slug)!.id;
}

/** A fake image generation launched through the API, as the Lab's « Lancer » does. */
async function launchImage(page: Page, universe: string, prompt: string): Promise<string> {
  const exploration = await page.request.post(`/api/v1/universes/${universe}/explorations`, {
    data: { kind: "free", title: "Coupure du flux" },
  });
  expect(exploration.status()).toBe(201);
  const { id: explorationId } = (await exploration.json()) as { id: string };
  const launch = await page.request.post("/api/v1/generations", {
    data: {
      exploration_id: explorationId,
      spec_draft: {
        media: "image",
        operator: "generate",
        backend_id: "fake.image",
        prompt,
        params: { size: "1024x1024" },
        n_outputs: 1,
      },
    },
    headers: { "idempotency-key": `resync-${Date.now()}-${Math.random()}` },
  });
  expect(launch.status(), await launch.text()).toBe(202);
  const { id } = (await launch.json()) as { id: string };
  return id;
}

async function waitCompleted(page: Page, generationId: string) {
  await expect
    .poll(
      async () => {
        const r = await page.request.get(`/api/v1/generations/${generationId}`);
        return ((await r.json()) as { status: string }).status;
      },
      { timeout: 30_000 },
    )
    .toBe("completed");
}

async function openDrawer(page: Page) {
  if ((await drawer(page).getAttribute("data-open")) !== "true") {
    await drawer(page)
      .getByRole("button", { name: /Afficher/ })
      .click();
  }
}

test("a job that ends while the stream is cut shows as done once it is back", async ({ page }) => {
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
  // The stream is down from the start: no notice can reach the page.
  await page.route("**/api/v1/stream*", (route) => route.abort("connectionreset"));
  await page.goto("/u/moon-laundromat/library");
  await page.evaluate(() => Object.assign(window, { sameDocument: true }));
  await openDrawer(page);
  await expect(drawer(page)).not.toHaveAttribute("data-stream", "open");

  const id = await launchImage(
    page,
    await universeId(page, "moon-laundromat"),
    "un néon vert qui grésille au-dessus des machines",
  );
  await waitCompleted(page, id);
  const card = drawer(page).locator(`[data-job-id="${id}"]`);
  await expect(card).toHaveCount(0);

  // The stream comes back: the drawer reads the jobs again and shows the finished one.
  await page.unroute("**/api/v1/stream*");
  await expect(drawer(page)).toHaveAttribute("data-stream", "open", { timeout: 45_000 });
  await expect(card).toHaveAttribute("data-status", "completed");
  const thumb = card.locator("img");
  await expect(thumb).toBeVisible();
  await expect
    .poll(() => thumb.evaluate((img: HTMLImageElement) => img.complete && img.naturalWidth))
    .toBeGreaterThan(0);
  expect(await page.evaluate(() => "sameDocument" in window)).toBe(true);

  // A reload starts from the API too: the job is still there, with its state.
  await page.reload();
  await openDrawer(page);
  await expect(drawer(page)).toHaveAttribute("data-stream", "open");
  await expect(drawer(page).locator(`[data-job-id="${id}"]`)).toHaveAttribute(
    "data-status",
    "completed",
  );
});
