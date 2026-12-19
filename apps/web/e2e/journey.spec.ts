import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Locator, type Page } from "@playwright/test";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
import { login } from "./helpers";
import {
  type RGB,
  closeTo,
  displayedSize,
  fetchBytes,
  fingerprintColour,
  fingerprintText,
  pixels,
  sha256Hex,
  solidPng,
} from "./media";

// The guided journey "Nouveau personnage", steps 1 to 9 (docs/plan.md 17.7, S5; L1-07), in an
// empty universe made for the run (the e2e database is kept between runs, and other specs
// count Moon Laundromat's entities), with the real API, the Lab worker and object storage
// (scripts/e2e_api.py). Claude answers from a FakeLLM (an Arthur profile, tags for any image);
// fake.image paints the section 19 fingerprint into every output.

const SKETCH_COLOUR: RGB = [210, 160, 40];
/** JPEG thumbnails of a solid colour stay within a few levels of it. */
const THUMB_TOLERANCE = 8;
/** The views set of config/lab_presets.yaml: front, ¾ left and right, profiles, back. */
const VIEW_YAWS = [0, -45, 45, -90, 90, 180];

interface Output {
  id: string;
  index: number;
  tags: string[];
  suggested_tags: string[];
  attrs: { view_yaw?: number | null; expression?: string | null; preset?: string | null };
  asset: { id: string; sha256: string; thumbnail_asset_id: string | null };
}
interface Detail {
  id: string;
  status: string;
  request: { prompt: string; instruction?: string; references: { sha256: string }[] };
  outputs: Output[];
  sheet: { sheet_id: string; set: string } | null;
}

async function api<T>(page: Page, path: string): Promise<T> {
  const response = await page.request.get(path);
  expect(response.ok(), path).toBe(true);
  return (await response.json()) as T;
}

async function shownColour(page: Page, img: Locator): Promise<RGB> {
  const src = await img.getAttribute("src");
  const { colours } = await pixels(page, await fetchBytes(page, src!), "centre");
  return colours[0]!;
}

const current = (page: Page) => page.getByTestId("journey-rail").locator('[aria-current="step"]');

let universe: { slug: string; name: string };

test.beforeEach(async ({ page }) => {
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
  const suffix = `${Date.now().toString(36)}${Math.floor(Math.random() * 1296).toString(36)}`;
  universe = { slug: `atelier-${suffix}`, name: `Atelier ${suffix}` };
  const created = await page.request.post("/api/v1/universes", {
    data: universe,
    headers: { "Idempotency-Key": crypto.randomUUID() },
  });
  expect(created.status(), await created.text()).toBe(201);
  await page.reload();
});

