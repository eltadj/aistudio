import { type Locator, type Page, type TestInfo, expect, test } from "@playwright/test";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
import { episodeAt, get, post } from "./episodes";
import { login } from "./helpers";
import { draw, fetchBytes, pixels } from "./media";

// ST-35, asked by the creator: which model makes the images, and its quality, chosen and changed
// at any moment, at every step. One choice for the whole studio, so these run alone
// (`studio-wide` in playwright.config.ts). Two fakes stand for two models: `fake.image` (sizes,
// nothing to set) and `fake.image-fine` (framed by ratio, five qualities, like ChatGPT Image).

const PLAIN = "fake.image";
const FINE = "fake.image-fine";

interface Generation {
  id: string;
  status: string;
  backend_id: string;
  operator: string;
  spec: { params: Record<string, unknown> };
  outputs: { id: string; asset: { id: string; width: number; height: number } }[];
  sheet: { set: string; cells: { key: string }[] } | null;
}

const bar = (page: Page) => page.getByRole("banner").getByTestId("image-model");
const menu = (page: Page) => page.getByTestId("image-model-menu");

/** Opens the choice from `control` and changes it; the button says it at once. */
async function choose(page: Page, control: Locator, model: string | null, quality?: string) {
  await control.click();
  await expect(menu(page)).toBeVisible();
  if (model) {
    await menu(page).locator(`[data-backend="${model}"]`).getByRole("radio").click();
    await expect(control).toHaveAttribute("data-backend", model);
  }
  if (quality) {
    await menu(page)
      .locator('[data-manner="quality"]')
      .getByRole("radio", { name: new RegExp(`^${quality}`) })
      .click();
    await expect(control).toContainText(quality);
  }
  await page.keyboard.press("Escape");
  await expect(menu(page)).toHaveCount(0);
}

const detail = (page: Page, id: string) => get<Generation>(page, `/generations/${id}`);

/** Every generation of an exploration, the newest first. */
async function made(page: Page, exploration: string): Promise<Generation[]> {
  const { items } = await get<{ items: { id: string }[] }>(
    page,
    `/generations?exploration_id=${exploration}&limit=50`,
  );
  return Promise.all(items.map((g) => detail(page, g.id)));
}

/** The newest generation once `count` exist and it is done. */
async function newest(page: Page, exploration: string, count: number): Promise<Generation> {
  await expect
    .poll(
      async () => {
        const all = await made(page, exploration);
        return all.length === count && all[0]!.status === "completed" ? "done" : all.length;
      },
      { timeout: 60_000 },
    )
    .toBe("done");
  return (await made(page, exploration))[0]!;
}

async function shot(page: Page, info: TestInfo, name: string) {
  const path = info.outputPath(`${name}.png`);
  await page.screenshot({ path });
  await info.attach(name, { path, contentType: "image/png" });
}

async function universe(page: Page) {
  const slug = `modele-${Date.now().toString(36)}${Math.floor(Math.random() * 1296).toString(36)}`;
  const { id } = await post<{ id: string }>(page, "/universes", { slug, name: slug });
  return { id, slug };
}

/** As before anyone chose; each model remembers its own settings, so they are put back too. */
const reset = async (page: Page) => {
  for (const [backend_id, params] of [
    [FINE, { quality: "high" }],
    [PLAIN, {}],
  ] as const) {
    const r = await page.request.put("/api/v1/image-model", { data: { backend_id, params } });
    expect(r.ok(), await r.text()).toBe(true);
  }
};

test.describe.configure({ mode: "serial" });

test.beforeEach(async ({ page }) => {
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
  await reset(page);
  await page.reload();
});

test.afterEach(({ page }) => reset(page));

