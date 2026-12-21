import { expect, test } from "@playwright/test";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
import { login } from "./helpers";

// S17 Costs (ST-12) on the seeded Moon Laundromat universe: a generation launched in the Lab
// shows on the page with its estimate, its settlement and what that settlement rests on, and
// the totals equal the ledger itself (GET /dev/cost-ledger).

test.beforeEach(async ({ page }) => {
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
});

test("a Lab generation appears on the Costs page with its estimate, settlement and basis", async ({
  page,
}) => {
  test.setTimeout(120_000);
  const since = new Date(Date.now() - 60_000).toISOString();

  await page.goto("/u/moon-laundromat/lab");
  await page.getByTestId("lab-new").click();
  await page.getByRole("menuitem", { name: "Exploration libre" }).click();
  await expect(page).toHaveURL(/\/u\/moon-laundromat\/lab\/[0-9a-f-]{36}$/);
  await page.getByRole("textbox", { name: "Prompt" }).click();
  await page.keyboard.type("une laverie sur la lune, au petit matin");
  await expect(page.getByTestId("launch")).toBeEnabled();
  await page.getByTestId("launch").click();
  const group = page.getByTestId("generation-group").first();
  await expect(group).toHaveAttribute("data-status", "completed", { timeout: 60_000 });
  const generationId = (await group.getAttribute("data-generation-id"))!;

  await page.goto("/costs");
  await expect(page.getByRole("heading", { name: "Coûts", level: 1 })).toBeVisible();
  const row = page.locator(`[data-testid="cost-row"][data-generation-id="${generationId}"]`);
  await expect(row).toBeVisible();
  await expect(row.locator('[data-slot="cost-chip"][data-state="estimate"]')).toContainText("0,00");
  await expect(row.locator('[data-slot="cost-chip"][data-state="settled"]')).toContainText("0,00");
  // A fake back end: the settlement says it rests on no paid call.
  await expect(row.locator('[data-basis="fake"]')).toHaveText("Test, gratuit");

  // The breakdown follows the URL; the model of the generation is listed.
  await page.getByRole("tab", { name: "Exploration" }).click();
  await expect(page).toHaveURL(/[?&]by=exploration/);
  await page.getByRole("tab", { name: "Modèle" }).click();
  await expect(page.getByTestId("cost-groups")).toContainText("fake.image");

  // The spent total equals the ledger's own sum over the same generations.
  const ledger = await (await page.request.get(`/api/v1/dev/cost-ledger?since=${since}`)).json();
  expect(Number(ledger.settled_usd)).toBe(0);
  await expect(page.getByTestId("cost-kpi-spent")).toContainText("0,00");

  // Nothing was settled at a wrong rate; without a fal key the price check says why.
  await expect(page.getByTestId("cost-corrections-none")).toBeVisible();
  await page.getByRole("button", { name: "Vérifier auprès de fal" }).click();
  await expect(page.getByTestId("price-check").getByRole("alert")).toContainText("FAL_KEY");
});
