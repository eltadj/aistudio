import { expect, test, type Page, type TestInfo } from "@playwright/test";
import type { components } from "@studio/ts-types/api";
import { readFile } from "node:fs/promises";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
import { chooseUniverse, login } from "./helpers";
import { fetchBytes, sha256Hex } from "./media";

// M5-08, by clicks only: an idea becomes a script, the script a storyboard, the storyboard
// clips, the clips a film with its files. Each step is priced before it is launched, and nothing passes a gate alone.

interface Detail {
  id: string;
  media: string;
  request: { prompt: string; references: { sha256: string }[] } | null;
}

async function api<T>(page: Page, path: string): Promise<T> {
  const response = await page.request.get(path);
  expect(response.ok(), path).toBe(true);
  return (await response.json()) as T;
}

/** What was sent for an image: found by the image itself, as a person would from the gallery. */
async function requestOf(page: Page, episodeId: string, sha256: string) {
  const { universe_id } = await api<{ universe_id: string }>(page, `/api/v1/episodes/${episodeId}`);
  const { items } = await api<{
    items: { id: string; outputs: { asset: { sha256: string } }[] }[];
  }>(page, `/api/v1/generations?universe_id=${universe_id}&limit=50`);
  const made = items.find((g) => g.outputs.some((o) => o.asset.sha256 === sha256))!;
  return (await api<Detail>(page, `/api/v1/generations/${made.id}`)).request!;
}

/** A capture kept with the run. */
async function shot(page: Page, info: TestInfo, name: string) {
  const path = info.outputPath(`episode-${name}.png`);
  await page.screenshot({ path });
  await info.attach(name, { path, contentType: "image/png" });
}

const status = (page: Page, value: string) =>
  expect(page.getByTestId("episode")).toHaveAttribute("data-status", value, { timeout: 60_000 });

/** From the home of the demo universe to an episode that has its idea. */
async function newEpisode(page: Page, idea: string) {
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
  await chooseUniverse(page, "Moon Laundromat");
  await page.getByRole("link", { name: "Production" }).click();
  // The form is open by itself in a universe without an episode.
  const form = page.getByRole("textbox", { name: "Que se passe-t-il ?" });
  const opens = page.getByTestId("open-new-episode");
  await expect(form.or(opens)).toBeVisible({ timeout: 15_000 });
  if (await opens.isVisible()) await opens.click();
  await form.fill(idea);
  await page.getByTestId("create-episode").click();
  await expect(page).toHaveURL(/\/e\/[0-9a-f-]{36}/);
  return page.url().match(/e\/([0-9a-f-]{36})/)![1]!;
}

const main = (page: Page) => page.getByTestId("episode-action");

/** Presses the main button of the bar; `paid`: its price is beside it before the click. */
async function press(page: Page, label: string | RegExp, { paid = true } = {}) {
  await expect(main(page)).toContainText(label, { timeout: 30_000 });
  const price = page.getByTestId("episode-action-cost");
  if (paid) await expect(price).toContainText(/environ \d+,\d\d/, { timeout: 15_000 });
  await expect(main(page)).toBeEnabled({ timeout: 15_000 });
  await main(page).click();
}

interface Board {
  shots: {
    key: string;
    image: { id: string; sha256: string } | null;
    overrides: unknown[];
    unit_key: string;
  }[];
}

interface Montage {
  seconds: number;
  moment_shot_id: string;
  cuts: { shot_id: string; start_s: number }[];
  openings: { preview: { sha256: string } }[];
  files: { key: string; asset: { sha256: string; width: number; height: number } }[];
}

interface Clips {
  clips: {
    unit: { key: string };
    next: { references: { asset: { sha256: string }; reference: { item: { role: string } } }[] };
    takes: { status: string; generation_id: string; clip: { sha256: string } | null }[];
  }[];
}

/** The script written and approved, its shots on screen. */
async function toShots(page: Page) {
  await press(page, "Écrire le script");
  await status(page, "script_review");
  await expect(page.getByTestId("scene")).toHaveCount(2);
  await press(page, "Approuver le script");
  await status(page, "blocking");
  await expect(main(page)).toContainText("Dessiner le storyboard", { timeout: 30_000 });
  await expect(page.getByTestId("shot-card")).toHaveCount(6);
}

