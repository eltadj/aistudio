import { expect, test } from "@playwright/test";
import type { components } from "@studio/ts-types/api";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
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
  // The demo seed has no media: serve a capsule so the grid can be checked.
  await page.route(/\/api\/v1\/entities\/[^/]+\/capsule(\?|$)/, (route) =>
    route.fulfill({
      json: {
        items: [
          capsuleItem("11111111-1111-4111-8111-111111111111", false),
          capsuleItem("11111111-1111-4111-8111-111111111112", true),
        ],
        next_cursor: null,
      },
    }),
  );
  await page.route(/\/api\/v1\/assets\/[^/]+\/content$/, (route) =>
    route.fulfill({ status: 404, body: "" }),
  );
  await page.goto("/u/moon-laundromat/library/mira");
  const items = page.getByTestId("capsule-item");
  await expect(items).toHaveCount(2);
  // Anchors come first and carry the badge.
  await expect(items.first()).toHaveAttribute("data-anchor", "true");
  await expect(items.first()).toContainText("Ancre");
  await expect(items.last()).toHaveAttribute("data-anchor", "false");
  await expect(items.last()).not.toContainText("Ancre");
});

function capsuleItem(id: string, anchor: boolean): components["schemas"]["CapsuleItemOut"] {
  const assetId = "22222222-2222-4222-8222-222222222222";
  return {
    id,
    entity_id: "00000000-0000-4000-8000-000000000001",
    role: anchor ? "anchor" : "view",
    status: "approved",
    is_anchor: anchor,
    tags: [],
    view_yaw: 0,
    view_pitch: 0,
    outfit_slug: "yellow-raincoat",
    embedding_model: null,
    approved_at: "2026-01-01T00:00:00Z",
    created_at: "2026-01-01T00:00:00Z",
    asset: {
      id: assetId,
      sha256: "0".repeat(64),
      kind: "image",
      mime: "image/png",
      bytes: 1,
      width: 512,
      height: 512,
      duration_ms: null,
      fps: null,
      thumbnail_asset_id: null,
      meta: {},
      created_at: "2026-01-01T00:00:00Z",
    },
  };
}
