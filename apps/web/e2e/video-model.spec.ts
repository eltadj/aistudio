import { type Page, expect, test } from "@playwright/test";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
import { episodeAt, get, post } from "./episodes";
import { login } from "./helpers";
import { fetchBytes, videoFrame } from "./media";
import { detail, newest, picker, shot, universe } from "./studio-model";

// ST-51, asked by the creator: which model films, chosen and changed at any moment, like the one
// that draws. One choice for the whole studio, so these run alone (`studio-wide` in
// playwright.config.ts). Two fakes stand for two models: `fake.video` (makes and changes videos,
// nothing to set) and `fake.video-fine` (new videos only, from five seconds, a definition and the
// words sent as written, like HeyGen Video 1).

const PLAIN = "fake.video";
const FINE = "fake.video-fine";
const STUDIO = "Au choix du studio";

const { bar, menu, choose } = picker("video");

/** As before anyone chose; a model remembers its own settings, so they are put back too. */
const reset = async (page: Page) => {
  for (const data of [
    { backend_id: FINE, params: { resolution: "768p", enhancement: "disabled" } },
    { backend_id: null },
  ]) {
    const r = await page.request.put("/api/v1/video-model", { data });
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

test("the choice made in the bar films everywhere: a prompt, a change, Claude's card, a movement", async ({
  page,
}, info) => {
  test.setTimeout(240_000);
  const { id: universeId, slug } = await universe(page);
  const x = await post<{ id: string }>(page, `/universes/${universeId}/explorations`, {
    kind: "character",
    title: "Arthur",
  });

  // ----- from the top bar: the studio's own choice, then each model with the price of a clip
  await expect(bar(page)).toContainText(STUDIO);
  await bar(page).click();
  const lines = menu(page).locator("[data-backend]");
  await expect(lines).toHaveCount(3);
  await expect(lines.first()).toContainText(STUDIO);
  await expect(menu(page).getByRole("radio").first()).toBeChecked();
  await expect(lines.nth(1)).toContainText("$");
  await expect(menu(page).locator("[data-manner]")).toHaveCount(0);
  await menu(page).locator(`[data-backend="${FINE}"]`).getByRole("radio").click();
  await expect(menu(page).locator('[data-manner="resolution"] label')).toHaveText([
    /^480p/,
    /^768p/,
    /^1080p/,
    /^2K/,
  ]);
  await expect(menu(page).locator('[data-manner="enhancement"] label')).toHaveCount(4);
  await shot(page, info, "1-menu");
  await page.keyboard.press("Escape");
  await choose(page, bar(page), null, ["resolution", "1080p"]);

  // ----- a prompt of the Lab
  await page.goto(`/u/${slug}/lab/${x.id}?step=4`);
  await expect(bar(page)).toHaveAttribute("data-backend", FINE);
  await page.getByTestId("media-switch").getByRole("button", { name: "Vidéo" }).click();
  await expect(page.getByTestId("composer-settings")).toContainText("1080p · 6 s · 9:16");
  await page.getByRole("textbox", { name: "Prompt" }).click();
  await page.keyboard.type("Un gardien de nuit lève sa lanterne");
  await page.getByTestId("launch").click();
  const first = await newest(page, x.id, 1);
  expect([first.backend_id, first.spec.params.resolution]).toEqual([FINE, "1080p"]);
  const clip = first.outputs[0]!;
  const video = page.getByTestId("stage-video");
  await page.locator(`[data-output-id="${clip.id}"] [data-output-button]`).first().click();
  await expect(video).toBeVisible();
  const frame = await videoFrame(
    page,
    await fetchBytes(page, `/api/v1/assets/${clip.asset.id}/content`),
    0.5,
  );
  expect(frame.durationS).toBeCloseTo(6, 0);
  expect(frame.width / frame.height).toBeCloseTo(9 / 16, 1);

  // ----- its settings in the prompt are the same choice
  await page.getByTestId("composer-settings").click();
  const settings = page.getByTestId("model-picker");
  await expect(settings.getByLabel("Modèle")).toHaveValue(FINE);
  await settings.getByLabel("Définition").selectOption({ label: "2K" });
  await expect(bar(page)).toContainText("2K");
  await page.getByTestId("composer-settings").click();

  // ----- it only makes new videos: a change goes to one that can, and that is said
  await page.locator(`[data-output-id="${clip.id}"] [data-output-button]`).first().dblclick();
  const viewer = page.getByTestId("viewer");
  await viewer.getByRole("button", { name: "Modifier la vidéo" }).click();
  await expect(viewer.getByTestId("zone-unable")).toHaveText(
    `${FINE} (test) ne modifie pas une vidéo : ${PLAIN} (test) s’en charge.`,
  );
  await expect(viewer.getByTestId("video-model")).toHaveAttribute("data-backend", PLAIN);
  await shot(page, info, "2-modifier");
  await page.keyboard.press("Escape");
  if (await viewer.isVisible()) await page.keyboard.press("Escape");
  await expect(viewer).toBeHidden();

  // ----- a card of Claude: for the choice of now, changed before its launch, alone
  await page.getByTestId("media-switch").getByRole("button", { name: "Image" }).click();
  await page.getByTestId("launch").click();
  const still = await newest(page, x.id, 2);
  await page
    .locator(`[data-output-id="${still.outputs[0]!.id}"] [data-output-button]`)
    .first()
    .click();
  await page.getByRole("textbox", { name: "Message à Claude" }).click();
  await page.keyboard.type("anime cette image");
  await expect(page.getByTestId("claude-cost")).toContainText("$");
  await page.keyboard.press("ControlOrMeta+Enter");
  const card = page.getByTestId("chat-card").last();
  const its = card.getByTestId("card-model");
  await expect(its).toHaveAttribute("data-backend", FINE, { timeout: 20_000 });
  await expect(its).toContainText("2K");
  await its.click();
  // One card has a model, never « Au choix du studio ».
  await expect(menu(page).locator("[data-backend]")).toHaveCount(2);
  await menu(page).locator(`[data-backend="${PLAIN}"]`).getByRole("radio").click();
  await expect(its).toHaveAttribute("data-backend", PLAIN);
  await page.keyboard.press("Escape");
  await shot(page, info, "3-carte");
  await expect(bar(page)).toHaveAttribute("data-backend", FINE);
  await expect(card.getByTestId("card-launch")).toBeEnabled({ timeout: 15_000 });
  await card.getByTestId("card-launch").click();
  await expect(card).toHaveAttribute("data-launched", "true", { timeout: 20_000 });
  const animated = await newest(page, x.id, 3);
  expect(animated.backend_id).toBe(PLAIN);

  // ----- the movements of a sheet are videos too
  await post(page, `/explorations/${x.id}/concept`, { output_id: still.outputs[0]!.id });
  await page.goto(`/u/${slug}/lab/${x.id}?step=7`);
  const setup = page.getByTestId("sheet-setup");
  await expect(setup.getByTestId("image-model")).toBeVisible();
  await expect(setup.getByTestId("video-model")).toHaveCount(0);
  await setup.getByRole("checkbox", { name: /Mouvements/ }).check();
  await expect(setup.getByTestId("video-model")).toHaveAttribute("data-backend", FINE);
  await shot(page, info, "4-mouvements");
});

test("an episode: its clips by the model chosen, one made again by another", async ({
  page,
}, info) => {
  test.setTimeout(240_000);
  interface Clip {
    model: string;
    unit: { id: string; key: string; duration_s: number };
    next: { model: string };
    takes: { model: string; status: string; generation_id: string }[];
  }
  const { items } = await get<{ items: { id: string; slug: string }[] }>(page, "/universes");
  const moon = items.find((u) => u.slug === "moon-laundromat")!;
  const id = await episodeAt(page, moon.id, "Gus apprend à danser", "clips");
  const clips = async () => (await get<{ clips: Clip[] }>(page, `/episodes/${id}/clips`)).clips;

  // Nobody chose: the first model of the catalogue, unless the trials found a better one.
  await page.goto(`/e/${id}?tab=clips`);
  const sentence = page.getByTestId("clips-model");
  await expect(sentence).toContainText(`avec ${PLAIN}, son compris`);
  const here = page.getByRole("main").getByTestId("video-model").first();
  await expect(here).toContainText(STUDIO);
  await choose(page, here, FINE, ["resolution", "1080p"]);
  // Every clip is prepared and priced again for it.
  await expect(sentence).toContainText(`avec ${FINE}, son compris`, { timeout: 20_000 });
  await shot(page, info, "5-avant");

  await expect(page.getByTestId("episode-action")).toBeEnabled({ timeout: 15_000 });
  await page.getByTestId("episode-action").click();
  await page
    .getByRole("alertdialog", { name: "Confirmer la dépense" })
    .getByRole("button", { name: "Confirmer" })
    .click();
  await expect
    .poll(async () => (await clips()).map((c) => c.takes[0]?.status), { timeout: 150_000 })
    .toEqual((await clips()).map(() => "needs_review"));
  const filmed = await clips();
  for (const clip of filmed) expect(clip.takes.at(-1)!.model).toBe(FINE);
  const one = await detail(page, filmed[0]!.takes[0]!.generation_id);
  expect([one.backend_id, one.spec.params.resolution]).toEqual([FINE, "1080p"]);

  // ----- another model from now on: what is filmed does not move
  await choose(page, bar(page), PLAIN);
  await expect.poll(async () => (await clips())[0]!.next.model).toBe(PLAIN);
  const after = await clips();
  expect(after.map((c) => [c.model, c.takes])).toEqual(filmed.map((c) => [c.model, c.takes]));
  await expect(page.getByTestId("episode-action")).toContainText(/Garder (la|les) .*prête/);

  // ----- one of them again: who will film it is said, then said of each take
  const card = page.getByTestId("clip").first();
  await card.getByTestId("redo-clip-open").click();
  const ask = page.getByRole("dialog");
  await expect(ask).toContainText(`Cette fois, c’est ${PLAIN} qui filme`);
  await shot(page, info, "6-refaire");
  await expect(ask.getByTestId("redo-clip")).toBeEnabled({ timeout: 15_000 });
  await ask.getByTestId("redo-clip").click();
  await expect(card.getByTestId("take-model")).toHaveText([PLAIN, FINE], { timeout: 90_000 });
  await expect
    .poll(async () => (await clips())[0]!.takes[0]!.status, { timeout: 60_000 })
    .toBe("needs_review");
  const [again, ...others] = await clips();
  expect([again!.model, again!.takes.map((t) => t.model)]).toEqual([PLAIN, [PLAIN, FINE]]);
  expect(others.map((c) => c.model)).toEqual(others.map(() => FINE));
  await shot(page, info, "7-deux-prises");
});