test("from an idea to its files: script, a reference replaced, animatic, clips, montage", async ({
  page,
}, info) => {
  test.setTimeout(360_000);
  const id = await newEpisode(page, "Mira trouve une lettre dans une machine à laver");
  await shot(page, info, "1-idea");

  // ----- the script, priced, then read and corrected before it is approved
  await press(page, "Écrire le script");
  await status(page, "script_review");
  await expect(page.getByTestId("scene")).toHaveCount(2);
  await expect(page.getByLabel(/^Réplique de Mira/).first()).toHaveValue("Tu as entendu ça ?");
  const changes = page.getByTestId("canon-changes");
  await expect(changes).toContainText("Fait : Une lettre était cachée");
  await expect(changes.getByTestId("canon-group").filter({ hasText: "Mira" })).toContainText(
    "Apprend : Une lettre était cachée",
  );
  await expect(page.getByTestId("save-script")).toHaveCount(0);
  await page
    .getByLabel(/^Réplique de Mira/)
    .first()
    .fill("Gus, tu as entendu ?");
  await page.getByTestId("save-script").click();
  await expect(page.getByTestId("save-script")).toHaveCount(0);
  await expect(page.getByLabel(/^Réplique de Mira/).first()).toHaveValue("Gus, tu as entendu ?");
  await shot(page, info, "2-script");
  await press(page, "Approuver le script");

  // ----- the shots: one of Mira's references is replaced by another approved one
  await status(page, "blocking");
  await expect(main(page)).toContainText("Dessiner le storyboard", { timeout: 30_000 });
  await expect(page.getByTestId("shot-card")).toHaveCount(6);
  await page.getByTestId("shot-card").nth(2).click();
  const inspector = page.getByTestId("shot-inspector");
  await expect(inspector).toContainText("Plan 3");
  await expect(inspector).toContainText("Gus, tu as entendu ?");
  const reference = inspector.getByTestId("shot-reference").first();
  const before = await reference.getAttribute("data-asset-id");
  await reference.click();
  const tray = page.getByRole("dialog");
  const other = tray.locator('[data-testid="reference-alternative"]:enabled').first();
  const picked = (await other.getAttribute("data-asset-id"))!;
  expect(picked).not.toBe(before);
  await other.click();
  await expect(inspector.locator(`[data-asset-id="${picked}"][data-source]`)).not.toHaveAttribute(
    "data-source",
    "auto",
  );
  await expect(
    inspector.locator(`[data-testid="shot-reference"][data-asset-id="${before}"]`),
  ).toHaveCount(0);
  // The last shot asks for what the model gets wrong at first: the studio will see it.
  await page.getByTestId("shot-card").nth(5).click();
  await expect(inspector).toContainText("Plan 6");
  const words = inspector.getByTestId("shot-description");
  await words.fill(`${await words.inputValue()} On voit bien ses deux mains.`);
  await inspector.getByRole("button", { name: "Enregistrer" }).click();
  await expect(inspector.getByRole("button", { name: "Enregistrer" })).toHaveCount(0, {
    timeout: 15_000,
  });
  await shot(page, info, "3-shots");

  // ----- its images and its voices, then the animatic
  await press(page, "Dessiner le storyboard");
  await status(page, "animatic_review");
  await expect(page.getByTestId("animatic")).toHaveAttribute("data-current", "true", {
    timeout: 30_000,
  });
  const board = await api<Board>(page, `/api/v1/episodes/${id}/storyboard`);
  expect(board.shots.every((s) => s.image !== null)).toBe(true);
  // What the image was made from is what the person chose.
  const chosen = await api<{ sha256: string }>(page, `/api/v1/assets/${picked}`);
  const drawn = await requestOf(page, id, board.shots[2]!.image!.sha256);
  expect(drawn.references.map((r) => r.sha256)).toContain(chosen.sha256);
  await shot(page, info, "4-animatic");
  await press(page, "Approuver l’animatique", { paid: false });

  // ----- the clips: the price of all of them, then the launch
  await status(page, "generating");
  await expect(page.getByTestId("clip")).not.toHaveCount(0);
  await expect(main(page)).toContainText("Générer les clips");
  await shot(page, info, "5-estimate");
  await press(page, "Générer les clips");
  // The fake clips are free, not having each of them and the film looked at: more than 1 $ is asked.
  await page
    .getByRole("alertdialog", { name: "Confirmer la dépense" })
    .getByRole("button", { name: "Confirmer" })
    .click();
  await expect(main(page)).toContainText(/Garder (la|les) .*prête/, { timeout: 90_000 });
  const clips = page.getByTestId("clip");
  const wanted = await clips.count();
  await expect(page.getByTestId("take-verdict")).toHaveCount(wanted, { timeout: 90_000 });

  // ----- a clip where the studio found a fault: repaired, at its price, then right
  const wrong = page.locator(
    `[data-testid="clip"][data-unit="${board.shots.find((s) => s.key.endsWith("sh06"))!.unit_key}"]`,
  );
  await expect(wrong.getByTestId("take-verdict")).toHaveText("Un défaut à réparer");
  await expect(wrong.getByTestId("defect")).toContainText("Une troisième main apparaît.");
  // It is not kept with the others.
  await expect(main(page)).toContainText(
    wanted > 2 ? `Garder les ${wanted - 1} prises prêtes` : "Garder la prise prête",
  );
  await wrong.getByTestId("repair-open").click();
  const ways = page.getByRole("dialog").getByTestId("repair-way");
  await expect(ways.filter({ hasText: "Conseillé" })).toHaveCount(1);
  await expect(ways.filter({ hasText: "Refaire tout le clip" })).toHaveCount(1);
  await shot(page, info, "6-repair");
  await page.getByTestId("repair").click();
  await expect(wrong.getByTestId("clip-state")).toHaveText("Réparation en cours");
  await expect(wrong.getByTestId("repair-story")).toContainText("C’est réglé.", {
    timeout: 60_000,
  });
  await expect(wrong.getByTestId("take-verdict")).toHaveText("Vérifié : rien à signaler");
  await expect(wrong.getByTestId("take")).toHaveCount(2);
  await expect(main(page)).toContainText(`Garder les ${wanted} prises prêtes`);
  await shot(page, info, "6-takes");
  const made = await api<Clips>(page, `/api/v1/episodes/${id}/clips`);
  const filmed = made.clips.find((c) => c.unit.key === board.shots[2]!.unit_key)!;
  const request = await api<Detail>(
    page,
    `/api/v1/generations/${filmed.takes.at(-1)!.generation_id}`,
  );
  // It opens on the validated image alone, the chosen reference being drawn in it; with the
  // voice of whoever speaks.
  const sent = request.request!.references.map((r) => r.sha256);
  expect(sent[0]).toBe(board.shots[2]!.image!.sha256);
  expect(sent).not.toContain(chosen.sha256);
  expect(filmed.next.references.map((r) => r.asset.sha256)).toEqual(sent);
  expect(filmed.next.references.slice(1).map((r) => r.reference.item.role)).toEqual(["voice"]);
  // The clip on screen is the one stored.
  const src = await clips.first().locator("video").first().getAttribute("src");
  expect(sha256Hex(await fetchBytes(page, src!))).toBe(made.clips[0]!.takes[0]!.clip!.sha256);

  await press(page, /Garder les/, { paid: false });
  await status(page, "final_review");

  // ----- the film: assembled for free, with three openings
  const film = page.getByTestId("montage-film");
  await expect(film).toBeVisible({ timeout: 90_000 });
  await expect(main(page)).toContainText("Approuver et publier", { timeout: 90_000 });
  await expect(page.locator('[data-testid^="opening-"][data-ready="true"]')).toHaveCount(3);
  const cuts = page.getByTestId("cut");
  await expect(cuts).toHaveCount(6);
  const watched = await api<Montage>(page, `/api/v1/episodes/${id}/montage`);
  expect(sha256Hex(await fetchBytes(page, (await film.getAttribute("src"))!))).toBe(
    watched.openings[0]!.preview.sha256,
  );
  await expect
    .poll(() => film.evaluate((v: HTMLVideoElement) => v.duration))
    .toBeCloseTo(watched.seconds, 1);
  // A shot of the strip brings the film there, and says what can be done of it.
  await cuts.nth(2).click();
  await expect(page.getByTestId("montage-shot")).toContainText("Plan 3");
  await expect(page.getByTestId("montage-shot")).toContainText("Gus, tu as entendu ?");
  await expect
    .poll(() => film.evaluate((v: HTMLVideoElement) => v.currentTime))
    .toBeCloseTo(watched.cuts[2]!.start_s, 1);
  await shot(page, info, "7-montage");
  // Another strong moment: only that opening is made again, then it is the one shown.
  await page.getByTestId("set-moment").click();
  await expect(page.getByTestId("opening-moment")).toHaveAttribute("aria-checked", "true");
  await expect(main(page)).toContainText("Approuver et publier", { timeout: 60_000 });
  await expect(film).toBeVisible({ timeout: 30_000 });
  const again = await api<Montage>(page, `/api/v1/episodes/${id}/montage`);
  expect(again.moment_shot_id).toBe(watched.cuts[2]!.shot_id);
  expect(again.openings[0]!.preview.sha256).toBe(watched.openings[0]!.preview.sha256);
  expect(again.openings[2]!.preview.sha256).not.toBe(watched.openings[2]!.preview.sha256);

  // ----- approved: the files, then the images proposed to the library
  await press(page, "Approuver et publier", { paid: false });
  await status(page, "published");
  await expect(page.getByTestId("export-film")).toHaveCount(3, { timeout: 30_000 });
  const saved = page.waitForEvent("download");
  await page.getByTestId("download-moment").click();
  const download = await saved;
  expect(download.suggestedFilename()).toMatch(/^ep\d+-moment-fort\.mp4$/);
  const files = (await api<Montage>(page, `/api/v1/episodes/${id}/montage`)).files;
  const strong = files.find((f) => f.key === "moment")!.asset;
  expect([strong.width, strong.height]).toEqual([1080, 1920]);
  expect(sha256Hex(await readFile((await download.path())!))).toBe(strong.sha256);
  const proposed = page.getByTestId("proposed-reference");
  await expect(proposed.first()).toBeVisible({ timeout: 30_000 });
  // It waits with the other decisions too, where it says the shot it comes from.
  await page.getByRole("link", { name: "Voir tout ce qui attend une décision" }).click();
  await expect(page).toHaveURL(/\/inbox\?item=/);
  const origin = page.getByTestId("reference-origin");
  await expect(origin).toHaveText(/^Vient de l’épisode \d+, plan [1-6]$/, { timeout: 15_000 });
  await expect(origin).toHaveAttribute("href", `/e/${id}?tab=clips`);
  await page.goBack();
  await proposed
    .first()
    .getByRole("button", { name: /^Approuver l’image/ })
    .click();
  await expect(proposed.first()).toHaveAttribute("data-status", "approved");
  await shot(page, info, "8-export");

  // ----- the files of the export are what goes to the networks, once a person agrees (D-07)
  await page.getByTestId("episode-distribute").click();
  await expect(page).toHaveURL(/tab=distribution/);
  await page.getByTestId("prepare-cards").click();
  await expect(page.getByTestId("publication")).toHaveCount(5);
  const tiktok = page.locator('[data-testid="publication"][data-network="tiktok"]');
  await tiktok.getByTestId("publication-file").selectOption("moment");
  await expect(tiktok.getByTestId("publication-file")).toHaveValue("moment");
  await page.getByTestId("review-send").click();
  await page
    .getByTestId("send-dialog")
    .getByRole("checkbox", { name: /TikTok/ })
    .click();
  await expect(page.getByTestId("confirm-send")).toHaveText("Diffuser sur 3 comptes");
  await page
    .getByTestId("send-dialog")
    .getByRole("checkbox", { name: /TikTok/ })
    .click();
  for (const network of ["Instagram", "Facebook", "X"])
    await page
      .getByTestId("send-dialog")
      .getByRole("checkbox", { name: `Diffuser sur ${network},` })
      .click();
  await page.getByRole("button", { name: "Diffuser sur 1 compte", exact: true }).click();
  await expect(tiktok.getByTestId("publication-state")).toHaveText("En ligne", { timeout: 60_000 });
  const { cards } = await api<components["schemas"]["EpisodeDistributionOut"]>(
    page,
    `/api/v1/episodes/${id}/distribution`,
  );
  expect(cards.find((c) => c.network === "tiktok")!.file.sha256).toBe(strong.sha256);
  const steps = page.getByRole("navigation", { name: "Étapes de l’épisode" });
  await steps.getByRole("button", { name: "Export" }).click();
  await page.getByTestId("episode-another").click();
  await expect(page.getByRole("textbox", { name: "Que se passe-t-il ?" })).toBeVisible();
});

