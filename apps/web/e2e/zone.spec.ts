import { type Locator, type Page, expect, test } from "@playwright/test";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
import { login } from "./helpers";
import { fetchBytes, pixels } from "./media";

// L2-03: part of an image or of a video is changed from the viewer. The zone is drawn with the
// mouse, the mask stored has the size of the source, and the request carries the mask, or the
// zone in words with its close-up for a model that takes none.

interface Output {
  id: string;
  asset: { id: string; width: number; height: number };
}
interface Generation {
  id: string;
  status: string;
  operator: string;
  outputs: Output[];
  region: { mask_asset_id: string; box: number[]; t_start_ms: number | null } | null;
  source_output_id: string | null;
  spec: {
    instruction: string;
    prompt: string;
    region: { mask_asset_id: string } | null;
    source_asset_id: string;
    references: { item: { label: string; media: string } }[];
  };
}

async function call<T>(page: Page, method: "post" | "get", path: string, data?: unknown) {
  const r = await page.request[method](`/api/v1${path}`, {
    ...(data === undefined ? {} : { data }),
    headers: { "Idempotency-Key": crypto.randomUUID() },
  });
  expect(r.ok(), `${path}: ${await r.text()}`).toBe(true);
  return (await r.json()) as T;
}

/** A free exploration with one image or one video already made, open in the console. */
async function made(page: Page, media: "image" | "video") {
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
  const slug = `zone-${Date.now().toString(36)}${Math.floor(Math.random() * 1296).toString(36)}`;
  const universe = await call<{ id: string }>(page, "post", "/universes", { slug, name: slug });
  const x = await call<{ id: string }>(page, "post", `/universes/${universe.id}/explorations`, {
    kind: "free",
    title: "Zone",
  });
  const g = await call<Generation>(page, "post", "/generations", {
    exploration_id: x.id,
    spec_draft: {
      ir_version: "1",
      media,
      operator: "generate",
      backend_id: `fake.${media}`,
      prompt: "A night guard in a yellow coat",
      params: media === "image" ? { size: "1024x1536" } : { duration: 4, ratio: "9:16" },
      n_outputs: 1,
    },
  });
  const read = () => call<Generation>(page, "get", `/generations/${g.id}`);
  await expect.poll(async () => (await read()).outputs.length, { timeout: 60_000 }).toBe(1);
  await page.goto(`/u/${slug}/lab/${x.id}`);
  return { explorationId: x.id, source: (await read()).outputs[0]! };
}

/** Press at the first point, go through the others, release: fractions of the picture. */
async function draw(page: Page, layer: Locator, points: [number, number][]) {
  const box = (await layer.boundingBox())!;
  const at = ([x, y]: [number, number]) => [box.x + x * box.width, box.y + y * box.height] as const;
  await page.mouse.move(...at(points[0]!));
  await page.mouse.down();
  for (const p of points.slice(1)) await page.mouse.move(...at(p), { steps: 6 });
  await page.mouse.up();
  await expect(layer).toHaveAttribute("data-drawn", "true");
}

async function edited(page: Page, explorationId: string): Promise<Generation> {
  const find = async () => {
    const feed = await call<{ items: Generation[] }>(
      page,
      "get",
      `/generations?exploration_id=${explorationId}`,
    );
    return feed.items.find((g) => g.operator === "edit" && g.status === "completed");
  };
  await expect.poll(async () => Boolean(await find()), { timeout: 60_000 }).toBe(true);
  return call<Generation>(page, "get", `/generations/${(await find())!.id}`);
}

test("a zone drawn on an image is changed, and only a mask of its size is sent", async ({
  page,
}) => {
  const { explorationId, source } = await made(page, "image");
  await page.getByTestId("output-card").first().locator("[data-output-button]").dblclick();
  const viewer = page.getByTestId("viewer");
  await viewer.getByTestId("viewer-zone").click();
  const launch = viewer.getByTestId("zone-launch");
  await expect(launch).toBeDisabled();
  await expect(viewer.getByText("Dessinez la zone à changer.")).toBeVisible();

  await draw(page, viewer.getByTestId("zone-layer"), [
    [0.25, 0.1],
    [0.75, 0.3],
  ]);
  await expect(viewer.getByText("Écrivez ce qui doit changer.")).toBeVisible();
  const text = viewer.getByRole("textbox", { name: "Ce qui change dans la zone" });
  await text.click();
  await page.keyboard.type("un bonnet rouge avec un z");
  await expect(viewer.getByTestId("zone-panel")).toBeVisible(); // « z » was typed, not a shortcut
  await expect(viewer.getByTestId("zone-panel")).toHaveAttribute("data-zone", "ready");
  await expect(launch).toBeEnabled();
  await launch.click();
  await expect(viewer).toBeHidden();

  const result = await edited(page, explorationId);
  expect(result.source_output_id).toBe(source.id);
  expect(result.spec.source_asset_id).toBe(source.asset.id);
  expect(result.spec.prompt).toContain("un bonnet rouge");
  expect(result.spec.region!.mask_asset_id).toBe(result.region!.mask_asset_id);
  // The mask: white where it was drawn, black elsewhere, at the size of the source.
  const bytes = await fetchBytes(page, `/api/v1/assets/${result.region!.mask_asset_id}/content`);
  const { width, height } = source.asset;
  const at = (x: number, y: number): [number, number] => [
    Math.round(x * width),
    Math.round(y * height),
  ];
  const mask = await pixels(page, bytes, [
    at(0.5, 0.2),
    at(0.28, 0.12),
    at(0.1, 0.2),
    at(0.5, 0.6),
  ]);
  expect([mask.width, mask.height]).toEqual([width, height]);
  expect(mask.colours.map(([r]) => r)).toEqual([255, 255, 0, 0]);
  // Both versions are in the gallery: the source is untouched.
  await expect(page.getByTestId("output-card")).toHaveCount(2, { timeout: 30_000 });
  // The technical details of the new one show the zone.
  await page.getByTestId("output-card").first().locator("[data-output-button]").click();
  await page.getByText("Détails techniques").click();
  await expect(page.getByTestId("edited-zone").getByRole("img")).toBeVisible();
});

