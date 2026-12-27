import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
import { login } from "./helpers";

// « Comptes de diffusion » (D-03, ADR 0025): where the episodes can go, on played networks.

test.beforeEach(async ({ page }) => {
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
});
test.afterEach(({ page }) => page.unrouteAll({ behavior: "ignoreErrors" }));

test("from the account menu to the accounts of the five networks", async ({ page }) => {
  await page.getByRole("button", { name: /^Compte/ }).click();
  await page.getByRole("menuitem", { name: "Comptes de diffusion" }).click();
  await expect(page.getByRole("heading", { name: "Comptes de diffusion", level: 1 })).toBeVisible();
  await expect(page.getByTestId("distribution-played")).toBeVisible();
  await page.getByTestId("check-accounts").click();
  await expect(page.getByText("Les comptes sont à jour.")).toBeVisible();
  for (const [network, name] of [
    ["tiktok", "@studio.demo"],
    ["instagram", "@studio.demo"],
    ["youtube", "Studio Démo"],
    ["facebook", "Studio Démo (Page)"],
    ["x", "@studiodemo"],
  ] as const) {
    const account = page.getByTestId(`network-${network}`).getByTestId("account");
    await expect(account).toContainText(name);
    await expect(account).toContainText("Connecté");
  }
  await expect(page.getByTestId("service-buffer")).toContainText("TikTok, Instagram et X");
  await expect(page.getByTestId("service-buffer")).toContainText(/demandes restantes sur/);
  await page.reload();
  await expect(page.getByTestId("account")).toHaveCount(5);
  const axe = await new AxeBuilder({ page }).include('[data-testid="accounts-screen"]').analyze();
  expect(axe.violations).toEqual([]);
});

test("a network that closed its access says what to do", async ({ page }) => {
  await page.route("**/api/v1/distribution", async (route) => {
    const read = await (await route.fetch()).json();
    const youtube = {
      id: "0190cafe-0000-7000-8000-000000000001",
      network: "youtube",
      service: "zernio",
      name: "Le Phare",
      url: null,
      state: "reconnect",
      said: "invalid_grant",
      checked_at: new Date().toISOString(),
    };
    await route.fulfill({ json: { ...read, accounts: [youtube] } });
  });
  await page.goto("/accounts");
  const row = page.getByTestId("network-youtube");
  await expect(row).toContainText("À reconnecter");
  await expect(row).toContainText("Reconnectez-le chez Zernio, puis vérifiez ici.");
  await expect(row.getByText("invalid_grant")).toBeHidden(); // a technical detail, folded
  await expect(page.getByTestId("network-facebook")).toContainText(
    "Connectez-le chez Zernio, puis vérifiez.",
  );
});

test("before the keys, the steps to follow", async ({ page }) => {
  await page.route("**/api/v1/distribution", async (route) => {
    const read = await (await route.fetch()).json();
    const services = read.services.map((s: object) => ({
      ...s,
      ready: false,
      played: false,
      checked_at: null,
      quota: null,
    }));
    await route.fulfill({ json: { ...read, services, accounts: [] } });
  });
  await page.goto("/accounts");
  await expect(page.getByTestId("check-accounts")).toHaveCount(0);
  await expect(page.getByTestId("service-setup")).toHaveCount(2);
  await expect(page.getByText("ZERNIO_API_KEY")).toBeHidden();
  await expect(page.getByTestId("network-tiktok")).toContainText("En attente de Buffer.");
});
