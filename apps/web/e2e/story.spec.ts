import { AxeBuilder } from "@axe-core/playwright";
import { expect, type Locator, test } from "@playwright/test";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
import { castUniverse, get, post } from "./episodes";
import { login } from "./helpers";
import { displayedSize } from "./media";

// The story of a universe (S12, M7-04): its open threads and the versions of each one on a map,
// and a change of the canon read as a before and an after, then approved in « À valider ».

test.beforeEach(async ({ page }) => {
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
});
test.afterEach(({ page }) => page.unrouteAll({ behavior: "ignoreErrors" }));

const cell = (row: Locator, headers: string[], episode: string) =>
  row.locator("td").nth(headers.findIndex((h) => h.startsWith(episode)));

test("the map says which threads are open and from when a version is in force; a change of the canon is approved from its before and after", async ({
  page,
}) => {
  const universe = await castUniverse(page, "carte");
  const at = (episode: number) => ({ ir_version: "1", episode, scene: 1, beat: 0, shot: 0 });
  const told = await post<{ status: string }>(page, "/change-sets", {
    universe_id: universe.id,
    summary: "Les deux premiers épisodes",
    ops: [
      { at: at(1), event: { type: "ThreadOpened", thread_id: "lamp", setup: "Qui allume ?" } },
      { at: at(1), event: { type: "ThreadOpened", thread_id: "key", setup: "Où est la clé ?" } },
      {
        at: at(1),
        subject_id: universe.zoe,
        event: { type: "OutfitChanged", outfit_slug: "cire-jaune" },
      },
      {
        at: at(2),
        event: { type: "ThreadPaidOff", thread_id: "key", payoff: "Sous le tapis." },
      },
    ],
  });
  expect(told.status).toBe("applied");
  // A new reference, then the version that holds it, from episode 2: it waits for a person.
  const added = universe.images[2]!;
  await post(page, `/entities/${universe.zoe}/capsule`, {
    asset_id: added,
    role: "view",
    approve: true,
  });
  const version = await post<{ id: string; status: string }>(
    page,
    `/entities/${universe.zoe}/capsule/versions`,
    { branch: "main", at: { ...at(2), scene: 0 } },
  );
  expect(version.status).toBe("awaiting_approval");

  // The open thread runs to the last episode; the closed one is folded away.
  await page.goto(`/u/${universe.slug}/world?tab=story`);
  const map = page.getByTestId("story-map");
  await expect(map).toContainText("1 fil ouvert");
  const threads = page.getByTestId("story-thread");
  await expect(threads).toHaveCount(1);
  await expect(threads).toContainText("Qui allume ?");
  await expect(threads).toContainText("ouvert à l’épisode 1");
  await page.getByTestId("closed-threads").click();
  await expect(threads.filter({ hasText: "Où est la clé ?" })).toHaveAttribute(
    "data-open",
    "false",
  );
  await expect(threads.filter({ hasText: "Où est la clé ?" })).toContainText("Sous le tapis.");

  const zoe = page.locator('[data-testid="map-row"][data-entity="zoe"]');
  const headers = await map.locator("thead th").allInnerTexts();
  await expect(cell(zoe, headers, "Avant").getByTestId("map-cell")).toHaveAttribute(
    "data-version",
    "1",
  );
  await expect(cell(zoe, headers, "Ép. 2").getByTestId("map-cell")).toHaveCount(0);

  // What happened to whom, in the episode picked on the map.
  await page.locator('[data-testid="map-episode"][data-episode="1"]').click();
  const chronology = page.getByTestId("chronology");
  await expect(chronology).toHaveAttribute("data-episode", "1");
  const dressed = chronology.locator('[data-testid="world-event"][data-type="OutfitChanged"]');
  await expect(dressed).toContainText("Zoé");
  await expect(dressed).toContainText("Tenue : cire jaune");
  const { violations } = await new AxeBuilder({ page }).include("#main").analyze();
  expect(violations).toEqual([]);

  // « À valider »: the version in force, the next one, and the image it adds.
  await page.goto("/inbox?tab=canon");
  const item = page.locator(`[data-testid="canon-proposal"][data-change-set-id="${version.id}"]`);
  const strip = page.locator(`[data-testid="inbox-item"][data-item-id="${version.id}"]`);
  if ((await strip.count()) > 0) await strip.click();
  await expect(item).toContainText("À partir de l’épisode 2");
  const change = item.getByTestId("canon-change");
  await expect(change.locator('[data-sign="before"]')).toContainText("(v1) depuis le début");
  await expect(change.locator('[data-sign="after"]')).toContainText("(v2)");
  const image = item.locator('[data-testid="version-images"] [data-sign="added"]');
  await expect(image).toHaveAttribute("data-asset-id", added);
  expect((await displayedSize(image.locator("img"))).height).toBeGreaterThan(100);
  await page.getByTestId("approve-proposal").click();
  await expect(page.getByTestId("review-said")).toBeVisible();
  expect((await get<{ status: string }>(page, `/change-sets/${version.id}`)).status).toBe(
    "applied",
  );

  // The map and the chronology show it, with its official image.
  await page.goto(`/u/${universe.slug}/world?tab=story&episode=2`);
  await expect(cell(zoe, headers, "Ép. 2").getByTestId("map-cell")).toHaveAttribute(
    "data-version",
    "2",
  );
  const face = page.getByTestId("version-face");
  await expect(face).toHaveAttribute("data-version", "2");
  await expect(face.locator("img")).toHaveAttribute("data-asset-id", universe.images[0]!);
  await face.getByRole("link", { name: "Voir les versions" }).click();
  await expect(page).toHaveURL(/\/library\/zoe\?tab=versions$/);
  await expect(page.getByTestId("capsule-version")).toHaveCount(2);
});