test("a moment and a lasso on a video go as words, with the zone shown from close", async ({
  page,
}) => {
  const { explorationId, source } = await made(page, "video");
  await page.getByTestId("output-card").first().locator("[data-output-button]").dblclick();
  const viewer = page.getByTestId("viewer");
  await expect(viewer.getByTestId("viewer-video")).toBeVisible();
  await viewer.getByTestId("viewer-zone").click();
  const slider = viewer.getByLabel("Position dans la vidéo");
  const seek = async (seconds: number) => {
    await slider.fill(String(seconds));
    await expect(viewer.getByTestId("viewer-video")).toHaveAttribute(
      "data-frame",
      String(seconds * 24),
    );
  };
  await seek(1);
  await viewer.getByTestId("zone-start").click();
  await seek(3);
  await viewer.getByTestId("zone-end").click();
  await expect(viewer.getByTestId("zone-range")).toContainText("De 0:01 à 0:03");

  await viewer.getByRole("button", { name: "Lasso" }).click();
  await draw(page, viewer.getByTestId("zone-layer"), [
    [0.3, 0.2],
    [0.7, 0.2],
    [0.5, 0.5],
  ]);
  await expect(viewer.getByTestId("zone-precision")).toContainText("ne lit pas les contours");
  await viewer.getByRole("textbox", { name: "Ce qui change dans la vidéo" }).click();
  await page.keyboard.type("a red hat");
  await expect(viewer.getByTestId("zone-launch")).toBeEnabled({ timeout: 15_000 });
  await viewer.getByTestId("zone-launch").click();
  await expect(viewer).toBeHidden();

  const result = await edited(page, explorationId);
  expect(result.source_output_id).toBe(source.id);
  expect(result.region!.t_start_ms).toBe(1000);
  expect(result.spec.region).toBeNull();
  expect(result.spec.instruction).toContain("Change only 1-3s.");
  expect(result.spec.instruction).toMatch(/Change only the area (29|30)% from the left/);
  expect(result.spec.references.map((r) => [r.item.media, r.item.label])).toEqual([
    ["image", "the area to change, close-up"],
  ]);
  const mask = await fetchBytes(page, `/api/v1/assets/${result.region!.mask_asset_id}/content`);
  const { width, height } = source.asset;
  // Inside the triangle, then in its bounding box but outside the lasso.
  const drawn = await pixels(page, mask, [
    [Math.round(0.5 * width), Math.round(0.3 * height)],
    [Math.round(0.33 * width), Math.round(0.45 * height)],
  ]);
  expect([drawn.width, drawn.height]).toEqual([width, height]);
  expect(drawn.colours.map(([r]) => r)).toEqual([255, 0]);
});

test("from the library, the edit opens its own exploration with the result", async ({ page }) => {
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
  await page.goto("/u/moon-laundromat/library/mira?tab=references");
  await page
    .getByRole("button", { name: /^Agrandir|^Voir/ })
    .first()
    .click();
  const viewer = page.getByTestId("viewer");
  await viewer.getByTestId("viewer-zone").click();
  await draw(page, viewer.getByTestId("zone-layer"), [
    [0.2, 0.2],
    [0.6, 0.5],
  ]);
  await page.screenshot({ path: process.env.ZONE_SHOT ?? test.info().outputPath("zone.png") });
  await viewer.getByRole("textbox", { name: "Ce qui change dans la zone" }).click();
  await page.keyboard.type("a blue scarf");
  await viewer.getByTestId("zone-launch").click({ timeout: 15_000 });
  await expect(page).toHaveURL(/\/u\/moon-laundromat\/lab\/[0-9a-f-]{36}/);
  await expect(page.getByTestId("output-card")).toHaveCount(1, { timeout: 60_000 });
});