test("a contradiction with the canon is a question with two ways out", async ({ page }, info) => {
  test.setTimeout(120_000);
  await newEpisode(page, "Mira s’envole : elle VOLE au-dessus du cratère");
  await press(page, "Écrire le script");
  const conflict = page.getByTestId("canon-conflict");
  await expect(conflict).toContainText("personne ici ne peut voler", { timeout: 60_000 });
  // Nothing to press in the bar: the answer is one of the two ways, each priced.
  await expect(main(page)).toHaveCount(0);
  await expect(page.getByTestId("scene")).toHaveCount(0);
  await shot(page, info, "conflict");
  await page.getByTestId("conflict-option-1").click();
  await status(page, "script_review");
  await expect(conflict).toHaveCount(0);
  await expect(page.getByTestId("scene")).toHaveCount(2);
  await expect(page.getByTestId("story-editor")).toContainText("regarde passer un oiseau");

  // Asking for another version says what to change, and what it costs.
  await page.getByTestId("rewrite-script-open").click();
  const request = page.getByRole("dialog");
  await request.getByRole("textbox").fill("Finis sur un éclat de rire");
  await request.getByTestId("rewrite-script").click();
  await expect(page.getByTestId("showrunner-reply")).toBeVisible({ timeout: 60_000 });
  await expect(page.getByLabel(/^Réplique de/).last()).toHaveValue("Finis sur un éclat de rire");
  await status(page, "script_review");
});

