import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
import { login } from "./helpers";

// The permanent frame (docs/plan.md 17.3, U1-02) on the seeded "Moon Laundromat" universe.

const SPACES: [label: string, key: string, path: RegExp, heading: string | RegExp][] = [
  ["Creative Lab", "l", /\/u\/moon-laundromat\/lab$/, "Creative Lab"],
  ["World Engine", "w", /\/u\/moon-laundromat\/world$/, "World Engine"],
  ["Bibliothèque", "b", /\/u\/moon-laundromat\/library$/, "Bibliothèque"],
  ["Production", "p", /\/u\/moon-laundromat\/production$/, "Production"],
  ["À valider", "v", /\/inbox$/, "À valider"],
  ["Coûts", "c", /\/costs$/, "Coûts"],
  ["Accueil", "a", /\/$/, /Où en étions-nous/],
];

const rail = (page: Page) => page.getByRole("navigation", { name: "Navigation principale" });

async function expectSpace(page: Page, label: string, path: RegExp, heading: string | RegExp) {
  await expect(page).toHaveURL(path);
  await expect(page.getByRole("heading", { name: heading, exact: true, level: 1 })).toBeVisible();
  await expect(rail(page).getByRole("link", { name: label, exact: true })).toHaveAttribute(
    "aria-current",
    "page",
  );
}

test.beforeEach(async ({ page }) => {
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
});

/** The drawer reads the universe's recent jobs (GET /jobs, ST-02) and hears of new ones on the
 * stream: show it empty, whatever the other specs launch in this universe meanwhile. */
async function withoutPastJobs(page: Page) {
  await page.route("**/api/v1/jobs*", (route) => route.fulfill({ json: [] }));
  await page.route("**/api/v1/stream*", (route) =>
    route.fulfill({
      contentType: "text/event-stream",
      body: "retry: 600000\nevent: ready\ndata: {}\n\n",
    }),
  );
  await page.reload();
}

test("the rail reaches the seven spaces with the mouse", async ({ page }) => {
  for (const [label, , path, heading] of SPACES) {
    await rail(page).getByRole("link", { name: label, exact: true }).click();
    await expectSpace(page, label, path, heading);
  }
});

test("G then a letter reaches the seven spaces from the keyboard", async ({ page }) => {
  // Wait for the rail to know the universe before typing.
  await expect(rail(page).getByRole("link", { name: "Creative Lab", exact: true })).toBeVisible();
  for (const [label, key, path, heading] of SPACES) {
    await page.keyboard.press("g");
    await page.keyboard.press(key);
    await expectSpace(page, label, path, heading);
  }
});

test("⌘K opens the palette; keys typed in a field are not shortcuts", async ({ page }) => {
  // The spaces of a universe open once it is known, in the first moments of the page.
  await expect(rail(page).getByRole("link", { name: "Bibliothèque", exact: true })).toBeVisible();
  await page.keyboard.press("Control+k");
  const palette = page.getByRole("dialog", { name: "Palette de commandes" });
  await expect(palette).toBeVisible();
  const input = palette.getByRole("combobox", { name: "Commande" });
  await input.pressSequentially("gl");
  await expect(page).toHaveURL(/\/$/);
  await input.fill("biblio");
  await page.keyboard.press("Enter");
  await expect(palette).toBeHidden();
  await expectSpace(page, "Bibliothèque", /\/u\/moon-laundromat\/library$/, "Bibliothèque");
});

