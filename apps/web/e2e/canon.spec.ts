import { expect, test } from "@playwright/test";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
import { capsuleItem, routeCapsule, routeSolidImages } from "./fixtures";
import { login } from "./helpers";

// The API runs on a database seeded with config/demo/moon_laundromat.yaml:
// Mira hurts her left hand in episode 12, scene 3.

test.beforeEach(async ({ page }) => {
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
});

test("the home page lists the universes and leads to their library", async ({ page }) => {
  const card = page.getByTestId("universe-card").filter({ hasText: "Moon Laundromat" });
  await card.getByRole("link").click();
  await expect(page).toHaveURL(/\/u\/moon-laundromat\/library$/);

  await page.getByLabel("Rechercher une entité").fill("mir");
  await expect(page.getByRole("link", { name: /Gus/ })).toHaveCount(0);
  await page.getByRole("link", { name: /Mira/ }).click();
  await expect(page).toHaveURL(/\/u\/moon-laundromat\/library\/mira$/);
  await expect(page.getByRole("heading", { name: "Mira" })).toBeVisible();
});

test("Mira's state changes between episode 11 and episode 12", async ({ page }) => {
  await page.goto("/u/moon-laundromat/library/mira");
  const slider = page.getByLabel("Épisode");
  const state = page.getByTestId("entity-state");
  const conditions = page.getByTestId("entity-conditions");

  // Defaults to the last episode in her history.
  await expect(page.getByTestId("story-time-value")).toHaveText("12");
  await expect(conditions).toContainText("bandage (hand, gauche)");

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

  await expect(page.getByTestId("entity-history")).toContainText("Condition ajoutée : bandage");
});

test("anchors are flagged in the capsule grid", async ({ page }) => {
  const asset = "22222222-2222-4222-8222-222222222222";
  await routeCapsule(page, [
    capsuleItem({ id: "11111111-1111-4111-8111-111111111111", assetId: asset }),
    capsuleItem({ id: "11111111-1111-4111-8111-111111111112", assetId: asset, anchor: true }),
  ]);
  await routeSolidImages(page, {});
  await page.goto("/u/moon-laundromat/library/mira");
  const items = page.getByTestId("capsule-item");
  await expect(items).toHaveCount(2);
  // Anchors come first and carry the badge.
  await expect(items.first()).toHaveAttribute("data-anchor", "true");
  await expect(items.first()).toContainText("Ancre");
  await expect(items.last()).toHaveAttribute("data-anchor", "false");
  await expect(items.last()).not.toContainText("Ancre");
});
