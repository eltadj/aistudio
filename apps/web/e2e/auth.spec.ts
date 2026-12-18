import { expect, test } from "@playwright/test";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";

async function login(page: import("@playwright/test").Page, email: string) {
  await page.goto("/login");
  await page.getByLabel("E-mail").fill(email);
  await page.getByRole("button", { name: /Se connecter/ }).click();
}

test("unauthenticated visitors are sent to the login page", async ({ page }) => {
  await page.goto("/");
  await expect(page).toHaveURL(/\/login/);
  await expect(page.getByRole("heading", { name: "AI Animation Studio" })).toBeVisible();
});

test("an allowlisted e-mail signs in and sees the console shell", async ({ page }) => {
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByRole("navigation", { name: "Navigation principale" })).toBeVisible();
  await expect(page.getByTestId("chat-panel")).toBeVisible();
  await expect(page.getByTestId("current-user")).toHaveText(E2E_ALLOWED_EMAIL);
  await expect(page.getByRole("heading", { name: "Univers et séries" })).toBeVisible();

  await page.getByRole("link", { name: "File de revue" }).click();
  await expect(page.getByRole("heading", { name: "File de revue" })).toBeVisible();

  await page.getByRole("button", { name: "Se déconnecter" }).click();
  await expect(page).toHaveURL(/\/login/);
  await page.goto("/");
  await expect(page).toHaveURL(/\/login/);
});

test("an e-mail outside the allowlist is refused", async ({ page }) => {
  await login(page, "intruder@example.com");
  await expect(page).toHaveURL(/\/login\?error=AccessDenied/);
  await expect(page.getByTestId("login-error")).toContainText("Accès refusé");
  await page.goto("/");
  await expect(page).toHaveURL(/\/login/);
});
