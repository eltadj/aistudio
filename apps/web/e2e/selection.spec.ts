import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
import { capsuleItem, centreColour, routeCapsule, routeSolidImages } from "./fixtures";
import { login } from "./helpers";

// Global selection (docs/plan.md 17.13, U1-03) on Mira's capsule, served with solid colours.

const IMAGES = [
  { id: "a1111111-1111-4111-8111-111111111111", colour: "#ff0000", width: 768, height: 1024 },
  { id: "a2222222-2222-4222-8222-222222222222", colour: "#00ff00", width: 1024, height: 1024 },
  { id: "a3333333-3333-4333-8333-333333333333", colour: "#0000ff", width: 1024, height: 768 },
];

const grid = (page: Page) => page.getByRole("listbox", { name: "Références de la capsule" });
const options = (page: Page) => grid(page).getByRole("option");
const context = (page: Page) => page.getByTestId("claude-context");
const contextThumbs = (page: Page) => context(page).getByTestId("context-thumb");

test.beforeEach(async ({ page }) => {
  await routeCapsule(
    page,
    IMAGES.map((image, i) =>
      capsuleItem({
        id: `c${i}000000-0000-4000-8000-000000000000`,
        assetId: image.id,
        width: image.width,
        height: image.height,
      }),
    ),
  );
  await routeSolidImages(page, Object.fromEntries(IMAGES.map((image) => [image.id, image])));
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
  await page.goto("/u/moon-laundromat/library/mira?tab=references");
  await expect(options(page)).toHaveCount(3);
  // Nothing picked yet: the entity on screen is the context (ST-22).
  await expect(context(page)).toHaveText("Mira");
});

test("selecting two images shows their two thumbnails in Claude's context", async ({ page }) => {
  await options(page).nth(0).click();
  await options(page)
    .nth(2)
    .click({ modifiers: ["ControlOrMeta"] });

  await expect(options(page).nth(0)).toHaveAttribute("aria-selected", "true");
  await expect(options(page).nth(1)).toHaveAttribute("aria-selected", "false");
  await expect(options(page).nth(2)).toHaveAttribute("aria-selected", "true");
  await expect(context(page)).toHaveAttribute("data-count", "2");
  await expect(context(page)).toContainText("2 références");

  // The thumbnails are the selected images, in picking order, at their real ratio.
  const thumbs = contextThumbs(page).getByRole("img");
  await expect(thumbs).toHaveCount(2);
  for (const [n, image] of [IMAGES[0]!, IMAGES[2]!].entries()) {
    const thumb = thumbs.nth(n);
    await expect(thumb).toHaveAttribute("src", `/api/v1/assets/${image.id}/content`);
    expect(await centreColour(thumb)).toBe(image.colour);
    const box = (await thumb.boundingBox())!;
    expect(box.width / box.height).toBeCloseTo(image.width / image.height, 1);
  }

  // ⌘/Ctrl click again removes an image.
  await options(page)
    .nth(0)
    .click({ modifiers: ["ControlOrMeta"] });
  await expect(contextThumbs(page)).toHaveCount(1);
  await expect(contextThumbs(page).getByRole("img")).toHaveAttribute(
    "src",
    `/api/v1/assets/${IMAGES[2]!.id}/content`,
  );
});

test("Escape empties the selection", async ({ page }) => {
  await options(page).nth(0).click();
  await options(page)
    .nth(1)
    .click({ modifiers: ["ControlOrMeta"] });
  await expect(contextThumbs(page)).toHaveCount(2);

  await page.keyboard.press("Escape");
  await expect(context(page)).toHaveText("Contexte : aucune sélection");
  await expect(grid(page).locator('[aria-selected="true"]')).toHaveCount(0);
  await expect(page.getByTestId("selected-mark")).toHaveCount(0);
});

test("Escape that closes a dialog keeps the selection", async ({ page }) => {
  await options(page).nth(1).click();
  await page.keyboard.press("ControlOrMeta+k");
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toBeHidden();
  await expect(contextThumbs(page)).toHaveCount(1);
});

test("shift click selects a range, a plain click starts over", async ({ page }) => {
  await options(page).nth(0).click();
  await options(page)
    .nth(2)
    .click({ modifiers: ["Shift"] });
  await expect(grid(page).locator('[aria-selected="true"]')).toHaveCount(3);
  await expect(contextThumbs(page)).toHaveCount(3);

  await options(page).nth(1).click();
  await expect(contextThumbs(page)).toHaveCount(1);
  await expect(context(page)).toContainText(/^Mira · /);
});

test("the keyboard moves, extends and toggles the selection", async ({ page }) => {
  await options(page).nth(0).focus();
  await page.keyboard.press("Enter");
  await expect(options(page).nth(0)).toHaveAttribute("aria-selected", "true");
  await page.keyboard.press("Shift+ArrowRight");
  await expect(options(page).nth(1)).toBeFocused();
  await expect(contextThumbs(page)).toHaveCount(2);
  await page.keyboard.press("ArrowRight");
  await page.keyboard.press("Enter");
  await expect(contextThumbs(page)).toHaveCount(3);
  await page.keyboard.press("Enter");
  await expect(contextThumbs(page)).toHaveCount(2);
  await page.keyboard.press("ControlOrMeta+a");
  await expect(contextThumbs(page)).toHaveCount(3);
});

test("the selection follows the user across spaces and survives a folded panel", async ({
  page,
}) => {
  await options(page).nth(0).click();
  await options(page)
    .nth(1)
    .click({ modifiers: ["ControlOrMeta"] });

  await page.keyboard.press("g");
  await page.keyboard.press("l");
  await expect(page).toHaveURL(/\/u\/moon-laundromat\/lab$/);
  await expect(contextThumbs(page)).toHaveCount(2);

  await page.getByRole("button", { name: "Replier le panneau Claude" }).click();
  await expect(page.getByTestId("claude-context-count")).toHaveText("2");
  await page.getByRole("button", { name: /Ouvrir le panneau Claude \(2 en contexte\)/ }).click();
  await page.getByRole("button", { name: "Vider la sélection" }).click();
  await expect(context(page)).toHaveText("Contexte : aucune sélection");
});

test("a selected grid has no serious accessibility violation", async ({ page }) => {
  await options(page).nth(0).click();
  await options(page)
    .nth(1)
    .click({ modifiers: ["ControlOrMeta"] });
  const results = await new AxeBuilder({ page }).analyze();
  const serious = results.violations.filter((v) => ["serious", "critical"].includes(v.impact!));
  expect(serious.map((v) => ({ id: v.id, nodes: v.nodes.map((n) => n.target.join(" ")) }))).toEqual(
    [],
  );
});