test("the Claude panel and the activity drawer keep their state", async ({ page }) => {
  await withoutPastJobs(page);
  const panel = page.getByTestId("chat-panel");
  const drawer = page.locator("#jobs-drawer");
  const nav = rail(page);
  await nav.getByRole("link", { name: "Bibliothèque" }).click();
  await expect(panel).toHaveAttribute("data-open", "true");
  await expect(panel).toContainText("Claude");

  // Resize from the keyboard: ArrowLeft widens the panel.
  const handle = page.getByTestId("claude-resize");
  await handle.focus();
  for (let i = 0; i < 3; i += 1) await page.keyboard.press("ArrowLeft");
  await expect(handle).toHaveAttribute("aria-valuenow", "368");

  await page.getByRole("button", { name: "Replier le panneau Claude" }).click();
  await expect(panel).toHaveAttribute("data-open", "false");
  await page.getByTestId("jobs-indicator").click();
  await expect(drawer).toHaveAttribute("data-open", "true");
  await expect(drawer).toContainText("Les générations lancées apparaissent ici");

  // Client navigation, then a full reload: nothing moves.
  await nav.getByRole("link", { name: "Production" }).click();
  await expect(page).toHaveURL(/\/production$/);
  for (const reload of [false, true]) {
    if (reload) await page.reload();
    await expect(panel).toHaveAttribute("data-open", "false");
    await expect(drawer).toHaveAttribute("data-open", "true");
  }

  // Claude answers in the Lab and the library: elsewhere the panel leaves its place to the page.
  // The reloaded page listens to the keys once it knows the universe.
  await expect(nav.getByRole("link", { name: "Bibliothèque" })).toBeVisible();
  await page.keyboard.press("Control+j");
  await expect(panel).toHaveAttribute("data-open", "false");
  await nav.getByRole("link", { name: "Bibliothèque" }).click();
  await expect(panel).toHaveAttribute("data-open", "true");
  await expect(page.getByTestId("claude-resize")).toHaveAttribute("aria-valuenow", "368");
  await expect(panel).toContainText("Claude · Bibliothèque");
});

test("the top bar shows the universe, what is left to spend and the activity", async ({ page }) => {
  await withoutPastJobs(page);
  const switcher = page.getByTestId("universe-switcher");
  await expect(switcher).toContainText("Moon Laundromat");
  await switcher.click();
  await expect(page.getByRole("menuitemradio", { name: "Moon Laundromat" })).toHaveAttribute(
    "aria-checked",
    "true",
  );
  await page.getByRole("menuitem", { name: "Nouvel univers" }).click();
  await expect(page).toHaveURL(/\/welcome$/);

  // No exploration on screen: Claude's panel offers no mode, there is nothing to apply it to.
  await expect(page.getByTestId("mode-switcher")).toHaveCount(0);

  const pill = page.getByTestId("budget-pill");
  await expect(pill).toHaveText(/^Reste aujourd’hui\s*\d+,\d\d\s\$$/);
  await pill.click();
  const detail = page.getByRole("dialog", { name: "Détail du budget" });
  await expect(detail).toContainText("Creative Lab");
  await expect(detail).toContainText(/\/ 30\s\$/);
  await expect(detail).toContainText(/\/ 150\s\$/);
  await expect(detail).toContainText("confirmation");
  await page.keyboard.press("Escape");

  await expect(page.getByTestId("jobs-indicator")).toHaveText("Activité");
  await expect(page.getByTestId("jobs-summary")).toHaveText("Rien en cours");
});

test("old URLs redirect permanently to the new spaces", async ({ page }) => {
  const redirects: [string, string][] = [
    ["/u/moon-laundromat/canon", "/u/moon-laundromat/library"],
    ["/u/moon-laundromat/canon/mira", "/u/moon-laundromat/library/mira"],
    ["/review", "/inbox?tab=takes"],
    ["/change-sets", "/inbox?tab=canon"],
    ["/u/moon-laundromat/story", "/u/moon-laundromat/world?tab=story"],
    ["/u/moon-laundromat/rules", "/u/moon-laundromat/world?tab=rules"],
  ];
  for (const [from, to] of redirects) {
    const response = await page.request.get(from, { maxRedirects: 0 });
    expect(response.status(), from).toBe(308);
    expect(response.headers()["location"], from).toBe(to);
  }
  await page.goto("/u/moon-laundromat/canon/mira");
  await expect(page).toHaveURL(/\/u\/moon-laundromat\/library\/mira$/);
  await expect(page.getByRole("heading", { name: "Mira" })).toBeVisible();
  await page.goto("/review");
  // The takes' queue comes with the production: the images are shown meanwhile.
  await expect(page.getByTestId("inbox-tab")).toHaveAttribute("data-tab", "references");
});

test("the frame has no serious accessibility violation", async ({ page }) => {
  await expect(page.getByTestId("budget-pill")).toContainText("Reste aujourd’hui");
  const results = await new AxeBuilder({ page }).analyze();
  const serious = results.violations
    .filter((v) => v.impact === "serious" || v.impact === "critical")
    .map((v) => ({ id: v.id, nodes: v.nodes.map((n) => n.target.join(" ")) }));
  expect(serious).toEqual([]);
});
