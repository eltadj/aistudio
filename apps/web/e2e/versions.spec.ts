import { type Page, expect, test } from "@playwright/test";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
import { login } from "./helpers";

// L2-05: a reference added after the canon entry waits for a new version; the person publishes
// it, compares v1 with v2, then takes v1 up again as a draft without touching the story.

interface Output {
  id: string;
  asset: { id: string; sha256: string };
}

async function call<T>(page: Page, method: "post" | "get" | "patch", path: string, data?: unknown) {
  const r = await page.request[method](`/api/v1${path}`, {
    ...(data === undefined ? {} : { data }),
    headers: { "Idempotency-Key": crypto.randomUUID() },
  });
  expect(r.ok(), `${path}: ${await r.text()}`).toBe(true);
  return (await r.json()) as T;
}

async function generate(page: Page, explorationId: string, draft: object): Promise<Output[]> {
  const g = await call<{ id: string }>(page, "post", "/generations", {
    exploration_id: explorationId,
    spec_draft: {
      ir_version: "1",
      media: "image",
      operator: "generate",
      backend_id: "fake.image",
      n_outputs: 1,
      params: { size: "512x512" },
      ...draft,
    },
    confirm_usd: 10,
  });
  const read = () =>
    call<{ status: string; outputs: Output[] }>(page, "get", `/generations/${g.id}`);
  await expect.poll(async () => (await read()).status, { timeout: 60_000 }).toBe("completed");
  return (await read()).outputs;
}

/** A character of the canon (v1: one official image, one view), and an image not in v1. */
async function canonical(page: Page) {
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
  const slug = `ver-${Date.now().toString(36)}${Math.floor(Math.random() * 1296).toString(36)}`;
  const universe = await call<{ id: string }>(page, "post", "/universes", { slug, name: slug });
  const x = await call<{ id: string; entity_id: string }>(
    page,
    "post",
    `/universes/${universe.id}/explorations`,
    { kind: "character", title: "Arthur" },
  );
  const images = await generate(page, x.id, { prompt: "Arthur, night guard", n_outputs: 3 });
  const keep = (output: Output, role: string) =>
    call(page, "post", `/generation-outputs/${output.id}/promote`, { role, approve: true });
  await keep(images[0]!, "anchor");
  await keep(images[1]!, "view");
  await call(page, "patch", `/entities/${x.entity_id}`, { name: "Arthur Penn", slug: "arthur" });
  const entry = await call<{ change_set: { id: string } }>(
    page,
    "post",
    `/entities/${x.entity_id}/canonize`,
    {},
  );
  await call(page, "post", `/change-sets/${entry.change_set.id}/approve`, {});
  return { slug, universe, entityId: x.entity_id, explorationId: x.id, images, keep };
}

