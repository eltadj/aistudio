import { expect, test, type Page } from "@playwright/test";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
import { login } from "./helpers";
import { fetchBytes, sha256Hex, solidPng } from "./media";

// S2 Start and S1 Home (docs/plan.md 17.5, L2-10): a studio without universes opens on the
// form; a universe is created there (format, length, art direction, style images) or the demo
// is imported, then home shows it with its quick actions.

type Universe = {
  id: string;
  slug: string;
  name: string;
  bible_md: string;
  style: Record<string, unknown>;
};

async function universeBySlug(page: Page, slug: string): Promise<Universe | null> {
  const response = await page.request.get(`/api/v1/universes?slug=${slug}`);
  expect(response.ok()).toBe(true);
  return ((await response.json()) as { items: Universe[] }).items[0] ?? null;
}

/** How many demo universes there are: other specs make universes of their own meanwhile. */
async function demoCount(page: Page): Promise<number> {
  const response = await page.request.get("/api/v1/universes?limit=200");
  const { items } = (await response.json()) as { items: Universe[] };
  return items.filter((u) => u.slug.startsWith("moon-laundromat")).length;
}

test.beforeEach(async ({ page }) => {
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
});

test("an empty studio opens on the universe form", async ({ page }) => {
  await page.route(/\/api\/v1\/universes(\?|$)/, (route) =>
    route.request().method() === "GET"
      ? route.fulfill({ json: { items: [], next_cursor: null } })
      : route.fallback(),
  );
  await page.goto("/");
  await expect(page).toHaveURL(/\/welcome$/);
  await expect(page.getByRole("heading", { name: "Nouvel univers", level: 1 })).toBeVisible();
  await expect(page.getByTestId("universe-form")).toBeVisible();
  await expect(page.getByTestId("import-demo")).toBeVisible();
});

test("a universe is created from the form, then home leads to its first character", async ({
  page,
}) => {
  const suffix = `${Date.now().toString(36)}${Math.floor(Math.random() * 1296).toString(36)}`;
  const name = `Studio ${suffix}`;
  const slug = `studio-${suffix}`;
  await page.goto("/welcome");

  // Nothing is sent without a name.
  await page.getByTestId("create-universe").click();
  await expect(page.getByTestId("universe-form")).toContainText("Donnez un nom");
  expect(await universeBySlug(page, slug)).toBeNull();

  await page.getByTestId("universe-name").fill(name);
  await expect(page.getByTestId("universe-form")).toContainText(`/u/${slug}`);
  await page.getByTestId("universe-logline").fill("Un phare qui écoute la mer.");
  await page.getByTestId("universe-format-16:9").click();
  await expect(page.getByTestId("universe-format-16:9")).toHaveAttribute("aria-checked", "true");
  await page.getByTestId("universe-seconds").fill("60");
  await page.getByTestId("universe-art-direction").fill("Aquarelle, brume bleue, lignes fines.");

  // A style image goes to the object store; the thumbnail is the picked file's bytes.
  const png = solidPng(96, 64, [40, 90, 160]);
  await page.getByTestId("style-upload").setInputFiles({
    name: "style.png",
    mimeType: "image/png",
    buffer: png,
  });
  const image = page.getByTestId("style-image").getByRole("img");
  await expect(image).toHaveCount(1);
  const shown = await fetchBytes(page, (await image.getAttribute("src"))!);
  expect(sha256Hex(shown)).toBe(sha256Hex(png));

  await page.getByTestId("create-universe").click();
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByTestId("home-universe")).toHaveText(
    `${name} · Un phare qui écoute la mer.`,
  );
  await expect(page.getByTestId("universe-switcher")).toContainText(name);
  await expect(page.getByTestId("nothing-to-validate")).toBeVisible();

  const stored = await universeBySlug(page, slug);
  expect(stored).toMatchObject({
    name,
    bible_md: "Un phare qui écoute la mer.\n",
    style: {
      format: "16:9",
      episode_s: 60,
      guide: "Aquarelle, brume bleue, lignes fines.",
      anchors: [{ sha256: sha256Hex(png) }],
    },
  });

  // « Nouveau personnage » opens the guided journey at its first step.
  await page.getByTestId("home-new-character").click();
  await expect(page).toHaveURL(new RegExp(`/u/${slug}/lab/[0-9a-f-]{36}\\?step=2$`));

  // The same name again gets the next free address.
  await page.goto("/welcome");
  await page.getByTestId("universe-name").fill(name);
  await page.getByTestId("create-universe").click();
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByTestId("home-universe")).toHaveText(name);
  expect(await universeBySlug(page, `${slug}-2`)).toMatchObject({
    name,
    bible_md: "",
    style: { format: "9:16", episode_s: 45 },
  });
});

test("the demo universe is imported once", async ({ page }) => {
  const before = await demoCount(page);
  await page.goto("/welcome");
  await page.getByTestId("import-demo").click();
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByTestId("home-universe")).toContainText(
    "Moon Laundromat · A 24-hour laundromat on the edge of a lunar colony.",
  );
  expect(await demoCount(page)).toBe(before);

  const again = await page.request.post("/api/v1/universes/demo", {
    headers: { "Idempotency-Key": crypto.randomUUID() },
  });
  expect(again.status()).toBe(200);
  expect(await again.json()).toMatchObject({
    created: false,
    universe: { slug: "moon-laundromat", name: "Moon Laundromat" },
  });
  expect(await demoCount(page)).toBe(before);
});