test("the choice made anywhere is the one everywhere: prompt, variation, part of an image, Claude's card", async ({
  page,
}, info) => {
  test.setTimeout(240_000);
  const { id: universeId, slug } = await universe(page);
  const x = await post<{ id: string }>(page, `/universes/${universeId}/explorations`, {
    kind: "character",
    title: "Arthur",
  });

  // ----- from the top bar, each model and each quality with its price
  await expect(bar(page)).toHaveAttribute("data-backend", PLAIN);
  await bar(page).click();
  await expect(menu(page).locator("[data-backend]")).toHaveCount(2);
  await expect(menu(page).locator("[data-backend]").first()).toContainText("$");
  await menu(page).locator(`[data-backend="${FINE}"]`).getByRole("radio").click();
  await expect(menu(page).locator('[data-manner="quality"] label')).toHaveText([
    /^Basse/,
    /^Moyenne/,
    /^Haute/,
    /^Très haute/,
    /^Maximale/,
  ]);
  await expect(
    menu(page).locator('[data-manner="quality"]').getByTestId("option-price").first(),
  ).toContainText("$");
  await expect(
    menu(page)
      .getByRole("radio", { name: /^Haute/ })
      .first(),
  ).toBeChecked();
  await shot(page, info, "1-menu");
  await page.keyboard.press("Escape");
  await choose(page, bar(page), null, "Maximale");

  // It is kept: another page, the same choice, and the prompt says it before launching.
  await page.goto(`/u/${slug}/lab/${x.id}?step=4`);
  await expect(bar(page)).toHaveAttribute("data-backend", FINE);
  await expect(page.getByTestId("composer-settings")).toContainText("Maximale · 3:4");
  await page.getByRole("textbox", { name: "Prompt" }).click();
  await page.keyboard.type("Un gardien de nuit au manteau jaune");
  await page.getByTestId("launch").click();
  const first = await newest(page, x.id, 1);
  expect([first.backend_id, first.spec.params.quality]).toEqual([FINE, "max"]);
  const image = first.outputs[0]!;
  expect(image.asset.width / image.asset.height).toBeCloseTo(3 / 4, 1);
  const shown = page.locator(`[data-output-id="${image.id}"] img`).first();
  await expect(shown).toBeVisible();
  const bytes = await fetchBytes(page, `/api/v1/assets/${image.asset.id}/content`);
  const drawn = await pixels(page, bytes, "centre");
  expect([drawn.width, drawn.height]).toEqual([image.asset.width, image.asset.height]);

  // ----- its settings in the prompt are the same choice
  await page.getByTestId("composer-settings").click();
  const picker = page.getByTestId("model-picker");
  await expect(picker.getByLabel("Qualité")).toHaveValue("max");
  await picker.getByLabel("Qualité").selectOption({ label: "Basse" });
  await expect(bar(page)).toContainText("Basse");
  await page.getByTestId("composer-settings").click();

  // ----- a variation, by the other model this time, in the frame of its image
  await page.locator(`[data-output-id="${image.id}"] [data-output-button]`).first().click();
  await page.getByRole("button", { name: "Variation", exact: true }).click();
  const variation = page.getByTestId("variation");
  await expect(variation.getByTestId("image-model")).toHaveAttribute("data-quality", "low");
  await choose(page, variation.getByTestId("image-model"), PLAIN);
  await shot(page, info, "2-variation");
  await variation.getByTestId("launch-variation").click();
  const second = await newest(page, x.id, 2);
  expect([second.backend_id, second.operator]).toEqual([PLAIN, "variation"]);
  expect(second.spec.params).not.toHaveProperty("quality");
  await expect(page.getByTestId("composer-settings")).toContainText("fake.image (test)");

  // ----- part of an image, from the viewer
  await page.locator(`[data-output-id="${image.id}"] [data-output-button]`).first().dblclick();
  const viewer = page.getByTestId("viewer");
  await viewer.getByTestId("viewer-zone").click();
  await draw(page, viewer.getByTestId("zone-layer"), [
    [0.25, 0.1],
    [0.75, 0.3],
  ]);
  const zone = viewer.getByTestId("zone-panel");
  await choose(page, zone.getByTestId("image-model"), FINE);
  await expect(zone.getByTestId("zone-precision")).toContainText("suit exactement le contour");
  await expect(zone.getByTestId("image-model")).toHaveAttribute("data-quality", "low");
  await viewer.getByRole("textbox", { name: "Ce qui change dans la zone" }).click();
  await page.keyboard.type("un bonnet rouge");
  await expect(viewer.getByTestId("zone-launch")).toBeEnabled({ timeout: 15_000 });
  await shot(page, info, "3-zone");
  await viewer.getByTestId("zone-launch").click();
  await expect(viewer).toBeHidden();
  const third = await newest(page, x.id, 3);
  expect([third.backend_id, third.operator]).toEqual([FINE, "edit"]);
  expect(third.spec.params.quality).toBe("low");

  // ----- a card of Claude: made for the choice of now, changed before its launch, alone
  await page.locator(`[data-output-id="${image.id}"] [data-output-button]`).first().click();
  await page.getByTestId("chat-panel").getByRole("button", { name: "Change sa veste" }).click();
  const message = page.getByRole("textbox", { name: "Message à Claude" });
  await expect(message).toHaveText("Change sa veste");
  await expect(message).toBeFocused();
  await expect(page.getByTestId("claude-cost")).toContainText("$");
  await page.keyboard.press("ControlOrMeta+Enter");
  const card = page.getByTestId("chat-card").last();
  const its = card.getByTestId("card-model");
  await expect(its).toHaveAttribute("data-backend", FINE, { timeout: 20_000 });
  await expect(its).toHaveAttribute("data-quality", "low");
  await its.click();
  // An edit keeps the frame of its image: there is no resolution to choose.
  await expect(menu(page).locator("[data-manner]")).toHaveCount(2);
  await menu(page)
    .getByRole("radio", { name: /^Très haute/ })
    .click();
  await expect(its).toHaveAttribute("data-quality", "xhigh");
  await shot(page, info, "4-carte");
  await page.keyboard.press("Escape");
  await expect(bar(page)).toContainText("Basse"); // the studio's own choice has not moved
  await expect(card.getByTestId("card-launch")).toBeEnabled({ timeout: 15_000 });
  await card.getByTestId("card-launch").click();
  await expect(card).toHaveAttribute("data-launched", "true", { timeout: 20_000 });
  await newest(page, x.id, 5);
  const both = (await made(page, x.id)).slice(0, 2);
  expect(both.map((g) => [g.backend_id, g.spec.params.quality])).toEqual([
    [FINE, "xhigh"],
    [FINE, "xhigh"],
  ]);
});