test("a new version is published from an episode, compared with the first, and the first restored", async ({
  page,
}) => {
  const { slug, entityId, images, keep } = await canonical(page);
  const [official, front, side] = images as [Output, Output, Output];
  await page.goto(`/u/${slug}/library/arthur?tab=versions`);
  const versions = page.getByTestId("capsule-version");
  await expect(versions).toHaveCount(1);
  await expect(versions.first()).toContainText("Version 1");
  await expect(page.getByTestId("next-version")).toBeHidden();
  await expect(page.getByTestId("version-comparison")).toBeHidden();

  // A reference validated since: the references tab says the story still has v1.
  await keep(side, "view");
  await page.goto(`/u/${slug}/library/arthur?tab=references`);
  const notice = page.getByTestId("version-notice");
  await expect(notice).toContainText("L’histoire utilise encore la version 1 : + 1 référence.");
  await notice.getByRole("link", { name: "Voir les versions" }).click();

  await page.getByTestId("version-episode").fill("5");
  await page.getByTestId("publish-version").click();
  await expect(versions).toHaveCount(2);
  await expect(versions.first()).toContainText("Version 2");
  await expect(versions.first()).toContainText("En vigueur");
  await expect(versions.first()).toContainText("à partir de l’épisode 5");
  await expect(versions.nth(1)).toContainText("depuis le début");
  await expect(page.getByTestId("next-version")).toBeHidden();

  // v1 ↔ v2: the images really shown are the stored ones.
  const comparison = page.getByTestId("version-comparison");
  const shown = (column: string) =>
    comparison
      .getByTestId(column)
      .getByTestId("version-reference")
      .evaluateAll((items) => items.map((i) => i.getAttribute("data-asset-id")).sort());
  await expect.poll(() => shown("only-b")).toEqual([side.asset.id]);
  expect(await shown("only-a")).toEqual([]);
  expect(await shown("in-both")).toEqual([official.asset.id, front.asset.id].sort());
  const picture = comparison.getByTestId("only-b").locator("img");
  await expect
    .poll(() => picture.evaluate((i) => (i as HTMLImageElement).naturalWidth))
    .toBeGreaterThan(0);
  await comparison.getByTestId("only-b").getByTestId("media-open").click();
  await expect(page.getByTestId("viewer")).toBeVisible();
  await expect(page.getByTestId("viewer")).toContainText(side.asset.sha256.slice(0, 8));
  await page.keyboard.press("Escape");

  // Back to v1 as a draft: the story keeps v2 until the person publishes again.
  await versions.nth(1).getByTestId("restore-version").click();
  await versions.nth(1).getByTestId("confirm-restore").click();
  await expect(page.getByTestId("next-version-changes")).toContainText("− 1 référence");
  await expect(page.getByTestId("next-version-changes")).toContainText("garde la version 2");
  await expect(versions).toHaveCount(2);
  const items = await call<{ items: { status: string; asset: { id: string } }[] }>(
    page,
    "get",
    `/entities/${entityId}/capsule`,
  );
  const status = Object.fromEntries(items.items.map((i) => [i.asset.id, i.status]));
  expect(status).toEqual({
    [official.asset.id]: "approved",
    [front.asset.id]: "approved",
    [side.asset.id]: "candidate",
  });
});

test("an image shows what it comes from and what was made of it", async ({ page }) => {
  const { slug, universe, images } = await canonical(page);
  const face = images[0]!;
  const scene = await call<{ id: string }>(page, "post", `/universes/${universe.id}/explorations`, {
    kind: "free",
    title: "Scène",
  });
  const [walk] = await generate(page, scene.id, {
    prompt: "Arthur walks at night",
    references: [
      {
        item: {
          asset_id: face.asset.id,
          sha256: face.asset.sha256,
          media: "image",
          role: "identity",
          label: "Arthur",
          reason: "picked",
        },
        source: "pinned",
        scope: "canonical",
      },
    ],
  });
  const [rain] = await generate(page, scene.id, {
    operator: "edit",
    prompt: "in the rain",
    source_asset_id: walk!.asset.id,
  });
  await page.goto(`/u/${slug}/lab/${scene.id}`);
  const card = page.locator(`[data-testid="output-card"][data-output-id="${walk!.id}"]`);
  await card.locator("[data-output-button]").click();
  const fold = page.getByTestId("inspector").getByTestId("lineage");
  await fold.locator("summary").click();
  const nodes = fold.getByTestId("lineage-node");
  await expect(nodes).toHaveCount(3);
  const depths = await nodes.evaluateAll((ns) =>
    ns.map((n) => [n.getAttribute("data-asset-id"), n.getAttribute("data-depth")]),
  );
  expect(Object.fromEntries(depths)).toEqual({
    [face.asset.id]: "-1",
    [walk!.asset.id]: "0",
    [rain!.asset.id]: "1",
  });
  await expect(nodes.first()).toContainText("Arthur Penn · v1");
  // A picture of the graph opens the viewer, on that picture.
  await nodes.last().getByTestId("media-open").click();
  await expect(page.getByTestId("viewer")).toContainText(rain!.asset.sha256.slice(0, 8));
});
