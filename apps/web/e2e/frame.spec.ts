import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
import { login } from "./helpers";

// The permanent frame (docs/plan.md 17.3, U1-02) on the seeded "Moon Laundromat" universe.

const SPACES: [label: string, key: string, path: RegExp, heading: string | RegExp][] = [
  ["Lab", "l", /\/u\/moon-laundromat\/lab$/, "Creative Lab"],
  ["Bibliothèque", "b", /\/u\/moon-laundromat\/library$/, "Bibliothèque"],
  ["Univers", "u", /\/u\/moon-laundromat\/world$/, "Univers"],
  ["Production", "p", /\/u\/moon-laundromat\/production$/, "Production"],
  ["Validation", "v", /\/inbox$/, "Validation"],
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

/** The drawer reads the universe's recent jobs (GET /jobs, ST-02): show it empty. */
async function withoutPastJobs(page: Page) {
  await page.route("**/api/v1/jobs*", (route) => route.fulfill({ json: [] }));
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
  await expect(rail(page).getByRole("link", { name: "Lab", exact: true })).toBeVisible();
  for (const [label, key, path, heading] of SPACES) {
    await page.keyboard.press("g");
    await page.keyboard.press(key);
    await expectSpace(page, label, path, heading);
  }
});

test("⌘K opens the palette; keys typed in a field are not shortcuts", async ({ page }) => {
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

test("the Claude panel, the drawer and the rail keep their state", async ({ page }) => {
  await withoutPastJobs(page);
  const panel = page.getByTestId("chat-panel");
  const drawer = page.locator("#jobs-drawer");
  const nav = rail(page);
  await expect(panel).toHaveAttribute("data-open", "true");
  await expect(panel).toContainText("Claude");

  // Resize from the keyboard: ArrowLeft widens the panel.
  const handle = page.getByTestId("claude-resize");
  await handle.focus();
  for (let i = 0; i < 3; i += 1) await page.keyboard.press("ArrowLeft");
  await expect(handle).toHaveAttribute("aria-valuenow", "400");

  await page.getByRole("button", { name: "Replier le panneau Claude" }).click();
  await expect(panel).toHaveAttribute("data-open", "false");
  await page.getByTestId("jobs-indicator").click();
  await expect(drawer).toHaveAttribute("data-open", "true");
  await expect(drawer).toContainText("Les générations lancées apparaissent ici");
  await page.getByRole("button", { name: "Replier la navigation" }).click();
  await expect(nav).toHaveAttribute("data-collapsed", "true");

  // Client navigation, then a full reload: nothing moves.
  await nav.getByRole("link", { name: "Production" }).click();
  await expect(page).toHaveURL(/\/production$/);
  for (const reload of [false, true]) {
    if (reload) await page.reload();
    await expect(panel).toHaveAttribute("data-open", "false");
    await expect(drawer).toHaveAttribute("data-open", "true");
    await expect(nav).toHaveAttribute("data-collapsed", "true");
  }

  await page.keyboard.press("Control+j");
  await expect(panel).toHaveAttribute("data-open", "true");
  await expect(page.getByTestId("claude-resize")).toHaveAttribute("aria-valuenow", "400");
  await expect(panel).toContainText("Claude · Production");
});

test("the top bar shows the universe, the mode, the budget and the jobs", async ({ page }) => {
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

  // No exploration or episode on screen: the mode has nothing to apply to.
  const modes = page.getByTestId("mode-switcher").getByRole("radio");
  await expect(modes).toHaveCount(3);
  for (const mode of await modes.all()) await expect(mode).toBeDisabled();

  const pill = page.getByTestId("budget-pill");
  await expect(pill).toContainText("Lab");
  await expect(pill).toContainText("/30 $");
  await expect(pill).toContainText("Jour");
  await expect(pill).toContainText("/150 $");
  await pill.click();
  const detail = page.getByRole("dialog", { name: "Détail du budget" });
  await expect(detail).toContainText("Creative Lab");
  await expect(detail).toContainText("confirmation");
  await page.keyboard.press("Escape");

  await expect(page.getByTestId("jobs-indicator")).toHaveText("Aucun job");
  await expect(page.getByTestId("jobs-summary")).toHaveText("Aucun job en cours");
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
  await expect(page.getByTestId("inbox-tab")).toHaveAttribute("data-tab", "takes");
});

test("the frame has no serious accessibility violation", async ({ page }) => {
  await expect(page.getByTestId("budget-pill")).toContainText("Lab");
  const results = await new AxeBuilder({ page }).analyze();
  const serious = results.violations
    .filter((v) => v.impact === "serious" || v.impact === "critical")
    .map((v) => ({ id: v.id, nodes: v.nodes.map((n) => n.target.join(" ")) }));
  expect(serious).toEqual([]);
});
