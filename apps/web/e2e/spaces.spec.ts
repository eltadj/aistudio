import { expect, test, type Page } from "@playwright/test";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
import { chooseUniverse, login } from "./helpers";
import { displayedSize } from "./media";

// The spaces of ST-21 that led nowhere before: the World Engine shows the canon, « Nouveau » in
// the library starts a journey, and an entry waiting for the canon is approved from « À valider ».

async function api<T>(page: Page, path: string): Promise<T> {
  const response = await page.request.get(path);
  expect(response.ok(), path).toBe(true);
  return (await response.json()) as T;
}
const post = (page: Page, path: string, data: unknown) =>
  page.request.post(path, { data, headers: { "Idempotency-Key": crypto.randomUUID() } });

test.beforeEach(async ({ page }) => {
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
});

test("the World Engine shows the canon in images, its story, its rules and its art direction", async ({
  page,
}) => {
  await page.goto("/u/moon-laundromat/world");
  const tab = page.getByTestId("world-tab");
  await expect(tab.getByTestId("entity-card").filter({ hasText: "Mira" })).toBeVisible();
  const image = tab
    .getByTestId("entity-card")
    .filter({ hasText: "Mira" })
    .getByTestId("entity-card-image");
  expect((await displayedSize(image)).height).toBeGreaterThan(250);

  const tabs = page.getByRole("navigation", { name: "World Engine" });
  await tabs.getByRole("link", { name: "Histoire" }).click();
  await expect(tab).toHaveAttribute("data-tab", "story");
  await expect(tab.getByTestId("story-thread").first()).toContainText("red sock vanishes");
  await tab.locator('[data-testid="map-episode"][data-episode="0"]').click();
  await expect(page).toHaveURL(/tab=story&episode=0$/);
  await expect(tab.getByTestId("chronology").getByRole("heading")).toHaveText(
    "Avant le premier épisode",
  );
  await expect(tab.getByTestId("world-event").first()).toContainText("Création");
  await tabs.getByRole("link", { name: "Règles" }).click();
  await expect(
    tab.getByTestId("world-rule").filter({ hasText: "Gus rolls on wheels" }),
  ).toHaveCount(1);
  await tabs.getByRole("link", { name: "Direction artistique" }).click();
  await expect(tab).toContainText("lunar colony");
  // Nothing on these screens speaks of the development plan.
  for (const path of ["world", "production", "library"]) {
    await page.goto(`/u/moon-laundromat/${path}`);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await expect(page.locator("#main")).not.toContainText(/jalon|\b[LMU]\d-\d\d/);
  }
});

test("a draft proposed for the canon is approved from « À valider », then leaves the queue", async ({
  page,
}) => {
  const suffix = Date.now().toString(36);
  const universe = { slug: `canon-${suffix}`, name: `Canon ${suffix}` };
  expect((await post(page, "/api/v1/universes", universe)).status()).toBe(201);
  const { items } = await api<{ items: { id: string; slug: string }[] }>(
    page,
    "/api/v1/universes?limit=200",
  );
  const universeId = items.find((u) => u.slug === universe.slug)!.id;
  // A place with one approved reference: an image of the demo universe.
  const demo = items.find((u) => u.slug === "moon-laundromat")!.id;
  const mira = (
    await api<{ items: { name: string; thumbnail_asset_id: string }[] }>(
      page,
      `/api/v1/universes/${demo}/entities?limit=50`,
    )
  ).items.find((e) => e.name === "Mira")!;
  const draft = (await (
    await post(page, `/api/v1/universes/${universeId}/drafts`, {
      kind: "location",
      name: "Le quai",
    })
  ).json()) as { entity: { id: string } };
  const named = await page.request.patch(`/api/v1/entities/${draft.entity.id}`, {
    data: { slug: "le-quai" },
  });
  expect(named.ok(), await named.text()).toBe(true);
  const reference = await post(page, `/api/v1/entities/${draft.entity.id}/capsule`, {
    asset_id: mira.thumbnail_asset_id,
    role: "plate",
    approve: true,
  });
  expect(reference.ok(), await reference.text()).toBe(true);
  const proposed = await post(page, `/api/v1/entities/${draft.entity.id}/canonize`, {
    branch: "main",
    at: { ir_version: "1", episode: 0, scene: 0, beat: 0, shot: 0 },
  });
  expect(proposed.ok(), await proposed.text()).toBe(true);

  await page.reload();
  await chooseUniverse(page, universe.name);
  await expect(page.getByTestId("inbox-count")).toHaveText("1");
  await page.getByTestId("to-validate-canon").getByRole("link").click();
  await expect(page).toHaveURL(/\/inbox\?tab=canon$/);
  const proposal = page.getByTestId("canon-proposal");
  await expect(page.getByTestId("review-title")).toHaveText("Le quai veut entrer au canon");
  await expect(
    proposal.getByRole("list", { name: "Références qui l’accompagnent" }).locator("img"),
  ).toHaveAttribute("src", new RegExp(mira.thumbnail_asset_id));
  await page.getByTestId("approve-proposal").click();
  await expect(page.getByTestId("review-said")).toHaveText("Le quai est au canon");
  await expect(page.getByTestId("inbox-empty")).toBeVisible();
  await expect(page.getByTestId("inbox-count")).toHaveCount(0);
  const { entity } = await api<{ entity: { lifecycle: string } }>(
    page,
    `/api/v1/entities/${draft.entity.id}`,
  );
  expect(entity.lifecycle).toBe("canonical");
});

test("« Nouveau » in the library opens the journey of a place", async ({ page }) => {
  await page.goto("/u/moon-laundromat/library");
  await page.getByTestId("library-new").click();
  await page.getByRole("menuitem", { name: "Lieu" }).click();
  await expect(page).toHaveURL(/\/u\/moon-laundromat\/lab\/[0-9a-f-]{36}\?step=2$/);
  // Left as it was: the draft made by this test goes to the archive.
  const id = page.url().match(/lab\/([0-9a-f-]{36})/)![1]!;
  const { entity_id } = await api<{ entity_id: string }>(page, `/api/v1/explorations/${id}`);
  await page.request.patch(`/api/v1/explorations/${id}`, { data: { status: "archived" } });
  await post(page, `/api/v1/entities/${entity_id}/archive`, {});
});