test("a shot opens in the Lab with its words and its image, the episode unchanged", async ({
  page,
}, info) => {
  test.setTimeout(180_000);
  const id = await newEpisode(page, "Mira cherche une chaussette perdue");
  await toShots(page);

  // One image is drawn alone, before the rest of the storyboard.
  await page.getByTestId("shot-card").first().click();
  const inspector = page.getByTestId("shot-inspector");
  await inspector.getByTestId("redraw-shot-open").click();
  await page.getByRole("dialog").getByTestId("redraw-shot").click();
  await expect(page.getByTestId("shot-card").first()).toHaveAttribute("data-asset-id", /.+/, {
    timeout: 60_000,
  });
  const drawn = (await page.getByTestId("shot-card").first().getAttribute("data-asset-id"))!;
  await expect(page.getByTestId("shot-card").nth(1)).not.toHaveAttribute("data-asset-id", /.+/);
  const board = await api<Board>(page, `/api/v1/episodes/${id}/storyboard`);

  await inspector.getByTestId("open-in-lab").click();
  await expect(page).toHaveURL(/\/u\/moon-laundromat\/lab\/[0-9a-f-]{36}/);
  const composer = page.getByTestId("composer");
  await expect(composer.getByRole("textbox").first()).toContainText("the washing machine", {
    timeout: 15_000,
  });
  const starting = composer.locator(`[data-testid="planned-reference"][data-asset-id="${drawn}"]`);
  await expect(starting).toBeVisible({ timeout: 15_000 });
  await shot(page, info, "in-lab");

  // The home knows both: the shot in the Lab, and the episode where it was left.
  await page.goto("/");
  await expect(page.getByTestId("home-new-episode")).toBeVisible();
  const resume = page.getByTestId("home-resume");
  await expect(resume).toContainText(/Épisode \d+, plan 1/);
  await shot(page, info, "home");
  await page.locator(`a[data-episode-id="${id}"], [data-episode-id="${id}"] a`).last().click();
  await expect(page).toHaveURL(new RegExp(`/e/${id}`));
  await expect(page.getByTestId("shot-card").first()).toHaveAttribute("data-asset-id", drawn);
  expect(await api<Board>(page, `/api/v1/episodes/${id}/storyboard`)).toEqual(board);

  // Its image is in the gallery, and leads back to the episode.
  await page.goto("/u/moon-laundromat/library/gallery");
  // Found by its image: another test may have drawn a newer one in this universe.
  const { universe_id } = await api<{ universe_id: string }>(page, `/api/v1/episodes/${id}`);
  const { items } = await api<{ items: { output: { id: string; asset: { id: string } } }[] }>(
    page,
    `/api/v1/universes/${universe_id}/gallery`,
  );
  const mine = items.find(({ output }) => output.asset.id === drawn)!.output.id;
  await page.locator(`[data-testid="media-card"][data-id="${mine}"]`).click({ timeout: 15_000 });
  await expect(page.getByTestId("gallery-origin")).toHaveText("Ouvrir l’épisode");
  await page.getByTestId("gallery-origin").click();
  await expect(page).toHaveURL(new RegExp(`/e/${id}\\?tab=storyboard`));
});