test("Nouveau personnage, steps 1 to 9: describe, Claude's profile, concepts, 3 compared side by side, a sheet of 6 views with their angle, tags that persist, resumed from home", async ({
  page,
}) => {
  test.setTimeout(240_000);

  // 1 · From home, « Nouveau personnage » opens the journey on Décrire.
  const region = page.getByRole("region", { name: `Personnages en cours : ${universe.name}` });
  await region.getByTestId("new-character").click();
  await expect(page).toHaveURL(new RegExp(`/u/${universe.slug}/lab/[0-9a-f-]{36}\\?step=2$`));
  const explorationId = page.url().match(/lab\/([0-9a-f-]{36})/)![1]!;
  await expect(current(page)).toHaveAttribute("data-key", "describe");

  // 2 · A description and an imported sketch, saved as they settle.
  await page.getByRole("textbox", { name: "Description" }).click();
  await page.keyboard.type("Arthur, vieux veilleur de nuit de la laverie, voûté, pull moutarde");
  const sketch = solidPng(96, 128, SKETCH_COLOUR);
  await page.getByTestId("brief-upload").setInputFiles({
    name: "croquis.png",
    mimeType: "image/png",
    buffer: sketch,
  });
  const imported = page.getByTestId("brief-images").locator("li[data-asset-id] img");
  await expect(imported).toHaveCount(1, { timeout: 20_000 });
  expect(closeTo(await shownColour(page, imported), SKETCH_COLOUR, THUMB_TOLERANCE)).toBe(true);
  await expect(page.getByTestId("brief-saved")).toHaveText("Enregistré", { timeout: 10_000 });
  let exploration = await api<{
    entity_id: string;
    brief: { asset_ids: string[]; prompt: { segments: { text?: string }[] } };
  }>(page, `/api/v1/explorations/${explorationId}`);
  expect(exploration.brief.asset_ids).toHaveLength(1);
  expect(JSON.stringify(exploration.brief.prompt)).toContain("veilleur de nuit");
  await page.getByTestId("describe-continue").click();
  await expect(page).toHaveURL(/[?&]step=3/);

  // 3 · Claude structures it: the estimate first, then a violet proposal, edited and applied.
  await expect(page.getByTestId("structure-cost")).toBeVisible();
  await page.getByTestId("structure").click();
  const card = page.getByTestId("profile-card");
  await expect(card).toHaveAttribute("data-origin", "claude");
  await expect(card.getByRole("textbox", { name: "Nom", exact: true })).toHaveValue("Arthur Penn");
  await expect(card.getByTestId("profile-palette").locator("span[style]")).toHaveCount(3);
  await card
    .getByRole("textbox", { name: "Logline" })
    .fill("Veilleur de nuit qui parle aux sèche-linge");
  await card.getByTestId("profile-apply").click();
  await expect(page).toHaveURL(/[?&]step=4/);
  await expect(page.getByTestId("exploration-title")).toHaveText("Arthur Penn");
  const profiles = await api<{ items: { revision: number; profile: { logline: string } }[] }>(
    page,
    `/api/v1/entities/${exploration.entity_id}/profile`,
  );
  expect(profiles.items[0]!.revision).toBeGreaterThan(1);
  expect(profiles.items[0]!.profile.logline).toBe("Veilleur de nuit qui parle aux sèche-linge");

  // 4 · The composer opens with the profile's prompt; four concepts arrive live.
  await expect(page.getByRole("textbox", { name: "Prompt", exact: true })).toContainText(
    "night watchman",
  );
  await expect(page.getByTestId("launch-cost")).toContainText("0,00");
  await expect(page.getByTestId("launch")).toBeEnabled();
  await page.getByTestId("launch").click();
  const cards = page.getByTestId("generation-group").first().getByTestId("output-card");
  await expect(cards).toHaveCount(4, { timeout: 60_000 });
  // The comparison is the URL's (`?compare=`): each tick shows once the URL has it.
  for (const i of [0, 1, 2]) {
    await cards.nth(i).getByTestId("compare-toggle").click();
    await expect(cards.nth(i).getByTestId("compare-toggle")).toBeChecked();
  }
  await expect(page.getByTestId("open-compare")).toHaveText(/Comparer \(3\)/);
  await page.getByTestId("open-compare").click();
  await expect(page).toHaveURL(/[?&]step=5/);

  // 5 · Three concepts side by side, the bytes shown are the outputs', one zoom for all.
  const panes = page.getByTestId("compare-pane");
  await expect(panes).toHaveCount(3);
  const boxes = [];
  for (const pane of await panes.all()) {
    const img = pane.getByTestId("compare-image");
    await expect(img).toBeVisible();
    const bytes = await fetchBytes(page, (await img.getAttribute("src"))!);
    expect(sha256Hex(bytes)).toBe(await img.getAttribute("data-sha256"));
    expect((await displayedSize(img)).width).toBeGreaterThan(0);
    boxes.push((await pane.boundingBox())!);
  }
  for (let i = 1; i < boxes.length; i++) {
    expect(Math.abs(boxes[i]!.y - boxes[0]!.y)).toBeLessThan(2);
    expect(boxes[i]!.x).toBeGreaterThanOrEqual(boxes[i - 1]!.x + boxes[i - 1]!.width);
  }
  await page.getByTestId("compare-zoom-in").click();
  await expect(page.getByTestId("compare-zoom")).toHaveText(/125/);
  for (const img of await page.getByTestId("compare-image").all()) {
    await expect(img).toHaveAttribute("style", /scale\(1\.25\)/);
  }

  // 6 · The second one becomes the concept: the draft's image and a candidate anchor.
  const chosen = panes.nth(1);
  const conceptAsset = (await chosen.getByTestId("compare-image").getAttribute("data-asset-id"))!;
  const conceptSha = (await chosen.getByTestId("compare-image").getAttribute("data-sha256"))!;
  await chosen.getByTestId("choose-concept").click();
  await expect(page).toHaveURL(/[?&]step=7/);
  exploration = await api(page, `/api/v1/explorations/${explorationId}`);
  expect((exploration as unknown as { concept_asset_id: string }).concept_asset_id).toBe(
    conceptAsset,
  );

  // 7 · The sheet: views alone, priced, launched; six cells fill with their angle.
  const sets = page.getByTestId("sheet-set");
  await expect(sets.first()).toBeVisible();
  const expressions = page.locator(
    '[data-testid="sheet-set"][data-set="expressions"] input[type="checkbox"]',
  );
  await expect(expressions).toBeChecked();
  await expressions.uncheck();
  await expect(
    page.locator('[data-testid="sheet-set"][data-set="views"] input[type="checkbox"]'),
  ).toBeChecked();
  await expect(page.getByTestId("launch-sheet-cost")).toContainText("0,00");
  await expect(page.getByTestId("launch-sheet")).toBeEnabled();
  await page.getByTestId("launch-sheet").click();
  const cells = page.getByTestId("sheet-cell");
  await expect(cells).toHaveCount(6);
  await expect(page.locator('[data-testid="sheet-cell"][data-state="done"]')).toHaveCount(6, {
    timeout: 60_000,
  });
  expect(await cells.evaluateAll((nodes) => nodes.map((n) => Number(n.dataset.yaw)))).toEqual(
    VIEW_YAWS,
  );
  await expect(page.getByTestId("sheet-count")).toHaveText("6/6");

  // The outputs carry the angle by construction, and show their fingerprint.
  const sheetGenerationId = await page.evaluate(async (id) => {
    const r = await fetch(`/api/v1/generations?exploration_id=${id}&limit=5`);
    const page = (await r.json()) as { items: { id: string; sheet: unknown }[] };
    return page.items.find((g) => g.sheet)!.id;
  }, explorationId);
  const sheet = await api<Detail>(page, `/api/v1/generations/${sheetGenerationId}`);
  expect(sheet.sheet?.set).toBe("views");
  expect(sheet.request.references[0]!.sha256).toBe(conceptSha);
  const text = fingerprintText(sheet.request.prompt, sheet.request.instruction ?? "");
  for (const output of sheet.outputs) {
    expect(output.attrs.view_yaw).toBe(VIEW_YAWS[output.index]);
    expect(output.attrs.preset).toMatch(/^views\./);
    const img = page.locator(`[data-testid="sheet-cell"][data-output-id="${output.id}"] img`);
    await expect(img).toBeVisible();
    const expected = fingerprintColour(text, conceptSha, output.index);
    expect(closeTo(await shownColour(page, img), expected, THUMB_TOLERANCE)).toBe(true);
  }

  // 8 · Tags: the six views with their angle; Claude suggests, a person decides.
  await page.getByTestId("journey-rail").getByRole("button", { name: /Tags/ }).click();
  await expect(page).toHaveURL(/[?&]step=8/);
  const items = page.getByTestId("tag-item");
  await expect(items).toHaveCount(6);
  expect(await items.evaluateAll((nodes) => nodes.map((n) => Number(n.dataset.yaw)))).toEqual(
    VIEW_YAWS,
  );
  const front = sheet.outputs.find((o) => o.index === 0)!;
  const back = sheet.outputs.find((o) => o.index === 5)!;
  const item = (id: string) => page.locator(`[data-testid="tag-item"][data-output-id="${id}"]`);
  await item(front.id).getByRole("button").first().click();
  const editor = page.getByTestId("tag-editor");
  await expect(editor).toHaveAttribute("data-count", "1");
  await expect(editor.getByRole("slider", { name: "Angle de vue" })).toHaveAttribute(
    "aria-valuenow",
    "0",
  );
  await expect(page.getByTestId("suggest-tags-cost")).toBeVisible();
  await page.getByTestId("suggest-tags").click();
  const suggested = editor.getByTestId("suggested-list");
  await expect(suggested.getByText("pull-moutarde")).toBeVisible();
  await suggested.getByRole("button", { name: "Accepter le tag pull-moutarde" }).click();
  await expect(editor.getByTestId("tag-list").getByText("pull-moutarde")).toBeVisible();
  await suggested.getByRole("button", { name: "Refuser le tag planche" }).click();
  await expect(editor.getByTestId("suggested-list")).toHaveCount(0);

  // 9 · Edited by hand: a tag, an expression; then two views at once.
  await editor.getByRole("textbox", { name: "Ajouter un tag" }).fill("souriant");
  await editor.getByRole("textbox", { name: "Ajouter un tag" }).press("Enter");
  await expect(editor.getByTestId("tag-list").getByText("souriant")).toBeVisible();
  await editor.getByRole("combobox", { name: "Expression" }).selectOption("joy");
  await expect(editor.getByRole("combobox", { name: "Expression" })).toHaveValue("joy");
  await item(back.id)
    .getByRole("button")
    .first()
    .click({ modifiers: ["Shift"] });
  await expect(editor).toHaveAttribute("data-count", "2");
  await editor.getByRole("textbox", { name: "Ajouter un tag à la sélection" }).fill("turnaround");
  await editor.getByRole("button", { name: "Ajouter" }).click();
  await expect(editor.getByTestId("tag-list").getByText("turnaround")).toBeVisible();

  const a11y = await new AxeBuilder({ page }).include("#main").analyze();
  expect(a11y.violations).toEqual([]);

  // The edits persist after a reload.
  await page.reload();
  await expect(current(page)).toHaveAttribute("data-key", "tags");
  await item(front.id).getByRole("button").first().click();
  await expect(editor.getByTestId("tag-list")).toContainText("pull-moutarde");
  await expect(editor.getByTestId("tag-list")).toContainText("souriant");
  await expect(editor.getByTestId("tag-list")).toContainText("turnaround");
  await expect(editor.getByRole("combobox", { name: "Expression" })).toHaveValue("joy");
  const stored = await api<Detail>(page, `/api/v1/generations/${sheetGenerationId}`);
  const storedFront = stored.outputs.find((o) => o.id === front.id)!;
  expect(storedFront.tags).toEqual(["pull-moutarde", "souriant", "turnaround"]);
  expect(storedFront.suggested_tags).toEqual([]);
  expect(storedFront.attrs).toMatchObject({ view_yaw: 0, expression: "joy" });
  expect(stored.outputs.find((o) => o.id === back.id)!.tags).toContain("turnaround");

  // Leave, then resume from home: the journey reopens on the step it was left at.
  await page.goto("/");
  const resume = page.locator(
    `[data-testid="resume-card"][data-exploration-id="${explorationId}"]`,
  );
  await expect(resume).toContainText("Arthur Penn");
  await expect(resume).toContainText("étape 8/14");
  await resume.click();
  await expect(page).toHaveURL(new RegExp(`/lab/${explorationId}$`));
  await expect(current(page)).toHaveAttribute("data-key", "tags");
  await expect(page.getByTestId("tag-item")).toHaveCount(6);
});
