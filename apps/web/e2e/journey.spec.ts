import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Locator, type Page } from "@playwright/test";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
import { chooseUniverse, login } from "./helpers";
import {
  type RGB,
  closeTo,
  displayedSize,
  fetchBytes,
  fingerprintColour,
  fingerprintFrequency,
  fingerprintText,
  pixels,
  readWavTone,
  sha256Hex,
  solidPng,
  videoFrame,
} from "./media";

// The guided journey "Nouveau personnage", steps 1 to 14 (docs/plan.md 17.7, S5; L1-07 to
// L1-10), with the references of S16, then a video shot with the new canonical character
// (L1-11). In an empty universe made for the run (the e2e database is kept between runs, and
// other specs count Moon Laundromat's entities), with the real API, the Lab worker and object
// storage (scripts/e2e_api.py). Claude answers from a FakeLLM (an Arthur profile, tags for any
// image); fake.image and fake.video paint the section 19 fingerprint into every output; the
// FingerprintEmbedder scores an image made from the concept close to it, and one made from
// another concept far from it.

const SKETCH_COLOUR: RGB = [210, 160, 40];
/** JPEG thumbnails of a solid colour stay within a few levels of it. */
const THUMB_TOLERANCE = 8;
/** The views set of config/lab_presets.yaml: front, ¾ left and right, profiles, back. */
const VIEW_YAWS = [0, -45, 45, -90, 90, 180];
/** The video shot of L1-11, in seconds; its colour survives H.264 within a few levels. */
const VIDEO_S = 4;
const VIDEO_TOLERANCE = 8;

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
  sheet: { sheet_id: string; set: string; cells: { key: string }[] } | null;
}

