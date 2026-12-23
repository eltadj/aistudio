import { expect, test } from "@playwright/test";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
import { capsuleItem, routeCapsule, routeSolidImages } from "./fixtures";
import { chooseUniverse, login } from "./helpers";

// The API runs on a database seeded with config/demo/moon_laundromat.yaml:
// Mira hurts her left hand in episode 12, scene 3.

test.beforeEach(async ({ page }) => {
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
});

test("the universe chosen on the home page leads to its library", async ({ page }) => {
  await chooseUniverse(page, "Moon Laundromat");
  await page
    .getByRole("navigation", { name: "Navigation principale" })
    .getByRole("link", { name: "Bibliothèque", exact: true })
    .click();
  await expect(page).toHaveURL(/\/u\/moon-laundromat\/library$/);

  await expect(page.getByRole("link", { name: /Gus/ })).toBeVisible();
  await page.getByLabel("Rechercher une entité").fill("mir");
  await expect(page).toHaveURL(/\/library\?q=mir$/);
  await expect(page.getByRole("link", { name: /Gus/ })).toHaveCount(0);
  await page.getByRole("link", { name: /Mira/ }).click();
  await expect(page).toHaveURL(/\/u\/moon-laundromat\/library\/mira$/);
  await expect(page.getByRole("heading", { name: "Mira" })).toBeVisible();
});

// M2-05's canon checks, now from the tabs of the entity sheet (U1-07).
test("Mira's state changes between episode 11 and episode 12", async ({ page }) => {
  await page.goto("/u/moon-laundromat/library/mira");
  await page.getByRole("tab", { name: "État dans le temps" }).click();
  await expect(page).toHaveURL(/\/library\/mira\?tab=state$/);
  const slider = page.getByRole("slider", { name: "Épisode" });
  const state = page.getByTestId("entity-state");
  const conditions = page.getByTestId("entity-conditions");

  // Defaults to the last episode in her history: 12, or later once an episode with her is
  // published on this database.
  await expect(async () => {
    const last = Number(await page.getByTestId("story-time-value").textContent());
    expect(last).toBeGreaterThanOrEqual(12);
  }).toPass();

  await slider.fill("11");
  await expect(state).toContainText("État à la fin de l'épisode 11");
  await expect(state).toHaveAttribute("aria-busy", "false");
  await expect(conditions).toHaveText("Aucune condition");

  await slider.fill("12");
  await expect(state).toContainText("État à la fin de l'épisode 12");
  await expect(state).toHaveAttribute("aria-busy", "false");
  await expect(conditions).toContainText("bandage (hand, gauche)");

  // The tick buttons jump to the episodes where she changed.
  await page.getByRole("button", { name: "ép. 1", exact: true }).click();
  await expect(page.getByTestId("story-time-value")).toHaveText("1");
  await expect(state).toContainText("yellow-raincoat");

  await page.getByRole("tab", { name: "Historique" }).click();
  await expect(page.getByTestId("entity-history")).toContainText("Condition ajoutée : bandage");
});

test("anchors are flagged in the capsule grid", async ({ page }) => {
  const asset = "22222222-2222-4222-8222-222222222222";
  await routeCapsule(page, [
    capsuleItem({ id: "11111111-1111-4111-8111-111111111111", assetId: asset }),
    capsuleItem({ id: "11111111-1111-4111-8111-111111111112", assetId: asset, anchor: true }),
  ]);
  await routeSolidImages(page, {});
  await page.goto("/u/moon-laundromat/library/mira?tab=references");
  await expect(page.getByRole("tab", { name: "Références" })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  const items = page.getByTestId("gallery-item");
  await expect(items).toHaveCount(2);
  // Anchors come first and carry the badge.
  await expect(items.first()).toContainText("Officielle");
  await expect(items.first()).toContainText("officielle · 0° · yellow-raincoat");
  await expect(items.last()).not.toContainText("Officielle");
});
