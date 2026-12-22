import { expect, test } from "@playwright/test";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
import { login } from "./helpers";

// A launch the server accepted shows at once (ST-21): « Lancement… » used to stay until every
// list had been read again, so one slow read made a launch already gone look stuck.

test("a launch shows at once even while the lists are slow to refresh", async ({ page }) => {
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
  await page.goto("/u/moon-laundromat/lab");
  await page.getByTestId("lab-new").click();
  await page.getByRole("menuitem", { name: "Exploration libre" }).click();
  await page.getByRole("textbox", { name: "Prompt" }).click();
  await page.keyboard.type("une rue sous la pluie");
  await expect(page.getByTestId("launch")).toBeEnabled({ timeout: 20_000 });

  // From here every read of the generations and of the budget takes 15 s.
  await page.route(/\/api\/v1\/(generations\?|budget)/, async (route) => {
    if (route.request().method() === "GET") await new Promise((done) => setTimeout(done, 15_000));
    await route.continue().catch(() => undefined); // the page may be gone by then
  });
  await page.getByTestId("launch").click();
  await expect(page.getByTestId("generation-group")).toHaveCount(1, { timeout: 4_000 });
  await expect(page.getByTestId("launch")).toHaveText("Générer", { timeout: 4_000 });
  await page.unrouteAll({ behavior: "ignoreErrors" });
});
