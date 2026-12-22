import { type Page, expect, test } from "@playwright/test";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
import { login } from "./helpers";
import { fetchBytes, videoFrame } from "./media";

// L2-08: how a character moves. « Mouvements » is one more set of the sheet: short clips made
// from the concept and the validated views, played and validated where they arrive, kept as
// references, then replayed with something changed.

interface Asset {
  id: string;
  kind: string;
  width: number;
  height: number;
  duration_ms: number;
}
interface Generation {
  id: string;
  media: string;
  operator: string;
  spec: { source_asset_id: string | null; references: { item: { asset_id: string } }[] };
  sheet: { set: string; cells: { key: string; label: string }[] } | null;
  outputs: { id: string; asset: Asset }[];
}

async function call<T>(page: Page, method: "post" | "get", path: string, data?: unknown) {
  const r = await page.request[method](`/api/v1${path}`, {
    ...(data === undefined ? {} : { data }),
    headers: { "Idempotency-Key": crypto.randomUUID() },
  });
  expect(r.ok(), `${path}: ${await r.text()}`).toBe(true);
  return (await r.json()) as T;
}

test("a character's walk is made, played, validated and replayed", async ({ page }) => {
  test.setTimeout(180_000);
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
  const slug = `marche-${Date.now().toString(36)}${Math.floor(Math.random() * 1296).toString(36)}`;
  const universe = await call<{ id: string }>(page, "post", "/universes", { slug, name: slug });
  const x = await call<{ id: string; entity_id: string }>(
    page,
    "post",
    `/universes/${universe.id}/explorations`,
    { kind: "character", title: "Arthur" },
  );
  const concept = await call<Generation>(page, "post", "/generations", {
    exploration_id: x.id,
    spec_draft: {
      ir_version: "1",
      media: "image",
      operator: "generate",
      backend_id: "fake.image",
      prompt: "An old night watchman in a yellow coat",
      params: { size: "1024x1536" },
      n_outputs: 1,
    },
  });
  const outputs = async () =>
    (await call<Generation>(page, "get", `/generations/${concept.id}`)).outputs;
  await expect.poll(async () => (await outputs()).length, { timeout: 30_000 }).toBe(1);
  await call(page, "post", `/explorations/${x.id}/concept`, {
    output_id: (await outputs())[0]!.id,
  });

  // Only the movements, with one of the person's own; the price is said before.
  await page.goto(`/u/${slug}/lab/${x.id}?step=7`);
  const set = (key: string) => page.locator(`[data-testid="sheet-set"][data-set="${key}"]`);
  await expect(set("motions")).toContainText("marche · demi-tour");
  await expect(set("motions").getByRole("checkbox")).not.toBeChecked();
  for (const key of ["views", "expressions"]) await set(key).getByRole("checkbox").uncheck();
  await set("motions").getByRole("checkbox").check();
  await set("motions").getByLabel("Ajouter une case libre à Mouvements").fill("salue de la main");
  await set("motions").getByRole("button", { name: "Ajouter" }).click();
  await expect(page.getByTestId("sheet-total")).toContainText("$");
  await page.getByTestId("launch-sheet").click();
  const confirm = page.getByTestId("launch-sheet-confirm");
  if (await confirm.isVisible().catch(() => false)) await confirm.click();
  const cells = page.locator('[data-testid="sheet-cell"][data-set="motions"]');
  await expect(cells).toHaveCount(3);
  await expect(
    page.locator('[data-testid="sheet-cell"][data-set="motions"][data-state="done"]'),
  ).toHaveCount(3, { timeout: 90_000 });
  await expect(cells.first().getByTestId("clip-mark")).toHaveText("0:04");

  // The clip plays on the stage: its bytes are a four-second portrait video.
  const stage = page.getByTestId("cell-stage");
  await expect(stage).toHaveAttribute("data-key", "walk");
  const video = stage.getByTestId("cell-stage-video");
  await expect
    .poll(() => video.evaluate((v: HTMLVideoElement) => v.readyState), { timeout: 15_000 })
    .toBeGreaterThanOrEqual(1);
  const shown = await video.evaluate((v: HTMLVideoElement) => ({
    width: v.videoWidth,
    height: v.videoHeight,
    seconds: v.duration,
  }));
  expect([shown.width, shown.height]).toEqual([720, 1280]);
  expect(shown.seconds).toBeGreaterThanOrEqual(3.95);
  const bytes = await fetchBytes(page, (await video.getAttribute("src"))!);
  expect(bytes.length).toBeGreaterThan(1000);
  await page.screenshot({ path: test.info().outputPath("motions.png") });

  // Validated in one click: an approved `motion` reference of the character.
  await stage.getByTestId("stage-approve").click();
  await expect(
    page.locator('[data-testid="sheet-cell"][data-key="walk"][data-reference="approved"]'),
  ).toBeVisible();
  const { items } = await call<{ items: { role: string; status: string; asset: Asset }[] }>(
    page,
    "get",
    `/entities/${x.entity_id}/capsule`,
  );
  const motion = items.filter((i) => i.role === "motion");
  expect(motion.map((i) => [i.status, i.asset.kind])).toEqual([["approved", "video"]]);

  // Replayed with a change, the whole clip as the source: a new version, the clip untouched.
  await page
    .locator('[data-testid="sheet-cell"][data-key="walk"]')
    .getByTestId("cell-select")
    .click();
  await stage.getByTestId("stage-open").click();
  const viewer = page.getByTestId("viewer");
  await expect(viewer.getByTestId("viewer-video")).toBeVisible();
  await viewer.getByRole("button", { name: "Modifier la vidéo" }).click();
  await viewer.getByRole("textbox", { name: "Ce qui change dans la vidéo" }).click();
  await page.keyboard.type("the same walk in a red raincoat");
  await expect(viewer.getByTestId("zone-launch")).toBeEnabled({ timeout: 15_000 });
  await viewer.getByTestId("zone-launch").click();
  await expect(viewer).toBeHidden();
  const replay = async () =>
    (
      await call<{ items: Generation[] }>(page, "get", `/generations?exploration_id=${x.id}`)
    ).items.find((g) => g.operator === "edit" && g.outputs.length > 0);
  await expect.poll(async () => Boolean(await replay()), { timeout: 60_000 }).toBe(true);
  const made = await call<Generation>(page, "get", `/generations/${(await replay())!.id}`);
  expect(made.media).toBe("video");
  expect(made.spec.source_asset_id).toBe(motion[0]!.asset.id);
  const frame = await videoFrame(
    page,
    await fetchBytes(page, `/api/v1/assets/${made.outputs[0]!.asset.id}/content`),
    0.5,
  );
  expect([frame.width, frame.height]).toEqual([720, 1280]);
});