test("a sheet: made by one model, an image of it made again by another; the Autopilot too", async ({
  page,
}, info) => {
  test.setTimeout(240_000);
  const { id: universeId, slug } = await universe(page);
  const x = await post<{ id: string }>(page, `/universes/${universeId}/explorations`, {
    kind: "character",
    title: "Arthur",
  });
  const concept = await post<{ id: string }>(page, "/generations", {
    exploration_id: x.id,
    spec_draft: {
      ir_version: "1",
      media: "image",
      operator: "generate",
      backend_id: PLAIN,
      prompt: "Un gardien de nuit au manteau jaune",
      params: { size: "832x1216" },
      n_outputs: 1,
    },
  });
  await expect
    .poll(async () => (await detail(page, concept.id)).outputs.length, { timeout: 30_000 })
    .toBe(1);
  const output = (await detail(page, concept.id)).outputs[0]!;
  await post(page, `/explorations/${x.id}/concept`, { output_id: output.id });

  // ----- comparing concepts: an edit by the model in force
  await page.goto(`/u/${slug}/lab/${x.id}?step=7`);
  const setup = page.getByTestId("sheet-setup");
  await choose(page, setup.getByTestId("image-model"), FINE, "Moyenne");
  await setup.getByRole("checkbox", { name: /Expressions/ }).uncheck();
  await expect(page.getByTestId("launch-sheet")).toBeEnabled({ timeout: 15_000 });
  await shot(page, info, "5-planche");
  await page.getByTestId("launch-sheet").click();
  const confirm = page.getByRole("button", { name: /^Confirmer/ });
  if (await confirm.isVisible().catch(() => false)) await confirm.click();
  const cells = page.locator('[data-testid="sheet-cell"][data-state="done"]');
  await expect(cells.first()).toBeVisible({ timeout: 60_000 });
  await expect(page.locator('[data-testid="sheet-cell"]:not([data-state="done"])')).toHaveCount(0, {
    timeout: 120_000,
  });
  const sheet = (await made(page, x.id)).filter((g) => g.sheet !== null);
  expect(sheet.length).toBeGreaterThan(0);
  expect(new Set(sheet.map((g) => `${g.backend_id} ${g.spec.params.quality}`))).toEqual(
    new Set([`${FINE} medium`]),
  );

  // ----- one image of it again, by the other model
  await choose(page, bar(page), PLAIN);
  await cells.first().click();
  await page.getByTestId("stage-regenerate").click();
  await expect
    .poll(async () => (await made(page, x.id)).filter((g) => g.sheet !== null).length, {
      timeout: 60_000,
    })
    .toBe(sheet.length + 1);
  expect((await made(page, x.id))[0]!.backend_id).toBe(PLAIN);

  // ----- the Autopilot says what will make its images, and it is changed there
  const other = await post<{ id: string }>(page, `/universes/${universeId}/explorations`, {
    kind: "character",
    title: "Berthe",
  });
  await page.goto(`/u/${slug}/lab/${other.id}?step=2`);
  await page.getByRole("textbox", { name: "Description" }).click();
  await page.keyboard.type("Une horlogère aux lunettes rondes");
  await page.getByTestId("mode-switcher").getByRole("radio", { name: "Auto" }).click();
  const box = page.getByTestId("autopilot-envelope");
  await choose(page, box.getByTestId("image-model"), FINE, "Basse");
  await shot(page, info, "6-autopilot");
  await expect(page.getByTestId("autopilot-start")).toBeEnabled({ timeout: 15_000 });
  await page.getByTestId("autopilot-start").click();
  await expect
    .poll(async () => (await made(page, other.id)).length, { timeout: 90_000 })
    .toBeGreaterThan(0);
  const [picture] = (await made(page, other.id)).slice(-1);
  expect([picture!.backend_id, picture!.spec.params.quality]).toEqual([FINE, "low"]);
  await page.getByTestId("autopilot-take-back").first().click();
});

