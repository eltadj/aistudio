import { expect, test, type Page } from "@playwright/test";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
import { login } from "./helpers";

// Live updates (docs/plan.md 17.13, U1-05): the API publishes with NOTIFY, the console's
// EventSource updates the jobs drawer and refetches what changed, without a reload.

async function universeId(page: Page, slug: string): Promise<string> {
  const response = await page.request.get("/api/v1/universes");
  const body = (await response.json()) as { items: { id: string; slug: string }[] };
  return body.items.find((u) => u.slug === slug)!.id;
}

const drawer = (page: Page) => page.locator("#jobs-drawer");

test.beforeEach(async ({ page }) => {
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
  await page.goto("/u/moon-laundromat/library");
  await expect(drawer(page)).toHaveAttribute("data-stream", "open");
  await expect(page.getByTestId("stream-status")).toHaveText("En direct");
});

test("a fake generation goes from the queue to done without a reload", async ({ page }) => {
  await page.evaluate(() => Object.assign(window, { sameDocument: true }));
  if ((await drawer(page).getAttribute("data-open")) !== "true") {
    await page.getByTestId("jobs-indicator").click();
  }
  // The drawer starts with the universe's recent jobs (GET /jobs): count from there.
  const summary = page.getByTestId("jobs-summary");
  const finished = async () =>
    Number(/(\d+) termin/.exec((await summary.textContent()) ?? "")?.[1] ?? 0);
  const before = await finished();
  const response = await page.request.post("/api/v1/dev/fake-jobs", {
    data: {
      universe_id: await universeId(page, "moon-laundromat"),
      label: "Concept factice",
      steps: 3,
      interval_ms: 600,
    },
  });
  expect(response.status()).toBe(202);
  const { id } = (await response.json()) as { id: string };

  const card = drawer(page).locator(`[data-job-id="${id}"]`);
  await expect(card).toHaveAttribute("data-status", "queued");
  await expect(card).toContainText("Concept factice");
  await expect(card).toHaveAttribute("data-status", "running");
  await expect(page.getByTestId("jobs-indicator")).toContainText("1");
  await expect(card).toHaveAttribute("data-status", "completed", { timeout: 10_000 });
  // The drawer keeps the last 50: one more finished, unless it is full already.
  await expect.poll(finished).toBeGreaterThanOrEqual(Math.min(before + 1, 50));
  expect(await page.evaluate(() => "sameDocument" in window)).toBe(true);
});

test("a notice refetches the data it concerns", async ({ page }) => {
  let fetches = 0;
  page.on("request", (request) => {
    if (/\/api\/v1\/universes\/[^/]+\/entities/.test(request.url())) fetches += 1;
  });
  await expect(page.getByRole("link", { name: /Mira/ }).first()).toBeVisible();
  const before = fetches;
  const response = await page.request.post("/api/v1/dev/events", {
    data: {
      type: "entity.updated",
      universe_id: await universeId(page, "moon-laundromat"),
      data: {},
    },
  });
  expect(response.status()).toBe(202);
  await expect.poll(() => fetches).toBeGreaterThan(before);
});

test("jobs of another universe stay out of the drawer", async ({ page }) => {
  await page.evaluate(() => Object.assign(window, { sameDocument: true }));
  const response = await page.request.post("/api/v1/dev/fake-jobs", {
    data: {
      universe_id: "00000000-0000-4000-8000-0000000000ff",
      label: "Ailleurs",
      steps: 1,
      interval_ms: 50,
    },
  });
  expect(response.status()).toBe(202);
  // A job of this universe, published after, arrives: the other one is not shown.
  const mine = await page.request.post("/api/v1/dev/fake-jobs", {
    data: {
      universe_id: await universeId(page, "moon-laundromat"),
      label: "Ici",
      steps: 1,
      interval_ms: 50,
    },
  });
  const { id } = (await mine.json()) as { id: string };
  await expect(drawer(page).locator(`[data-job-id="${id}"]`)).toHaveAttribute(
    "data-status",
    "completed",
  );
  await expect(drawer(page).getByText("Ailleurs")).toHaveCount(0);
});
