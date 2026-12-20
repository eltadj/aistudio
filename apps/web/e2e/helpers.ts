import { type Page, expect } from "@playwright/test";

export async function login(page: Page, email: string) {
  await page.goto("/login");
  await page.getByLabel("E-mail").fill(email);
  await page.getByRole("button", { name: /Se connecter/ }).click();
}

/** Makes `name` the current universe from the top bar; home then shows it (S1, L2-10). */
export async function chooseUniverse(page: Page, name: string) {
  await page.getByTestId("universe-switcher").click();
  await page.getByRole("menuitemradio", { name }).click();
  await expect(page.getByTestId("home-universe")).toContainText(name);
}
