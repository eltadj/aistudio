import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
import { login } from "./helpers";

// L2-11 (S11): every output of a universe, found again by what it is about, kept or rejected
// several at once, compared, and « Plus comme celle-ci » (the same character first).

interface Output {
  id: string;
  asset: { id: string; sha256: string };
}

const head = () => ({ "Idempotency-Key": crypto.randomUUID() });

async function post<T>(page: Page, path: string, data: object): Promise<T> {
  const r = await page.request.post(`/api/v1${path}`, { data, headers: head() });
  expect(r.ok(), `${path}: ${await r.text()}`).toBe(true);
  return (await r.json()) as T;
}

async function images(page: Page, explorationId: string, spec: object): Promise<Output[]> {
  const { id } = await post<{ id: string }>(page, "/generations", {
    exploration_id: explorationId,
    spec_draft: {
      operator: "generate",
      media: "image",
      backend_id: "fake.image",
      params: { size: "832x1216" },
      ...spec,
    },
    confirm_usd: 5,
  });
  let outputs: Output[] = [];
  await expect
    .poll(
      async () => {
        const r = await page.request.get(`/api/v1/generations/${id}`);
        outputs = ((await r.json()) as { outputs: Output[] }).outputs;
        return outputs.length;
      },
      { timeout: 60_000 },
    )
    .toBeGreaterThan(0);
  return outputs;
}

/** A character of the universe: a first image, then `n` that take it as their reference. */
async function made(page: Page, universeId: string, title: string, n: number) {
  const { id, entity_id } = await post<{ id: string; entity_id: string }>(
    page,
    `/universes/${universeId}/explorations`,
    { kind: "character", title },
  );
  const [first] = await images(page, id, { prompt: `${title}, debout`, n_outputs: 1 });
  const item = {
    asset_id: first!.asset.id,
    sha256: first!.asset.sha256,
    media: "image",
    role: "identity",
    label: title,
    reason: "La même personne",
  };
  const others = await images(page, id, {
    prompt: `${title}, sous la pluie`,
    n_outputs: n,
    references: [{ item, source: "manual", scope: "temporary" }],
  });
  return { id, entity_id, outputs: [first!, ...others] };
}

const items = (page: Page) => page.getByTestId("gallery-item");
const bar = (page: Page) => page.getByTestId("gallery-bar");

test("find, sort and compare everything a universe holds", async ({ page }, info) => {
  test.setTimeout(150_000);
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
  const suffix = `${Date.now().toString(36)}${Math.floor(Math.random() * 1296).toString(36)}`;
  const slug = `galerie-${suffix}`;
  const universe = await post<{ id: string }>(page, "/universes", {
    slug,
    name: `Galerie ${suffix}`,
  });

  // Nothing yet: the page says what will come, and leads to the Lab.
  await page.goto(`/u/${slug}/library`);
  await page.getByRole("link", { name: "Galerie", exact: true }).click();
  await expect(page).toHaveURL(new RegExp(`/u/${slug}/library/gallery$`));
  await expect(page.getByTestId("gallery-empty")).toContainText("se retrouve ici");

  const arthur = await made(page, universe.id, "Arthur", 2);
  const zoe = await made(page, universe.id, "Zoé", 1);
  // The new images arrive by themselves.
  await expect(items(page)).toHaveCount(5);
  await expect(page.getByTestId("gallery-status")).toContainText("5 créations");

  // Who: the entities of the universe, in the menu; the filter lives in the URL.
  await page.getByTestId("gallery-who").click();
  await page.getByTestId("gallery-option").filter({ hasText: "Zoé" }).click();
  await page.keyboard.press("Escape");
  await expect(items(page)).toHaveCount(2);
  await expect(page).toHaveURL(new RegExp(`entity=${zoe.entity_id}`));
  await page.getByTestId("gallery-clear").click();
  await expect(items(page)).toHaveCount(5);

  // Two images kept at once; the filter finds them again.
  await items(page).nth(0).click();
  await items(page)
    .nth(4)
    .click({ modifiers: ["ControlOrMeta"] });
  await expect(bar(page)).toContainText("2 choisies");
  await page.getByTestId("gallery-keep").click();
  await expect(items(page).nth(0)).toContainText("Gardée");
  await expect(items(page).nth(4)).toContainText("Gardée");

  // The two of them, side by side, from the same selection.
  await page.getByTestId("gallery-compare").click();
  await expect(page.getByTestId("viewer-compare")).toBeVisible();
  await page.keyboard.press("Escape");
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);

  await page.getByTestId("gallery-state").filter({ hasText: "Gardées" }).click();
  await expect(items(page)).toHaveCount(2);
  await expect(bar(page)).toHaveCount(0);

  // These filters are kept under a name, and come back in one click.
  await page.getByTestId("gallery-save").click();
  await page.getByLabel("Nom de ces filtres").fill("Les gardées");
  await page.getByRole("button", { name: "Enregistrer", exact: true }).click();
  const chip = page
    .getByTestId("saved-filter")
    .getByRole("button", { name: "Les gardées", exact: true });
  await expect(chip).toHaveAttribute("aria-pressed", "true");
  await page.screenshot({ path: info.outputPath("gallery-filtered.png") });
  await page.getByTestId("gallery-clear").click();
  await expect(items(page)).toHaveCount(5);
  await page.reload();
  await chip.click();
  await expect(items(page)).toHaveCount(2);
  await page.getByRole("button", { name: "Oublier « Les gardées »" }).click();
  await expect(page.getByTestId("saved-filter")).toHaveCount(0);
  await page.getByTestId("gallery-clear").click();

  // A rejected image leaves the view, and is found under « Rejetées ».
  const rejected = arthur.outputs[1]!.id;
  const at = async () =>
    items(page).evaluateAll((all) => all.map((n) => n.querySelector("img")?.getAttribute("src")));
  await expect(items(page)).toHaveCount(5);
  expect(new Set(await at()).size).toBe(5);
  await page.request.patch(`/api/v1/generation-outputs/${rejected}`, {
    data: { state: "rejected" },
  });
  await page.reload();
  await expect(items(page)).toHaveCount(4);

  // « Plus comme celle-ci » from one of Arthur's: his other image first, then Zoé's.
  const source = arthur.outputs[0]!.id;
  await page.goto(`/u/${slug}/library/gallery?like=${source}`);
  const panel = page.getByTestId("gallery-like-panel");
  await expect(panel).toContainText("Arthur, debout");
  await expect(panel).not.toContainText("Recherche…");
  if (await page.getByTestId("gallery-read").isVisible()) {
    await page.getByTestId("gallery-read").click();
  }
  await expect(items(page)).toHaveCount(3);
  await expect(items(page).nth(0)).toContainText("Arthur");
  await expect(items(page).nth(1)).toContainText("Zoé");
  await page.screenshot({ path: info.outputPath("gallery-like.png") });
  const axe = await new AxeBuilder({ page }).include("main").analyze();
  expect(axe.violations.map((v) => `${v.id}: ${v.nodes[0]?.html}`)).toEqual([]);

  // Its origin: the exploration in the Lab, open on that image.
  await page.getByTestId("gallery-like-close").click();
  await items(page).nth(0).click();
  await page.getByTestId("gallery-origin").click();
  await expect(page).toHaveURL(/\/lab\/[0-9a-f-]{36}/);
});