test("an episode: its storyboard by one model, one shot drawn again by another", async ({
  page,
}, info) => {
  test.setTimeout(240_000);
  const { items } = await get<{ items: { id: string; slug: string }[] }>(page, "/universes");
  const moon = items.find((u) => u.slug === "moon-laundromat")!;
  await choose(page, bar(page), FINE, "Haute");
  const id = await episodeAt(page, moon.id, "Mira apprend à siffler", "animatic_gate");
  interface Board {
    shots: { key: string; image: { id: string; width: number; height: number } | null }[];
  }
  const board = () => get<Board>(page, `/episodes/${id}/storyboard`);
  const before = await board();
  expect(before.shots.every((s) => s.image)).toBe(true);

  await page.goto(`/e/${id}?tab=storyboard`);
  await expect(page.getByTestId("shot-card")).toHaveCount(before.shots.length);
  // Another model: what is drawn stays as it is, nothing is out of date.
  const main = page.getByTestId("episode-action");
  const next = await main.textContent();
  await choose(page, page.getByRole("main").getByTestId("image-model").first(), PLAIN);
  await expect(main).toHaveText(next!);
  expect((await board()).shots).toEqual(before.shots);
  await shot(page, info, "7-storyboard");

  await page.getByTestId("shot-card").first().click();
  await page.getByTestId("shot-inspector").getByTestId("redraw-shot-open").click();
  await page.getByRole("dialog").getByTestId("redraw-shot").click();
  await expect
    .poll(async () => (await board()).shots[0]!.image?.id, { timeout: 60_000 })
    .not.toBe(before.shots[0]!.image!.id);
  const after = await board();
  expect(after.shots.slice(1)).toEqual(before.shots.slice(1));
});
