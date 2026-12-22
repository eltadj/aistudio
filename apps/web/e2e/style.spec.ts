import { AxeBuilder } from "@axe-core/playwright";
import { type Page, expect, test } from "@playwright/test";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
import { login } from "./helpers";

// L2-06: from a universe without a style to an official one, by clicks: four looks proposed by
// Claude (FakeLLM), one image each, two adopted with a written guide, then every new image of
// the Lab follows the first one, and the person may leave it out.

interface Detail {
  request: { prompt: string; references: { sha256: string; role: string }[] };
  outputs: { asset: { id: string; sha256: string } }[];
}

async function read<T>(page: Page, path: string): Promise<T> {
  const r = await page.request.get(`/api/v1${path}`);
  expect(r.ok(), path).toBe(true);
  return (await r.json()) as T;
}

async function generations(page: Page, explorationId: string): Promise<Detail[]> {
  const { items } = await read<{ items: { id: string }[] }>(
    page,
    `/generations?exploration_id=${explorationId}&limit=50`,
  );
  return Promise.all(items.map((g) => read<Detail>(page, `/generations/${g.id}`)));
}

const explorationOf = (page: Page) => page.url().match(/lab\/([0-9a-f-]{36})/)![1]!;

test("styles are explored, two are adopted with a guide, and new images follow the first", async ({
  page,
}) => {
  test.setTimeout(150_000);
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
  const slug = `style-${Date.now().toString(36)}${Math.floor(Math.random() * 1296).toString(36)}`;
  const made = await page.request.post("/api/v1/universes", {
    data: { slug, name: slug, style: { format: "9:16", episode_s: 45 } },
    headers: { "Idempotency-Key": crypto.randomUUID() },
  });
  expect(made.status(), await made.text()).toBe(201);
  const universe = (await made.json()) as { id: string };

  // The art direction of the World Engine is empty and leads to an exploration.
  await page.goto(`/u/${slug}/world?tab=bible`);
  await expect(page.getByTestId("world-empty")).toContainText("Aucun style officiel");
  await page.getByTestId("explore-style").click();
  await expect(page).toHaveURL(new RegExp(`/u/${slug}/lab/[0-9a-f-]{36}`));
  const styleLab = explorationOf(page);
  await expect(page.getByTestId("next-done")).toHaveText("Aucun style dessiné");

  // Four looks, the same scene, priced before Claude is asked and before anything is drawn.
  await page.getByTestId("style-idea").fill("nuits bleues, papier");
  await expect(page.getByTestId("propose-directions-cost")).toContainText("$");
  await page.getByTestId("propose-directions").click();
  const looks = page.getByTestId("direction");
  await expect(looks).toHaveCount(4);
  await expect(looks.locator("..").getByText("Trait", { exact: true })).toBeVisible();
  await expect(page.getByTestId("generate-directions")).toHaveText("Dessiner 4 styles");
  await page.getByTestId("generate-directions").click();
  const cards = page.getByTestId("output-card");
  await expect(cards).toHaveCount(4, { timeout: 60_000 });
  const drawn = await generations(page, styleLab);
  expect(drawn.every((g) => g.request.references.length === 0)).toBe(true);
  // In the frame of the episodes.
  await expect
    .poll(async () =>
      cards
        .first()
        .locator("img")
        .evaluate((i: HTMLImageElement) => i.naturalWidth),
    )
    .toBeGreaterThan(0);
  const shape = await cards
    .first()
    .locator("img")
    .evaluate((i: HTMLImageElement) => i.naturalWidth / i.naturalHeight);
  expect(shape).toBeLessThan(1);

  // Two are picked; the form shows them, the first leading, and Claude writes the guide.
  await cards.nth(0).locator("[data-output-button]").click();
  await expect(page.getByTestId("adopt-selected")).toHaveText("Adopter ce style");
  await cards
    .nth(1)
    .locator("[data-output-button]")
    .click({ modifiers: ["ControlOrMeta"] });
  await expect(page.getByTestId("next-left")).toContainText("2 images choisies");
  await page.screenshot({ path: "test-results/style-lab.png" });
  await page.getByTestId("adopt-selected").click();
  const choices = page.getByTestId("style-choice");
  await expect(choices).toHaveCount(2);
  const second = (await choices.nth(1).getAttribute("data-asset-id"))!;
  await choices.nth(1).getByRole("button", { name: "Mettre en premier" }).click();
  await expect(choices.first()).toHaveAttribute("data-asset-id", second);
  await expect(page.getByTestId("draft-guide-cost")).toContainText("$");
  await page.getByTestId("draft-guide").click();
  await expect(page.getByTestId("style-guide")).toHaveValue(/Contour à l'encre noire/);
  // Nothing is official yet.
  const style = async () =>
    (await read<{ style: Record<string, unknown> }>(page, `/universes/${universe.id}`)).style;
  expect(await style()).toEqual({ format: "9:16", episode_s: 45 });
  await page.screenshot({ path: "test-results/style-form.png" });
  const a11y = await new AxeBuilder({ page }).include("#main").analyze();
  expect(a11y.violations).toEqual([]);
  await page.getByTestId("adopt-style").click();
  await expect(page.getByTestId("style-form")).toHaveCount(0);
  const adopted = await style();
  expect((adopted.anchors as { asset_id: string }[]).map((a) => a.asset_id)[0]).toBe(second);
  expect(adopted.anchors).toHaveLength(2);
  expect(adopted).toMatchObject({ format: "9:16", episode_s: 45 });

  // The World Engine shows them, the first said to lead.
  await page.goto(`/u/${slug}/world?tab=bible`);
  const official = page.getByTestId("style-image");
  await expect(official).toHaveCount(2);
  await expect(official.first()).toHaveAttribute("data-asset-id", second);
  await expect(official.first()).toContainText("Suivie par chaque nouvelle image");
  await expect(page.getByTestId("world-style-guide")).toContainText("bleu nuit");

  await page.screenshot({ path: "test-results/style-world.png" });
  // A free image follows the style, with its reason; its request holds the image and says how.
  await page.goto(`/u/${slug}/lab`);
  await page.getByTestId("lab-new").click();
  await page.locator('[data-kind="free"]').click();
  await expect(page).toHaveURL(new RegExp(`/u/${slug}/lab/[0-9a-f-]{36}`));
  const free = explorationOf(page);
  await page.getByRole("textbox", { name: "Prompt", exact: true }).click();
  await page.keyboard.type("Une rue vide sous la pluie");
  const reference = page.getByTestId("planned-reference");
  await expect(reference).toHaveCount(1);
  await expect(reference).toHaveAttribute("data-asset-id", second);
  await expect(reference).toHaveAttribute("data-source", "auto");
  await page.getByTestId("launch").click();
  await expect(cards.first()).toBeVisible({ timeout: 60_000 });
  const [made1] = await generations(page, free);
  const sha = drawn.flatMap((g) => g.outputs).find((o) => o.asset.id === second)!.asset.sha256;
  expect(made1!.request.references).toMatchObject([{ sha256: sha, role: "style" }]);
  expect(made1!.request.prompt).toContain("Follow only the art style of @Image1");

  // Left out by hand: the next image is made without it.
  await reference.getByRole("button", { name: /Retirer/ }).click();
  await expect(reference).toHaveCount(0);
});

test("the style is changed by hand from the World Engine: an import, the former image kept", async ({
  page,
}) => {
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
  const slug = `main-${Date.now().toString(36)}${Math.floor(Math.random() * 1296).toString(36)}`;
  const made = await page.request.post("/api/v1/universes", {
    data: { slug, name: slug },
    headers: { "Idempotency-Key": crypto.randomUUID() },
  });
  expect(made.status()).toBe(201);
  await page.goto(`/u/${slug}/world?tab=bible`);
  await page.getByTestId("edit-style").click();
  const png = (colour: string) =>
    page.evaluate((fill) => {
      const canvas = document.createElement("canvas");
      canvas.width = 90;
      canvas.height = 160;
      const context = canvas.getContext("2d")!;
      context.fillStyle = fill;
      context.fillRect(0, 0, 90, 160);
      return canvas.toDataURL("image/png").split(",")[1]!;
    }, colour);
  const upload = async (colour: string) =>
    page.getByTestId("style-form-upload").setInputFiles({
      name: `${colour}.png`,
      mimeType: "image/png",
      buffer: Buffer.from(await png(colour), "base64"),
    });
  await upload("teal");
  await expect(page.getByTestId("style-choice")).toHaveCount(1);
  await page.getByTestId("style-guide").fill("Aplats francs, sans dégradé.");
  await page.getByTestId("adopt-style").click();
  await expect(page.getByTestId("style-image")).toHaveCount(1);
  await expect(page.getByTestId("world-style-guide")).toHaveText("Aplats francs, sans dégradé.");

  // Another image takes its place; the former one is shown as replaced, then kept beside it.
  await page.getByTestId("edit-style").click();
  await page.getByRole("button", { name: "Retirer l’image de style 1" }).click();
  await upload("crimson");
  await expect(page.getByTestId("style-replaced")).toBeVisible();
  await page.getByTestId("style-replaced").getByRole("button", { name: "La garder" }).click();
  await expect(page.getByTestId("style-replaced")).toHaveCount(0);
  await page.getByTestId("adopt-style").click();
  await expect(page.getByTestId("style-image")).toHaveCount(2);
});