/** Says something to Claude in its panel, priced before it is sent. */
async function say(page: Page, message: string) {
  const panel = page.getByTestId("chat-panel");
  await expect(panel).toHaveAttribute("data-open", "true");
  await panel.getByRole("textbox", { name: "Message à Claude" }).fill(message);
  await expect(panel.getByTestId("claude-cost")).toContainText(/environ \d+,\d\d/, {
    timeout: 15_000,
  });
  await panel.getByRole("button", { name: "Envoyer" }).click();
}

const cards = (page: Page) => page.getByTestId("chat-panel").getByTestId("chat-card");

test("a change set is approved from the conversation with Claude", async ({ page }, info) => {
  test.setTimeout(180_000);
  const id = await newEpisode(page, "Mira trouve une lettre dans une machine à laver");
  await press(page, "Écrire le script");
  await status(page, "script_review");

  // ----- an opinion changes nothing
  await say(page, "Le rythme tient ?");
  await expect(page.getByTestId("claude-answer")).toContainText("deux scènes", { timeout: 30_000 });
  await expect(cards(page)).toHaveCount(0);

  // ----- a new script: what it changes, next to what is there, the canon included
  await page.getByRole("button", { name: "Rends la fin plus drôle" }).click();
  await say(page, "La fin : Encore toi, vieux boulon !");
  const card = cards(page).last();
  await expect(card).toHaveAttribute("data-kind", "script", { timeout: 30_000 });
  await expect(card).toHaveAttribute("data-decision", "open");
  await expect(card.getByTestId("line-change").last()).toContainText("Encore toi, vieux boulon !");
  await expect(card.getByTestId("canon-diff")).toContainText("sans changement");
  const last = page.getByLabel(/^Réplique de/).last();
  await expect(last).not.toHaveValue(/vieux boulon/);
  await expect(card.getByTestId("approve-script-card-cost")).toContainText(/environ \d+,\d\d/);
  await shot(page, info, "chat-1-proposal");

  // ----- approved from the conversation: gate 1 passes, its shots are drawn up
  await card.getByTestId("approve-script-card").click();
  await expect(card).toHaveAttribute("data-decision", "approved", { timeout: 30_000 });
  await status(page, "blocking");
  await expect(page.getByTestId("shot-card")).toHaveCount(6, { timeout: 30_000 });
  const episode = await api<{ change_set_id: string }>(page, `/api/v1/episodes/${id}`);
  const changes = await api<{ status: string }>(
    page,
    `/api/v1/change-sets/${episode.change_set_id}`,
  );
  expect(changes.status).toBe("applied");
  await page.getByTestId("episode-tabs").getByRole("button", { name: "Script" }).click();
  await expect(last).toHaveValue(/vieux boulon/);

  // ----- the shot on screen, made again from the conversation
  await page.getByTestId("episode-tabs").getByRole("button", { name: "Storyboard" }).click();
  await page.getByTestId("shot-card").nth(1).click();
  await expect(page.getByTestId("claude-context")).toContainText("Plan 2");
  await say(page, "Refais ce plan de nuit");
  const redo = cards(page).last();
  await expect(redo).toHaveAttribute("data-kind", "redo", { timeout: 30_000 });
  await expect(redo).toContainText("Refaire l’image du plan 2");
  await shot(page, info, "chat-2-redo");
  await redo.getByTestId("approve-redo-card").click();
  await expect(redo).toHaveAttribute("data-decision", "approved", { timeout: 30_000 });
  await expect(page.getByTestId("shot-card").nth(1)).toHaveAttribute("data-asset-id", /.+/, {
    timeout: 60_000,
  });
  await expect(page.getByTestId("shot-card").nth(0)).not.toHaveAttribute("data-asset-id", /.+/);
});

test("corrections not saved are not lost when Claude's script is taken", async ({ page }) => {
  test.setTimeout(120_000);
  await newEpisode(page, "Mira trouve un bouton qui parle");
  await press(page, "Écrire le script");
  await status(page, "script_review");
  await page
    .getByLabel(/^Réplique de Mira/)
    .first()
    .fill("Ma phrase à moi.");
  await say(page, "Change la fin : Bonne nuit, petit bouton.");
  const card = cards(page).last();
  await expect(card).toHaveAttribute("data-kind", "script", { timeout: 30_000 });
  await card.getByTestId("use-script-card").click();
  await expect(card).toHaveAttribute("data-decision", "used", { timeout: 30_000 });
  await status(page, "script_review");
  await expect(page.getByLabel(/^Réplique de/).last()).toHaveValue(/petit bouton/);
  await expect(page.getByLabel(/^Réplique de Mira/).first()).not.toHaveValue("Ma phrase à moi.");
  await page.getByTestId("edits-aside").getByRole("button", { name: "Revenir" }).click();
  await expect(page.getByLabel(/^Réplique de Mira/).first()).toHaveValue("Ma phrase à moi.");
  await expect(page.getByTestId("save-script")).toBeVisible();
});