/** The image each views cell shows (the newest made for it), with its generation's words. */
async function sheetViews(page: Page, explorationId: string) {
  const { items } = await api<{ items: Detail[] }>(
    page,
    `/api/v1/generations?exploration_id=${explorationId}&limit=50`,
  );
  const byKey = new Map<string, { key: string; output: Output; generation: Detail }>();
  for (const g of items) {
    // Newest first: the first generation of a cell is its newest (ADR 0008: one per cell).
    if (g.sheet?.set !== "views" || g.sheet.cells.length !== 1 || !g.outputs[0]) continue;
    const key = g.sheet.cells[0]!.key;
    if (!byKey.has(key)) byKey.set(key, { key, output: g.outputs[0], generation: g });
  }
  return Promise.all(
    [...byKey.values()].map(async (v) => {
      // The feed leaves the request out: read it from the generation itself.
      const generation = await api<Detail>(page, `/api/v1/generations/${v.generation.id}`);
      const { prompt, instruction } = generation.request;
      return { ...v, generation, text: fingerprintText(prompt, instruction ?? "") };
    }),
  );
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

test("Nouveau personnage, steps 1 to 14: describe, Claude's profile, concepts, 3 compared side by side, a sheet of 6 views with their angle, tags that persist, resumed from home, 6 views and 1 anchor approved make the checklist green, a view from another concept is flagged, S16 rejects a candidate, three voices heard and one chosen into the capsule, the canon entry approved, the seal in the @ picker, a video with him from capsule v1, and the library", async ({
  page,
  browser,
}) => {
  test.setTimeout(420_000);

  // 1 · From home, « Nouveau personnage » opens the journey on Décrire.
  await chooseUniverse(page, universe.name);
  await page.getByTestId("home-new-character").click();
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
  await page.getByTestId("journey-next").click();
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
  await page.getByTestId("profile-apply").click();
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
  await expect(page.getByTestId("next-done")).toHaveText("Rien de lancé");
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
  // Drawn in a set of the universe (ST-41): offered with what it is for, never ticked in advance.
  const inSet = page.locator('[data-testid="sheet-set"][data-set="in_set"]');
  await expect(inSet).toContainText("Le personnage dessiné dans un vrai décor");
  await expect(inSet.getByRole("checkbox")).not.toBeChecked();
  await expect(inSet.getByPlaceholder("nommer un décor")).toBeVisible();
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

  // One generation of one image per cell (ADR 0008): each from the concept, with the angle of
  // its cell by construction, and showing its own fingerprint.
  let views = await sheetViews(page, explorationId);
  expect(views.map((v) => v.output.attrs.view_yaw).sort((a, b) => a! - b!)).toEqual(
    [...VIEW_YAWS].sort((a, b) => a - b),
  );
  for (const { output, generation, text } of views) {
    expect(generation.request.references[0]!.sha256).toBe(conceptSha);
    expect(generation.outputs).toHaveLength(1);
    expect(output.attrs.preset).toMatch(/^views\./);
    const img = page.locator(`[data-testid="sheet-cell"][data-output-id="${output.id}"] img`);
    await expect(img).toBeVisible();
    const expected = fingerprintColour(text, conceptSha, 0);
    expect(closeTo(await shownColour(page, img), expected, THUMB_TOLERANCE)).toBe(true);
  }
  const shas = new Set(views.map((v) => v.output.asset.sha256));
  expect(shas.size).toBe(6); // six different pictures, not one sheet six times

  // ST-14 · A cell is validated; another is regenerated alone, at its price; a third is replaced
  // by another image of the exploration. Then that last one is undone for the steps that follow.
  const cell = (key: string) => page.locator(`[data-testid="sheet-cell"][data-key="${key}"]`);
  const stage = page.getByTestId("cell-stage");
  const show = async (key: string) => {
    await cell(key).getByTestId("cell-select").click();
    await expect(stage).toHaveAttribute("data-key", key);
  };
  // ST-18 · A click opens the cell at full size in the viewer, among the sheet's cells: its own
  // picture, its download, the whole sheet (G), and « Valider » from there.
  const opened = views.find((v) => v.key === "three_quarter_left")!;
  await show("three_quarter_left");
  await stage.getByTestId("media-open").click();
  const viewer = page.getByTestId("viewer");
  await expect(viewer).toHaveAttribute("data-item-id", opened.output.id);
  const large = page.getByTestId("viewer-image");
  await expect(large).toHaveAttribute("src", `/api/v1/assets/${opened.output.asset.id}/content`);
  expect(
    closeTo(
      await shownColour(page, large),
      fingerprintColour(opened.text, conceptSha, 0),
      THUMB_TOLERANCE,
    ),
  ).toBe(true);
  await expect(page.getByTestId("viewer-download")).toHaveAttribute(
    "href",
    `/api/v1/assets/${opened.output.asset.id}/content?download=true`,
  );
  await page.keyboard.press("g");
  await expect(page.getByTestId("viewer-grid-item")).toHaveCount(6);
  await page.keyboard.press("g");
  await page.getByTestId("viewer-approve").click();
  await expect(cell("three_quarter_left")).toHaveAttribute("data-chosen", "true");
  await expect(page.getByTestId("viewer-validated")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(viewer).toBeHidden();
  await expect(page.getByTestId("sheet-kept")).toHaveText("1");
  const right = cell("three_quarter_right");
  const before = (await right.getAttribute("data-output-id"))!;
  await show("three_quarter_right");
  const regenerate = stage.getByTestId("stage-regenerate");
  await expect(regenerate).toHaveAttribute("title", /environ 0,00/);
  await regenerate.click();
  await expect(right).toHaveAttribute("data-versions", "2", { timeout: 60_000 });
  await expect(right).toHaveAttribute("data-state", "done", { timeout: 60_000 });
  await expect(right).not.toHaveAttribute("data-output-id", before);
  const fresh = (await sheetViews(page, explorationId)).find(
    (v) => v.key === "three_quarter_right",
  )!;
  expect(fresh.output.id).toBe(await right.getAttribute("data-output-id"));
  expect(fresh.generation.request.prompt).toContain("three-quarter right view");
  expect(fresh.generation.request.prompt).not.toContain("left profile");
  expect(fresh.generation.request.references[0]!.sha256).toBe(conceptSha);
  expect(
    closeTo(
      await shownColour(page, right.locator("img").first()),
      fingerprintColour(fresh.text, conceptSha, 0),
      THUMB_TOLERANCE,
    ),
  ).toBe(true);
  // Replaced: the last concept not chosen takes the cell (the next steps use the first two).
  const spare = (
    await api<{ items: Detail[] }>(
      page,
      `/api/v1/generations?exploration_id=${explorationId}&limit=50`,
    )
  ).items
    .filter((g) => !g.sheet)
    .flatMap((g) => g.outputs)
    .filter((o) => o.asset.id !== conceptAsset)
    .at(-1)!;
  await show("profile_left");
  await stage.getByTestId("stage-replace").click();
  await page
    .getByTestId("cell-replace")
    .locator(`[data-testid="replace-candidate"][data-output-id="${spare.id}"]`)
    .click();
  await expect(cell("profile_left")).toHaveAttribute("data-output-id", spare.id);
  await expect(cell("profile_left")).toHaveAttribute("data-chosen", "true");
  await expect(page.getByTestId("sheet-kept")).toHaveText("2");
  const kept = await api<{ items: { cell: string; output_id: string }[] }>(
    page,
    `/api/v1/explorations/${explorationId}/character-sheet/cells`,
  );
  expect(kept.items.map((c) => [c.cell, c.output_id]).sort()).toEqual(
    [
      ["profile_left", spare.id],
      ["three_quarter_left", views.find((v) => v.key === "three_quarter_left")!.output.id],
    ].sort(),
  );
  // « Refaire les non validées » offers the four others, priced.
  await expect(page.getByTestId("relaunch-unkept")).toContainText("4 non validées");
  await show("profile_left");
  await stage.getByTestId("stage-clear").click();
  await expect(cell("profile_left")).toHaveAttribute("data-chosen", "false");
  await expect(page.getByTestId("sheet-kept")).toHaveText("1");
  await expect(cell("profile_left")).not.toHaveAttribute("data-output-id", spare.id);

  // ST-15 · One gesture: the right profile is kept for its cell and approved into the capsule.
  const profileRight = cell("profile_right");
  const profileRightId = (await profileRight.getAttribute("data-output-id"))!;
  await show("profile_right");
  await stage.getByTestId("stage-approve").click();
  await expect(profileRight).toHaveAttribute("data-reference", "approved");
  await expect(profileRight.getByTestId("cell-reference")).toHaveText("Validée");
  await expect(page.getByTestId("next-done")).toHaveText("2 images validées sur 6");
  await expect(page.getByTestId("sheet-kept")).toHaveText("2");
  const approvedNow = async (p: Page) =>
    (
      await api<{
        items: {
          status: string;
          role: string;
          view_yaw: number | null;
          source_output_id: string;
        }[];
      }>(p, `/api/v1/entities/${exploration.entity_id}/capsule`)
    ).items
      .filter((i) => i.status === "approved")
      .map((i) => [i.source_output_id, i.role, i.view_yaw]);
  const validated = [
    [opened.output.id, "view", -45],
    [profileRightId, "view", 90],
  ].sort();
  expect((await approvedNow(page)).sort()).toEqual(validated);
  // It stays a reference after a reload and in a new session.
  await page.reload();
  await expect(profileRight).toHaveAttribute("data-reference", "approved");
  const otherSession = await browser.newContext();
  try {
    const again = await otherSession.newPage();
    await login(again, E2E_ALLOWED_EMAIL);
    await again.waitForURL((url) => !url.pathname.startsWith("/login"));
    await again.goto(`/u/${universe.slug}/lab/${explorationId}?step=7`);
    await expect(
      again.locator('[data-testid="sheet-cell"][data-key="profile_right"]'),
    ).toHaveAttribute("data-reference", "approved");
    expect((await approvedNow(again)).sort()).toEqual(validated);
  } finally {
    await otherSession.close();
  }
  views = await sheetViews(page, explorationId);
  const viewOf = (key: string) => views.find((v) => v.key === key)!.output;

  // 8 · Tags: the six views with their angle; Claude suggests, a person decides.
  await page
    .getByTestId("journey-rail")
    .getByRole("button", { name: /Étiquettes/ })
    .click();
  await expect(page).toHaveURL(/[?&]step=8/);
  const items = page.getByTestId("tag-item");
  await expect(items).toHaveCount(6);
  expect(await items.evaluateAll((nodes) => nodes.map((n) => Number(n.dataset.yaw)))).toEqual(
    VIEW_YAWS,
  );
  const front = viewOf("front");
  const back = viewOf("back");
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
  const generationOf = (key: string) => views.find((v) => v.key === key)!.generation.id;
  const [storedFront] = (await api<Detail>(page, `/api/v1/generations/${generationOf("front")}`))
    .outputs;
  expect(storedFront!.id).toBe(front.id);
  expect(storedFront!.tags).toEqual(["pull-moutarde", "souriant", "turnaround"]);
  expect(storedFront!.suggested_tags).toEqual([]);
  expect(storedFront!.attrs).toMatchObject({ view_yaw: 0, expression: "joy" });
  const [storedBack] = (await api<Detail>(page, `/api/v1/generations/${generationOf("back")}`))
    .outputs;
  expect(storedBack!.tags).toContain("turnaround");

  // Leave, then resume from home: the journey reopens on the step it was left at.
  await page.goto("/");
  const resume = page.locator(
    `[data-testid="resume-hero"][data-exploration-id="${explorationId}"]`,
  );
  await expect(resume).toContainText("Arthur Penn");
  await expect(resume).toContainText("Planche · étape 3 sur 5");
  await resume.getByTestId("resume-continue").click();
  await expect(page).toHaveURL(new RegExp(`/lab/${explorationId}$`));
  await expect(current(page)).toHaveAttribute("data-key", "tags");
  await expect(page.getByTestId("tag-item")).toHaveCount(6);

  // 10 · Références: the four views not yet approved are proposed (the two others are already
  // in the capsule); the concept is already the candidate anchor.
  await page
    .getByTestId("journey-rail")
    .getByRole("button", { name: /Références/ })
    .click();
  await expect(page).toHaveURL(/[?&]step=10/);
  const tray = page.getByTestId("proposal-tray");
  await expect(tray.getByTestId("proposal-item")).toHaveCount(4);
  const known = ["profile_right", "three_quarter_left"];
  for (const { output, text } of views.filter((v) => !known.includes(v.key))) {
    const img = tray.locator(`[data-output-id="${output.id}"] img`);
    const expected = fingerprintColour(text, conceptSha, 0);
    expect(closeTo(await shownColour(page, img), expected, THUMB_TOLERANCE)).toBe(true);
  }
  await expect(page.getByTestId("propose-references")).toHaveText(/Proposer 4 références/);
  await page.getByTestId("propose-references").click();
  await expect(tray).toHaveCount(0);
  const board = page.getByTestId("reference-board");
  const panel = page.getByTestId("review-panel");
  await expect(board).toHaveAttribute("data-candidates", "5");
  await expect(panel.locator("img").first()).toBeVisible();

  // The candidate anchor comes first: A asks for the confirmation an anchor needs.
  await expect(panel).toHaveAttribute("data-anchor", "false");
  await expect(page.getByTestId("review-label")).toHaveText(/^Officielle/);
  await page.keyboard.press("a");
  await expect(page.getByTestId("anchor-confirm")).toBeVisible();
  await page.getByRole("button", { name: "En faire la référence officielle" }).click();
  await expect(board).toHaveAttribute("data-approved", "3");
  // Claude's reading of the first view beside the anchor: estimated, launched by a person,
  // aspect by aspect and without a score (ST-17); the decision stays with the keyboard below.
  const analysis = panel.getByTestId("identity-analysis");
  await expect(analysis).toHaveAttribute("data-state", "ready");
  await expect(page.getByTestId("analyse-identity-cost")).toContainText("$");
  await page.getByTestId("analyse-identity").click();
  await expect(analysis).toHaveAttribute("data-state", "done");
  await expect(analysis.getByTestId("identity-aspect")).toHaveCount(5);
  await expect(
    analysis.locator('[data-testid="identity-aspect"][data-verdict="differs"]'),
  ).toHaveAttribute("data-aspect", "hair");
  await expect(analysis.getByTestId("identity-analysis-basis")).toContainText(
    "Comparée à 3 références approuvées",
  );
  await expect(analysis).not.toContainText("%");
  await expect(panel).toHaveAttribute("data-status", "candidate");
  // Then each view, one by one at the keyboard.
  for (let left = 4; left > 0; left--) {
    await expect(board).toHaveAttribute("data-candidates", String(left));
    await expect(panel).toHaveAttribute("data-status", "candidate");
    await expect(page.getByTestId("review-approve")).toBeEnabled();
    await page.keyboard.press("a");
  }
  await expect(board).toHaveAttribute("data-candidates", "0");
  await expect(board).toHaveAttribute("data-approved", "7");

  // 12 · Capsule: the estimate, then the check; the checklist is green.
  await expect(page.getByTestId("next-left")).toHaveText(
    "Elles accompagneront chaque nouvelle image.",
  );
  await page.goto(`/u/${universe.slug}/lab/${explorationId}?step=12`);
  await expect(page).toHaveURL(/[?&]step=12/);
  await expect(page.getByTestId("capsule-unchecked")).toBeVisible();
  await expect(page.getByTestId("check-capsule-cost")).toContainText("0,00");
  await page.getByTestId("check-capsule").click();
  const checklist = page.getByTestId("capsule-checklist");
  await expect(checklist).toHaveAttribute("data-complete", "true");
  const check = (key: string) => page.locator(`[data-testid="capsule-check"][data-key="${key}"]`);
  await expect(check("anchor")).toHaveAttribute("data-ok", "true");
  await expect(check("views")).toHaveAttribute("data-ok", "true");
  await expect(check("views").getByTestId("capsule-check-count")).toHaveText("6/6");
  const slots = check("views").getByTestId("capsule-slot");
  await expect(slots).toHaveCount(6);
  await expect(
    check("views").locator('[data-testid="capsule-slot"][data-covered="true"]'),
  ).toHaveCount(6);
  // The back cell shows the back view's pixels.
  const backSlot = slots.nth(5).locator("img");
  expect(
    closeTo(
      await shownColour(page, backSlot),
      fingerprintColour(views.find((v) => v.key === "back")!.text, conceptSha, 0),
      THUMB_TOLERANCE,
    ),
  ).toBe(true);
  await page.getByTestId("capsule-details").locator("summary").click();
  await expect(page.getByTestId("coherence-ok")).toBeVisible();
  const manifest = page.getByTestId("capsule-manifest");
  await expect(manifest).toContainText("Manifeste v1 · 7 références approuvées");
  const sha = (await manifest.getAttribute("data-sha"))!;
  expect(sha).toMatch(/^[0-9a-f]{64}$/);
  // Same approved references, same manifest.
  await page.getByTestId("check-capsule").click();
  await expect(page.getByTestId("check-capsule")).toBeEnabled();
  await expect(manifest).toHaveAttribute("data-sha", sha);

  // Another concept, its sheet, and its front view approved: that view is flagged.
  const others = (
    await api<{ items: Detail[] }>(
      page,
      `/api/v1/generations?exploration_id=${explorationId}&limit=20`,
    )
  ).items
    .filter((g) => !g.sheet)
    .flatMap((g) => g.outputs)
    .filter((o) => o.asset.id !== conceptAsset)
    .slice(0, 2);
  await page.goto(
    `/u/${universe.slug}/lab/${explorationId}?step=5&compare=${others.map((o) => o.id).join(",")}`,
  );
  const otherSha = (await panes.nth(0).getByTestId("compare-image").getAttribute("data-sha256"))!;
  await panes.nth(0).getByTestId("choose-concept").click();
  await expect(page).toHaveURL(/[?&]step=7/);
  // The sheet on screen comes from the former concept: said, and its launch form open again.
  await expect(page.getByTestId("sheet-dated")).toContainText("concept précédent");
  await expressions.uncheck();
  // The first sheet shows until the new one starts: wait for the new sheet, then its cells.
  const progress = page.getByTestId("sheet-progress");
  const firstSheet = (await progress.getAttribute("data-sheet-id"))!;
  await expect(page.getByTestId("launch-sheet")).toBeEnabled();
  await page.getByTestId("launch-sheet").click();
  await expect(progress).not.toHaveAttribute("data-sheet-id", firstSheet, { timeout: 20_000 });
  await expect(page.locator('[data-testid="sheet-cell"][data-state="done"]')).toHaveCount(6, {
    timeout: 60_000,
  });
  await page
    .getByTestId("journey-rail")
    .getByRole("button", { name: /Références/ })
    .click();
  // The two views validated on the sheet stay its own: their new versions wait there (ST-25).
  await expect(tray.getByTestId("proposal-item")).toHaveCount(4);
  for (const box of (await tray.getByRole("checkbox").all()).slice(1)) await box.uncheck();
  await expect(page.getByTestId("propose-references")).toHaveText(/Proposer 1 référence$/);
  await page.getByTestId("propose-references").click();
  // The three others stay on offer.
  await expect(tray.getByTestId("proposal-item")).toHaveCount(3);
  // Two candidates: the new concept (a candidate anchor) and its front view.
  await expect(board).toHaveAttribute("data-candidates", "2");
  const stranger = board.locator(
    '[data-testid="board-group"][data-role="view"] [data-testid="board-item"][data-status="candidate"]',
  );
  await expect(stranger).toHaveCount(1);
  const strangerId = (await stranger.getAttribute("data-item-id"))!;
  await stranger.click();
  await expect(panel).toHaveAttribute("data-item-id", strangerId);
  await page.keyboard.press("a");
  await expect(board).toHaveAttribute("data-candidates", "1");

  // The last check belongs to the page's session: after the reload above, none is shown.
  await page.goto(`/u/${universe.slug}/lab/${explorationId}?step=12`);
  await expect(page.getByTestId("capsule-unchecked")).toBeVisible();
  await page.getByTestId("check-capsule").click();
  await expect(page.getByTestId("capsule-stale")).toHaveCount(0);
  await expect(checklist).toHaveAttribute("data-complete", "true");
  const flaggedItem = page.locator(`[data-testid="flagged-item"][data-item-id="${strangerId}"]`);
  await expect(flaggedItem).toBeVisible();
  const flaggedImg = flaggedItem.locator("img");
  expect(
    closeTo(
      await shownColour(page, flaggedImg),
      fingerprintColour(views.find((v) => v.key === "front")!.text, otherSha, 0),
      THUMB_TOLERANCE,
    ),
  ).toBe(true);
  await expect(manifest).toContainText("Manifeste v1 · 8 références approuvées");
  expect(await manifest.getAttribute("data-sha")).not.toBe(sha);
  // Back on the board, the view carries its low score.
  await page.getByTestId("journey-phases").locator('[data-phase="sheet"]').click();
  await page.getByTestId("journey-rail").locator('[data-key="references"]').click();
  await expect(
    board.locator(`[data-testid="board-item"][data-item-id="${strangerId}"]`),
  ).toHaveAttribute("data-below", "true");

  // S16 · Références: the new concept waits, judged against Arthur's anchor; R then 1 rejects it.
  await page.goto(`/inbox?universe=${universe.slug}`);
  await expect(page.getByTestId("review-queue")).toHaveAttribute("data-count", "1");
  await expect(page.getByTestId("review-title")).toHaveText("Arthur Penn");
  await expect(panel.getByTestId("review-anchor")).toHaveCount(1);
  await expect(panel.getByTestId("review-anchor").locator("img")).toBeVisible();
  await expect(panel.getByTestId("identity-gauge")).toHaveAttribute("data-below", "true");
  await page.keyboard.press("r");
  await expect(page.getByTestId("reject-reasons")).toBeVisible();
  await page.keyboard.press("1");
  await expect(page.getByTestId("inbox-empty")).toBeVisible();

  // 11 · Voix: the profile's voice brief, then Claude's (FakeLLM), and three previews to hear.
  await page.goto(`/u/${universe.slug}/lab/${explorationId}?step=11`);
  const voiceStep = page.getByTestId("voice-step");
  // Ready voices come first, those of an old man before the others; here one is designed.
  await expect(voiceStep.getByTestId("voice-option").first()).toContainText("Bill");
  await voiceStep.getByTestId("voice-tab-design").click();
  await expect(voiceStep.getByRole("textbox", { name: "Description de la voix" })).toHaveText(
    "Old, warm, slightly hoarse male voice",
  );
  await expect(page.getByTestId("voice-line")).toHaveValue(/^Bonjour, je m’appelle Arthur Penn\. /);
  await expect(page.getByTestId("voice-brief")).toBeEnabled();
  await page.getByTestId("voice-brief").click();
  const line =
    "La laverie ne dort jamais, et moi non plus. Je plie les draps, j'écoute tourner les machines, et j'attends le matin.";
  await expect(page.getByTestId("voice-line")).toHaveValue(line);
  await expect(voiceStep.getByRole("textbox", { name: "Description de la voix" })).toContainText(
    "slow and kind",
  );
  await expect(page.getByTestId("design-voices")).toBeEnabled();
  await page.getByTestId("design-voices").click();
  const previews = voiceStep.getByTestId("voice-preview");
  await expect(previews).toHaveCount(3, { timeout: 60_000 });
  const [design] = (
    await api<{ items: { prompt: string; params?: unknown; operator: string }[] }>(
      page,
      `/api/v1/generations?exploration_id=${explorationId}&media=audio`,
    )
  ).items;
  for (let i = 0; i < 3; i++) {
    const preview = previews.nth(i);
    await expect(preview.getByTestId("audio-toggle")).toBeEnabled({ timeout: 20_000 });
    const wav = await fetchBytes(
      page,
      `/api/v1/assets/${await preview.getAttribute("data-asset-id")}/content`,
    );
    const tone = readWavTone(wav);
    // The fake speaks 15 characters a second, at the frequency of its text and index.
    expect(tone.durationS).toBeCloseTo(line.length / 15, 1);
    expect(Math.abs(tone.frequency - fingerprintFrequency(design!.prompt, i))).toBeLessThan(2);
  }
  // A preview plays.
  await previews.nth(0).getByTestId("audio-toggle").click();
  await expect(previews.nth(0).getByTestId("audio-player")).toHaveAttribute("data-playing", "true");
  await expect(previews.nth(0).getByTestId("audio-time")).not.toHaveText(/^0:00 \//, {
    timeout: 5000,
  });
  await previews.nth(0).getByTestId("audio-toggle").click();

  // The second is chosen: it enters the capsule, and the checklist counts it.
  await previews.nth(1).getByTestId("choose-voice").click();
  await expect(previews.nth(1)).toHaveAttribute("data-chosen", "true");
  await expect(page.getByTestId("voice-chosen")).toBeVisible();
  await page.getByTestId("journey-next").click();
  await expect(page).toHaveURL(/[?&]step=12/);
  await page.getByTestId("check-capsule").click();
  await expect(page.locator('[data-testid="capsule-check"][data-key="voice"]')).toHaveAttribute(
    "data-ok",
    "true",
  );
  await expect(page.getByTestId("capsule-voice").getByTestId("audio-toggle")).toBeEnabled();
  await expect(manifest).toContainText("Manifeste v1 · 9 références approuvées");
  const finalSha = (await manifest.getAttribute("data-sha"))!;

  // 13 · « Proposer au canon »: the change set as a readable diff, then a person approves it.
  await page.getByTestId("capsule-to-canon").click();
  await expect(page).toHaveURL(/[?&]step=13/);
  const canon = page.getByTestId("canon-step");
  await expect(canon).toHaveAttribute("data-phase", "propose");
  await expect(canon.getByTestId("canon-preview")).toContainText("9 références approuvées");
  await page.getByTestId("propose-canon").click();
  await expect(canon).toHaveAttribute("data-phase", "review");
  const diff = page.getByTestId("canon-diff");
  await expect(diff).toHaveAttribute("data-status", "awaiting_approval");
  const ops = diff.getByTestId("canon-op");
  await expect(ops.first()).toHaveAttribute("data-type", "EntityCreated");
  await expect(ops.first()).toContainText("arthur-penn · « Arthur Penn »");
  await expect(ops.last()).toHaveAttribute("data-type", "CapsuleVersionPublished");
  // The version it publishes is the manifest checked at step 12: same references, same bytes.
  await expect(ops.last()).toContainText("v1 · 9 références");
  await expect(page.getByTestId("canon-start")).toHaveText("épisode 0 (fondateur)");
  await expect(page.getByTestId("canon-lint")).toContainText("Aucun conflit");
  const entityId = (exploration as unknown as { entity_id: string }).entity_id;
  type Entry = {
    change_set: { ops: { event: { type: string; manifest_sha256?: string } }[] };
    manifest: { items: { asset_id: string }[] };
  };
  const entry = await api<Entry>(page, `/api/v1/entities/${entityId}/canonize`);
  const published = entry.change_set.ops.find((o) => o.event.type === "CapsuleVersionPublished");
  expect(published!.event.manifest_sha256).toBe(finalSha);
  const approvedItems = await api<{ items: { asset: { id: string } }[] }>(
    page,
    `/api/v1/entities/${entityId}/capsule?status=approved&limit=100`,
  );
  expect(entry.manifest.items.map((i) => i.asset_id).sort()).toEqual(
    approvedItems.items.map((i) => i.asset.id).sort(),
  );
  const pending = await api<{ entity: { lifecycle: string } }>(
    page,
    `/api/v1/entities/${entityId}`,
  );
  expect(pending.entity.lifecycle).toBe("candidate");

  await page.getByTestId("approve-canon").click();
  await expect(page.getByTestId("toast")).toContainText("Arthur Penn est au canon");
  await expect(page).toHaveURL(/[?&]step=14/);
  await expect(canon).toHaveAttribute("data-phase", "done");
  await expect(canon.locator('header [data-slot="lifecycle-badge"]')).toHaveText("Canon v1");
  await expect(page.getByTestId("canon-done")).toContainText("Arthur Penn est au canon");

  // 14 · « Expérimenter avec Arthur Penn »: a free exploration whose prompt mentions him; the
  // mention and the @ picker carry the seal.
  await page.getByTestId("experiment-with").click();
  await expect(page).toHaveURL(new RegExp(`/u/${universe.slug}/lab/[0-9a-f-]{36}$`));
  await expect(page.getByTestId("exploration-title")).toHaveText("Expérimenter avec Arthur Penn");
  const prompt = page.getByRole("textbox", { name: "Prompt" });
  const pill = prompt.locator('[data-slot="mention-pill"]');
  await expect(pill).toContainText("Arthur Penn");
  await expect(pill.locator('[data-slot="lifecycle-badge"]')).toHaveAttribute(
    "aria-label",
    "Canon v1",
  );
  await prompt.click();
  await page.keyboard.press("End");
  await page.keyboard.type("@Arth");
  const option = page.getByTestId("mention-menu").getByRole("option", { name: /Arthur Penn/ });
  await expect(option).toBeVisible();
  await expect(option.locator('[data-slot="lifecycle-badge"]')).toHaveAttribute(
    "aria-label",
    "Canon v1",
  );
  await page.keyboard.press("Escape");
  for (let i = 0; i < "@Arth".length; i++) await page.keyboard.press("Backspace");
  await page.keyboard.type("walks through the rain at night");

  // L1-11: a video with him. The composer switches to video, whose duration and ratio the
  // picker offers; his references are those of capsule v1, his anchor first.
  const switcher = page.getByTestId("media-switch");
  await switcher.locator('[data-media="video"]').click();
  await expect(switcher.locator('[data-media="video"]')).toHaveAttribute("aria-pressed", "true");
  await page.getByTestId("composer-settings").click();
  const picker = page.getByTestId("model-picker");
  await picker.locator('[data-param="duration"]').fill(String(VIDEO_S));
  await picker.locator('[data-param="ratio"]').selectOption("16:9");
  const canonEntry = await api<{
    manifest: { items: { asset_id: string; sha256: string; media: string }[]; anchors: string[] };
  }>(page, `/api/v1/entities/${entityId}/canonize`);
  const images = canonEntry.manifest.items.filter((i) => i.media === "image");
  const anchorSha = images.find((i) => i.asset_id === canonEntry.manifest.anchors[0])!.sha256;
  const auto = page.locator('[data-testid="planned-reference"][data-source="auto"]');
  await expect(auto).toHaveCount(images.length);
  expect((await auto.evaluateAll((n) => n.map((e) => e.dataset.assetId!))).sort()).toEqual(
    images.map((i) => i.asset_id).sort(),
  );
  // Folded on one line (ST-23); unfolded, each reason (the chip's tooltip) names the capsule
  // version it comes from.
  await page.getByTestId("reference-fold").click();
  await expect(auto.locator('[title$="· capsule v1"]')).toHaveCount(images.length);
  await expect(page.getByTestId("launch")).toHaveText(/Générer la vidéo/);
  await expect(page.getByTestId("launch")).toBeEnabled();
  await page.getByTestId("launch").click();

  const videoGroup = page.getByTestId("generation-group").first();
  await expect(videoGroup.getByTestId("generation-video")).toHaveText(`${VIDEO_S} s · 16:9`);
  await expect(videoGroup).toHaveAttribute("data-status", "completed", { timeout: 90_000 });
  const videoDetail = await api<{
    request: {
      prompt: string;
      instruction?: string;
      duration: number;
      ratio: string;
      references: { sha256: string }[];
    };
    outputs: { asset: { id: string; sha256: string; duration_ms: number; fps: number } }[];
  }>(page, `/api/v1/generations/${(await videoGroup.getAttribute("data-generation-id"))!}`);
  const sent = videoDetail.request;
  expect([sent.duration, sent.ratio]).toEqual([VIDEO_S, "16:9"]);
  expect(sent.references.map((r) => r.sha256).sort()).toEqual(images.map((i) => i.sha256).sort());
  expect(sent.references[0]!.sha256).toBe(anchorSha);

  // The card plays its own bytes, for the duration asked (± 1 frame), in the expected colour.
  const [clip] = videoDetail.outputs;
  const frame = 1 / clip!.asset.fps;
  expect(Math.abs(clip!.asset.duration_ms / 1000 - VIDEO_S)).toBeLessThanOrEqual(frame);
  const cardVideo = videoGroup.getByTestId("card-video");
  await expect(cardVideo).toHaveAttribute("src", `/api/v1/assets/${clip!.asset.id}/content`);
  const clipBytes = await fetchBytes(page, (await cardVideo.getAttribute("src"))!);
  expect(sha256Hex(clipBytes)).toBe(clip!.asset.sha256);
  await expect
    .poll(() => cardVideo.evaluate((v: HTMLVideoElement) => v.readyState))
    .toBeGreaterThanOrEqual(1);
  const shownS = await cardVideo.evaluate((v: HTMLVideoElement) => v.duration);
  expect(Math.abs(shownS - VIDEO_S)).toBeLessThanOrEqual(frame);
  // Its frames are painted with the fingerprint of output 0 (prompt and first reference).
  const decoded = await videoFrame(page, clipBytes, VIDEO_S / 2);
  expect(decoded.width / decoded.height).toBeCloseTo(16 / 9, 2);
  const expectedColour = fingerprintColour(
    fingerprintText(sent.prompt, sent.instruction ?? ""),
    anchorSha,
    0,
  );
  expect(closeTo(decoded.centre, expectedColour, VIDEO_TOLERANCE)).toBe(true);
  await videoGroup.getByTestId("output-card").hover();
  await expect
    .poll(() => cardVideo.evaluate((v: HTMLVideoElement) => v.currentTime))
    .toBeGreaterThan(0);
  // The viewer plays it too.
  await videoGroup.getByTestId("output-card").locator("[data-output-button]").dblclick();
  const viewerVideo = page.getByTestId("viewer-video");
  await expect(viewerVideo).toHaveAttribute("src", `/api/v1/assets/${clip!.asset.id}/content`);
  await page.getByRole("button", { name: "Lecture" }).click();
  await expect
    .poll(() => viewerVideo.evaluate((v: HTMLVideoElement) => v.currentTime))
    .toBeGreaterThan(0.2);
  await page.keyboard.press("Escape");

  // The library card: the badge « Canon v1 » and the entity's main image (the concept chosen
  // last), as its thumbnail's bytes.
  await page.goto(`/u/${universe.slug}/library`);
  const arthurCard = page.locator('[data-testid="entity-card"]', { hasText: "Arthur Penn" });
  await expect(arthurCard).toHaveAttribute("data-lifecycle", "canonical");
  await expect(arthurCard.locator('[data-slot="lifecycle-badge"]')).toHaveText("Canon v1");
  const main = await api<{ meta: { thumbnail_asset_id?: string } }>(
    page,
    `/api/v1/assets/${others[0]!.asset.id}`,
  );
  const thumb = await api<{ sha256: string }>(
    page,
    `/api/v1/assets/${main.meta.thumbnail_asset_id}`,
  );
  const cardImage = arthurCard.getByTestId("entity-card-image");
  await expect(cardImage).toBeVisible();
  expect(sha256Hex(await fetchBytes(page, (await cardImage.getAttribute("src"))!))).toBe(
    thumb.sha256,
  );
  expect(otherSha).toBe(
    (await api<{ sha256: string }>(page, `/api/v1/assets/${others[0]!.asset.id}`)).sha256,
  );
  await arthurCard.click();
  await expect(page.getByRole("heading", { name: "Arthur Penn", level: 1 })).toBeVisible();
  await expect(
    page.locator('h1 + [data-slot="lifecycle-badge"], h1 ~ [data-slot="lifecycle-badge"]'),
  ).toHaveText("Canon v1");
});
