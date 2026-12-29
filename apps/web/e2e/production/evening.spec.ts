import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import path from "node:path";
import { expect, test, type Browser, type BrowserContext, type Page } from "@playwright/test";
import { encode } from "next-auth/jwt";
import { AUTH_SECRET, CREATOR } from "../../playwright.prod.config";
import {
  closeTo,
  fetchBytes,
  fingerprintColour,
  fingerprintFrequency,
  pixels,
  readWavTone,
  sha256Hex,
  solidPng,
  videoFrame,
  type RGB,
} from "../media";

// The creator's first evening on the deployed studio, rehearsed (ST-05): tests T0 and T1 of the
// deployment handoff, then T2, a first episode down to its files (M8) and to five accounts (D-08),
// by clicks, on the compiled console and the API and worker in `STUDIO_ENV=prod`. Claude, fal,
// Buffer and Zernio answer from recordings through their real adapters
// (scripts/recorded_providers.py, scripts/recorded_networks.py): the requests are the ones
// production sends, and nothing is published. As on the live studio there is no ElevenLabs and no
// Modal key: the voices are fal's.
//
// It starts from an empty database: outside CI, restart `scripts/e2e_prod.py` between two runs.

test.describe.configure({ mode: "serial" });

const COOKIE = "authjs.session-token";
const HOURS_12 = 12 * 3600;
/** JPEG and H.264 with 4:2:0 chroma. */
const LOSSY = 10;
const VIEWS = [
  ...["Face", "Trois-quarts gauche", "Trois-quarts droit"],
  ...["Profil gauche", "Profil droit", "Dos"],
];
const EXPRESSIONS = ["Neutre", "Joie", "Colère", "Tristesse", "Surprise", "Peur"];
/** Five perspectives, three lights, three fixed elements. */
const PLACE_IMAGES = 11;
const UNIVERSE = "Les Veilleurs";
const STYLE: RGB = [180, 60, 120];
const STYLE_IMAGE = solidPng(640, 360, STYLE);
// The universe's style image follows every new image (L2-06): a first concept starts from it.
const STYLE_SHA = createHash("sha256").update(STYLE_IMAGE).digest("hex");
const VIDEO_S = 6;

interface Detail {
  id: string;
  backend_id: string;
  status: string;
  request: { endpoint: string; input: Record<string, unknown> & { prompt: string } };
  outputs: { id: string; asset: { id: string; sha256: string; kind: string } }[];
  sheet: { cells: { key: string }[] } | null;
}
interface Group {
  key: string;
  totals: { spent_usd: number; reserved_usd: number; calls: number };
}
interface Report {
  totals: Group["totals"];
  by_model: Group[];
  by_space: Group[];
}
/** The calls fal billed: a refused one is not in the ledger. */
const billed = (report: Report) =>
  report.by_model
    .filter((m) => m.key.startsWith("fal."))
    .reduce((sum, m) => sum + m.totals.calls, 0);
interface Budget {
  lab: { remaining_usd: number };
  daily: { spent_usd: number; remaining_usd: number };
}

let context: BrowserContext;
let page: Page;
/** The first episode, once it is made. */
let episode: string;
/** What went wrong without a person seeing it: script errors and refused requests. */
const problems: string[] = [];
/** Requests of the page to the object store, another origin. */
const stored: { method: string; headers: Record<string, string> }[] = [];

async function open(browser: Browser, baseURL: string): Promise<void> {
  context = await browser.newContext({
    baseURL,
    viewport: { width: 1440, height: 900 },
    locale: "fr-FR",
    timezoneId: "UTC",
    reducedMotion: "reduce",
  });
  page = await context.newPage();
  page.setDefaultTimeout(20_000);
  page.on("pageerror", (error) => problems.push(`script: ${error.message}`));
  page.on("console", (message) => {
    if (message.type() === "error") problems.push(`console: ${message.text()}`);
  });
  page.on("response", (response) => {
    if (response.status() >= 400) problems.push(`${response.status()} ${response.url()}`);
  });
  page.on("request", (request) => {
    if (new URL(request.url()).port === "9000" && ["fetch", "xhr"].includes(request.resourceType()))
      stored.push({ method: request.method(), headers: request.headers() });
  });
}

test.beforeAll(async ({ browser, baseURL }) => open(browser, baseURL!));
test.afterAll(async () => context.close());
test.afterEach(async ({}, info) => {
  const file = info.outputPath("evening.png");
  await page.screenshot({ path: file });
  await info.attach("evening", { path: file, contentType: "image/png" });
  expect(problems.splice(0), "nothing fails silently").toEqual([]);
});

async function api<T>(url: string): Promise<T> {
  const response = await context.request.get(url);
  expect(response.ok(), url).toBe(true);
  return (await response.json()) as T;
}
const detail = (id: string) => api<Detail>(`/api/v1/generations/${id}`);
const dollars = (usd: number) => usd.toFixed(2).replace(".", ",");
const rail = (name: string) =>
  page
    .getByRole("navigation", { name: "Navigation principale" })
    .getByRole("link", { name, exact: true });

/** Waits for the most recent generation of the screen and returns it. */
async function settled(): Promise<Detail> {
  const group = page.getByTestId("generation-group").first();
  await expect(group).toHaveAttribute("data-status", /completed|failed/, { timeout: 90_000 });
  return detail((await group.getAttribute("data-generation-id"))!);
}

const expected = (g: Detail, source: string | null, index = 0) =>
  fingerprintColour(g.request.input.prompt, source, index);

/** The picture in `where` is output `index` of the request `g`, made from `source`. */
async function shows(where: string, g: Detail, source: string | null, index = 0) {
  const src = (await page.locator(`${where} img`).first().getAttribute("src"))!;
  const { colours } = await pixels(page, await fetchBytes(page, src), "centre");
  expect(closeTo(colours[0]!, expected(g, source, index), LOSSY), where).toBe(true);
}

/** The clip on screen is the output of `g`, made from `source`: its bytes, length and colour. */
async function plays(g: Detail, source: string) {
  const src = (await page.getByTestId("card-video").first().getAttribute("src"))!;
  const bytes = await fetchBytes(page, src);
  expect(sha256Hex(bytes)).toBe(g.outputs[0]!.asset.sha256);
  const frame = await videoFrame(page, bytes, 1);
  expect(Math.abs(frame.durationS - VIDEO_S)).toBeLessThan(0.1);
  expect(closeTo(frame.centre, expected(g, source), LOSSY)).toBe(true);
}

async function write(text: string) {
  const prompt = page.getByRole("textbox", { name: "Prompt" });
  await prompt.click();
  await page.keyboard.press("End");
  await page.keyboard.type(text);
}

async function launch(cost: RegExp) {
  await expect(page.getByTestId("launch-cost")).toHaveText(cost);
  await expect(page.getByTestId("launch")).toBeEnabled();
  await page.getByTestId("launch").click();
}

/** The model of every image to come, changed from the top bar. */
async function imagesBy(model: string, quality?: string) {
  const control = page.getByRole("banner").getByTestId("image-model");
  await control.click();
  const menu = page.getByTestId("image-model-menu");
  await menu.locator(`[data-backend="${model}"]`).getByRole("radio").click();
  await expect(control).toHaveAttribute("data-backend", model);
  if (quality) {
    await menu
      .locator('[data-manner="quality"]')
      .getByRole("radio", { name: new RegExp(`^${quality}`) })
      .click();
    await expect(control).toContainText(quality);
  }
  await page.keyboard.press("Escape");
  await expect(menu).toHaveCount(0);
}

test("T0: the door opens with Google only, and the production has no development tool", async () => {
  await page.goto("/");
  await expect(page).toHaveURL(/\/login/);
  await expect(page.getByRole("button", { name: "Continuer avec Google" })).toBeVisible();
  // AUTH_DEV_LOGIN is set in this rehearsal: production refuses it all the same.
  await expect(page.getByLabel("E-mail")).toHaveCount(0);
  expect((await context.request.get("/api/v1/universes")).status()).toBe(401);

  // Google is the one step a rehearsal cannot play: the session it would open is minted here.
  const value = await encode({
    token: { name: CREATOR, email: CREATOR, sub: "creator" },
    secret: AUTH_SECRET,
    salt: COOKIE,
    maxAge: HOURS_12,
  });
  await context.addCookies([
    { name: COOKIE, value, domain: "localhost", path: "/", httpOnly: true, sameSite: "Lax" },
  ]);
  expect((await context.request.get("/dev/ui")).status()).toBe(404);
  expect((await context.request.post("/api/v1/dev/fake-jobs", { data: {} })).status()).toBe(404);
  const models = await api<{ backend_id: string; fake: boolean }[]>("/api/v1/capabilities");
  expect(models.length).toBeGreaterThan(0);
  expect(models.filter((m) => m.fake || !m.backend_id.startsWith("fal."))).toEqual([]);
});

test("T0: an empty studio leads to a first universe, whose style image is kept", async () => {
  await page.goto("/");
  await expect(page, "restart scripts/e2e_prod.py: the studio is not empty").toHaveURL(/\/welcome/);
  await page.getByLabel("Nom").fill(UNIVERSE);
  await page
    .getByRole("textbox", { name: /Logline/ })
    .fill("La nuit, un vieux gardien parle aux machines de sa laverie.");
  await page
    .getByRole("textbox", { name: /Direction artistique/ })
    .fill("Gouache texturée, néons roses, contours épais.");
  const [chooser] = await Promise.all([
    page.waitForEvent("filechooser"),
    page.getByRole("button", { name: "Importer", exact: true }).click(),
  ]);
  await chooser.setFiles({
    name: "style.png",
    mimeType: "image/png",
    buffer: STYLE_IMAGE,
  });
  await expect(page.getByTestId("style-image")).toHaveCount(1);
  await page.getByTestId("create-universe").click();
  await expect(page.getByTestId("home-universe")).toContainText(UNIVERSE);
  const budget = await api<Budget>("/api/v1/budget");
  const left = Math.min(budget.lab.remaining_usd, budget.daily.remaining_usd);
  await expect(page.getByTestId("budget-pill")).toContainText(dollars(left));

  // The browser sent it to the object store itself, within what the CORS rule of the live
  // bucket lets through.
  const file = path.join(import.meta.dirname, "../../../../infra/deploy/r2-cors.json");
  const [rule] = JSON.parse(readFileSync(file, "utf8")) as {
    AllowedMethods: string[];
    AllowedHeaders: string[];
  }[];
  expect(stored.map((r) => r.method)).toContain("PUT");
  const safe = /^(accept|accept-language|origin|referer|user-agent|sec-.*)$/;
  for (const request of stored) {
    expect(rule!.AllowedMethods).toContain(request.method);
    const asked = Object.keys(request.headers).filter((name) => !safe.test(name));
    expect(rule!.AllowedHeaders).toEqual(expect.arrayContaining(asked));
  }

  // Still there after a reload, in the art direction of the universe.
  await page.reload();
  await rail("World Engine").click();
  await page.getByRole("link", { name: "Direction artistique" }).click();
  const image = page.getByTestId("style-image").getByRole("img");
  await expect(image).toBeVisible();
  const bytes = await fetchBytes(page, (await image.getAttribute("src"))!);
  const seen = await pixels(page, bytes, "centre");
  expect([seen.width, seen.height]).toEqual([640, 360]);
  expect(closeTo(seen.colours[0]!, STYLE, LOSSY)).toBe(true);
});

let concept: string; // sha256 of the official reference

test("T1: a character, from an idea to the canon, with a voice of fal and no made-up score", async () => {
  await rail("Accueil").click();
  await page.getByTestId("home-new-character").click();
  await expect(page).toHaveURL(/step=2/);
  await page.getByRole("textbox", { name: "Description" }).click();
  await page.keyboard.type("Arthur, vieux veilleur de nuit de la laverie, voûté, pull moutarde");
  await expect(page.getByTestId("brief-saved")).toHaveText("Enregistré", { timeout: 10_000 });
  await page.getByTestId("journey-next").click();
  await expect(page.getByTestId("structure-cost")).toHaveText(/0,\d\d/);
  await page.getByTestId("structure").click();
  await expect(page.getByTestId("profile-card")).toHaveAttribute("data-origin", "claude");
  await page.getByTestId("profile-apply").click();

  // Concepts: the price first, then what the screen says while they are made.
  await launch(/0,\d\d/);
  await expect(page.getByTestId("next-done")).toHaveText("2 images en cours");
  await expect(page.getByTestId("output-card")).toHaveCount(2, { timeout: 60_000 });
  const first = await settled();
  expect(first.backend_id).toBe("fal.nano-banana-3");
  for (const [i, o] of first.outputs.entries())
    await shows(`[data-testid="output-card"][data-output-id="${o.id}"]`, first, STYLE_SHA, i);
  const chosen = first.outputs[1]!;
  concept = chosen.asset.sha256;
  await page.locator(`[data-testid="output-card"][data-output-id="${chosen.id}"]`).click();
  await page.getByTestId("choose-selected").click();

  // The sheet: one request per cell, each starting from the concept the creator chose.
  await expect(page.getByTestId("launch-sheet-cost")).toHaveText(/\d,\d\d/);
  await page.getByTestId("launch-sheet").click();
  const labels = [...VIEWS, ...EXPRESSIONS];
  const done = page.locator('[data-testid="sheet-cell"][data-state="done"]');
  await expect(done).toHaveCount(labels.length, { timeout: 120_000 });
  const exploration = page.url().match(/lab\/([0-9a-f-]{36})/)![1]!;
  const { items } = await api<{ items: { id: string }[] }>(
    `/api/v1/generations?exploration_id=${exploration}&limit=50`,
  );
  const cells = (await Promise.all(items.map((g) => detail(g.id)))).filter((g) => g.sheet);
  expect(cells).toHaveLength(labels.length);
  for (const g of cells)
    await shows(`[data-testid="sheet-cell"][data-output-id="${g.outputs[0]!.id}"]`, g, concept);

  // One of them again by ChatGPT Image, at the quality the creator picks; then back (ST-34, ST-35).
  await imagesBy("fal.gpt-image-2.6-sunburst", "Maximale");
  const cell = page.locator('[data-testid="sheet-cell"]').first();
  const before = (await cell.getAttribute("data-output-id"))!;
  await cell.click();
  await expect(page.getByTestId("stage-regenerate")).toHaveAttribute("title", /environ 0,18/);
  await page.getByTestId("stage-regenerate").click();
  await expect(cell).toHaveAttribute("data-state", "done", { timeout: 60_000 });
  await expect(cell).not.toHaveAttribute("data-output-id", before, { timeout: 60_000 });
  const again = await detail(
    (
      await api<{ items: { id: string }[] }>(
        `/api/v1/generations?exploration_id=${exploration}&limit=1`,
      )
    ).items[0]!.id,
  );
  expect(again.backend_id).toBe("fal.gpt-image-2.6-sunburst");
  expect(again.request.endpoint).toBe("openai/gpt-image-2.6/sunburst/edit");
  expect(again.request.input).toMatchObject({ quality: "max", reasoning_effort: "medium" });
  await shows(
    `[data-testid="sheet-cell"][data-output-id="${again.outputs[0]!.id}"]`,
    again,
    concept,
  );
  await imagesBy("fal.nano-banana-3");
  for (const label of labels) {
    const check = page.getByRole("button", { name: `Valider ${label}` });
    await check.click();
    await expect(check).toHaveCount(0);
  }
  await page.getByTestId("journey-next").click();

  // The fal key alone gives voices (L2-07): three that fit say a line, one becomes his.
  await expect(page.getByTestId("next-done")).toHaveText("La voix est facultative");
  await expect(page.getByTestId("speak-line-cost")).toHaveText(/0,0\d/);
  const line = await page.getByTestId("voice-line").inputValue();
  await page.getByTestId("speak-line").click();
  const takes = page.getByTestId("voice-take");
  await expect(takes).toHaveCount(3, { timeout: 60_000 });
  await expect(page.getByTestId("next-done")).toHaveText("Des voix à écouter");
  const voice = (await takes.nth(1).locator("p span").first().textContent())!;
  const wav = await fetchBytes(
    page,
    `/api/v1/assets/${await takes.nth(1).getAttribute("data-asset-id")}/content`,
  );
  // fal's MP3, kept as a WAV: this voice, this line.
  const tone = readWavTone(wav);
  expect(Math.abs(tone.frequency - fingerprintFrequency(`${voice}: ${line}`, 0))).toBeLessThan(4);
  await takes.nth(1).getByTestId("audio-toggle").click();
  await expect(takes.nth(1).getByTestId("audio-player")).toHaveAttribute("data-playing", "true");
  await takes.nth(1).getByTestId("choose-voice").click();
  await expect(page.getByTestId("next-done")).toHaveText("La voix est choisie");
  await page.getByTestId("journey-next").click();

  // Nothing measures identity here: the check is free and gives no score.
  await page.getByTestId("make-official").getByRole("button").click();
  await expect(page.getByTestId("make-official")).toHaveCount(0);
  await expect(page.getByTestId("check-capsule-cost")).toHaveText("Gratuit");
  await page.getByTestId("check-capsule").click();
  await expect(page.getByTestId("capsule-coherence")).toHaveAttribute("data-measured", "false");
  await page.getByTestId("capsule-to-canon").click();
  await page.getByTestId("propose-canon").click();
  await page.getByTestId("approve-canon").click();
  await expect(page.getByTestId("canon-done")).toContainText("Arthur Penn est au canon");
});

test("T1: a six-second video of them although fal is busy at first, then a scene, then its animation", async () => {
  await page.getByTestId("test-video").click();
  await expect(page.getByTestId("exploration-title")).toHaveText("Vidéo test · Arthur Penn");
  // Who they are, and the look of the universe: nothing here starts the video (ST-39).
  const sent = VIEWS.length + 8;
  await expect(page.getByTestId("planned-reference")).toHaveCount(sent);
  await write("salue la caméra, plan fixe");
  await launch(/0,48/);
  // The first submit is refused (503): the studio tries again by itself.
  const video = await settled();
  expect(video.status).toBe("completed");
  expect(video.request.endpoint).toBe("meta/muse-video-2/reference-to-video");
  expect(video.request.input.reference_image_urls).toHaveLength(sent);
  expect(video.request.input.prompt).toContain("one picture made by the same hand");
  await plays(video, concept);

  // The home page shows the video by its poster, never a broken image (ST-24).
  await rail("Accueil").click();
  const hero = page.getByTestId("resume-image");
  await expect(hero).toBeVisible();
  await expect
    .poll(() => hero.evaluate((i: HTMLImageElement) => i.naturalWidth))
    .toBeGreaterThan(0);

  // Another scene with the same character, called by name.
  await page.getByTestId("home-new-exploration").click();
  await write("@Arthur");
  await page.getByTestId("mention-option").filter({ hasText: "Arthur Penn" }).click();
  await write(" plie des draps dans une laverie vide, la nuit");
  await launch(/0,\d\d/);
  const scene = await settled();
  expect(scene.status).toBe("completed");
  const picture = scene.outputs[0]!;
  await shows(`[data-testid="output-card"][data-output-id="${picture.id}"]`, scene, concept);

  // « Animer » starts from the very picture on screen.
  await page.locator(`[data-testid="output-card"][data-output-id="${picture.id}"]`).click();
  await page.getByTestId("inspector").getByRole("button", { name: "Animer" }).click();
  await expect(page.getByTestId("launch")).toHaveText("Générer la vidéo");
  await launch(/0,48/);
  await expect(page.getByTestId("generation-group")).toHaveCount(2);
  const animated = await settled();
  expect(animated.status).toBe("completed");
  expect(animated.request.endpoint).toBe("meta/muse-video-2/image-to-video");
  expect(animated.request.input.prompt).toContain("The set stays sharp, never blurred.");
  await plays(animated, picture.asset.sha256);
});

test("T1: what fal refuses is said in words, and nothing is paid", async () => {
  await rail("Accueil").click();
  await page.getByTestId("home-new-exploration").click();
  await write("REFUSED une scène que le fournisseur refuse");
  await launch(/0,\d\d/);
  expect((await settled()).status).toBe("failed");
  await expect(page.getByTestId("generation-failure")).toContainText(
    "Le fournisseur a refusé le contenu demandé.",
  );
  await expect(page.getByTestId("generation-failure-hint")).toBeVisible();
  await expect(page.getByTestId("generation-unpaid")).toHaveText("Rien de réglé");
  // « Activité » says the same, dated: no technical text, no price for what failed (ST-26).
  await page
    .getByRole("button", { name: /Activité/ })
    .first()
    .click();
  const card = page.locator('#jobs-drawer [data-slot="job-progress"][data-status="failed"]');
  await expect(card).toHaveCount(1);
  await expect(card).toContainText("Le fournisseur a refusé le contenu demandé.");
  await expect(card).not.toContainText(/->|42\d|fal\./);
  await expect(card.getByTestId("job-unpaid")).toHaveText("Rien de réglé");
  await expect(card.getByTestId("job-when")).toContainText(/à l’instant|il y a \d+ min/);
  await page.getByRole("button", { name: "Fermer l’activité" }).click();
});

test("T1: Coûts counts every cent once, Claude's included, and agrees with fal's billing", async () => {
  await rail("Coûts").click();
  const report = await api<Report>("/api/v1/costs");
  const videos = report.by_model.find((m) => m.key === "fal.muse-video-2")!;
  // Two videos of 6 s at 0.08 $/s: the refused submit cost nothing.
  expect(videos.totals.calls).toBe(2);
  expect(videos.totals.spent_usd).toBeCloseTo(0.96, 4);
  expect(report.totals.reserved_usd).toBe(0);
  const claude = report.by_model.filter((m) => m.key.startsWith("claude-"));
  expect(claude.reduce((sum, m) => sum + m.totals.spent_usd, 0)).toBeGreaterThan(0);

  // The budget of every page is the cap less all of it.
  const budget = await api<Budget>("/api/v1/budget");
  expect(budget.daily.spent_usd).toBeCloseTo(report.totals.spent_usd, 4);

  // The creator's words, not ours.
  await expect(page.getByTestId("cost-groups")).toContainText("Nano Banana 3");
  await expect(page.locator("#main")).not.toContainText(/fal\.[a-z]|\.yaml|config\//);

  await page.getByRole("button", { name: "Vérifier auprès de fal" }).click();
  const prices = page.getByTestId("price-check-results").getByRole("listitem");
  await expect(prices.first()).toBeVisible();
  await expect(
    page.locator('[data-testid="price-check-results"] [data-status="differs"]'),
  ).toHaveCount(0);
  await page.getByRole("button", { name: "Rapprocher", exact: true }).click();
  // Every call of the studio is found at fal, at the price the studio wrote; but for ChatGPT
  // Image, whose cost fal says only in its billing: the estimate is corrected, once.
  await expect(page.getByTestId("cost-reconcile-result")).toContainText(
    `${billed(report)} appels retrouvés chez fal, 1 corrigé`,
  );
  const spentOn = (r: Report) =>
    r.by_model.find((m) => m.key === "fal.gpt-image-2.6-sunburst")!.totals.spent_usd;
  const now = spentOn(await api<Report>("/api/v1/costs"));
  expect(now).toBeGreaterThan(0.15);
  expect(now).toBeLessThan(spentOn(report));
});

test("T2: a place in the canon, so that a story can happen there", async () => {
  await rail("Accueil").click();
  await page.getByTestId("home-new-location").click();
  await expect(page).toHaveURL(/step=2/);
  await page.getByRole("textbox", { name: "Description" }).click();
  await page.keyboard.type("Une laverie automatique au bord du port, ouverte la nuit");
  await expect(page.getByTestId("brief-saved")).toHaveText("Enregistré", { timeout: 10_000 });
  await page.getByTestId("journey-next").click();
  await page.getByTestId("structure").click();
  await expect(page.getByTestId("profile-card")).toHaveAttribute("data-origin", "claude");
  await page.getByTestId("profile-apply").click();
  await page.getByTestId("propose-directions").click();
  await expect(page.getByTestId("direction")).toHaveCount(4);
  await page.getByTestId("generate-directions").click();
  const outputs = page.getByTestId("output-card");
  await expect(outputs).toHaveCount(4, { timeout: 60_000 });
  await outputs.first().click();
  await page.getByTestId("choose-selected").click();

  await page.getByTestId("launch-sheet").click();
  const done = page.locator('[data-testid="sheet-cell"][data-state="done"]');
  await expect(done).toHaveCount(PLACE_IMAGES, { timeout: 120_000 });
  for (let left = PLACE_IMAGES; left > 0; left -= 1) {
    const checks = page.getByRole("button", { name: /^Valider / });
    await checks.first().click();
    await expect(checks).toHaveCount(left - 1);
  }
  await page.getByTestId("journey-next").click();
  await page.getByTestId("make-official").getByRole("button").click();
  await page.getByTestId("check-capsule").click();
  await expect(page.getByTestId("capsule-checklist")).toHaveAttribute("data-complete", "true");
  await page.getByTestId("capsule-to-canon").click();
  await page.getByTestId("propose-canon").click();
  await page.getByTestId("approve-canon").click();
  await expect(page.getByTestId("canon-done")).toContainText("La Lavomatique est au canon");
});

interface Clips {
  clips: { takes: { generation_id: string }[] }[];
}
interface Montage {
  seconds: number;
  files: {
    key: string;
    asset: { sha256: string; width: number; height: number; duration_ms: number };
  }[];
}

test("T2: a first episode, from an idea to files ready to publish", async () => {
  const status = (value: string) =>
    expect(page.getByTestId("episode")).toHaveAttribute("data-status", value, { timeout: 90_000 });
  const action = page.getByTestId("episode-action");
  const press = async (label: string | RegExp, { paid = true } = {}) => {
    await expect(action).toContainText(label, { timeout: 90_000 });
    if (paid)
      await expect(page.getByTestId("episode-action-cost")).toContainText(/environ \d+,\d\d/);
    await expect(action).toBeEnabled();
    await action.click();
  };
  await rail("Production").click();
  await page
    .getByRole("textbox", { name: "Que se passe-t-il ?" })
    .fill("Arthur trouve une lettre dans une machine à laver");
  await page.getByTestId("create-episode").click();
  await expect(page).toHaveURL(/\/e\/[0-9a-f-]{36}/);
  const id = page.url().match(/e\/([0-9a-f-]{36})/)![1]!;
  episode = id;

  await press("Écrire le script");
  await status("script_review");
  await expect(page.getByLabel(/^Réplique de Arthur|^Réplique d’Arthur/).first()).toHaveValue(
    "Tu as entendu ça ?",
  );
  await press("Approuver le script");
  await status("blocking");
  await press("Dessiner le storyboard");
  await status("animatic_review");
  await press("Approuver l’animatique", { paid: false });
  await status("generating");
  await press("Générer les clips");
  // At the real price the studio asks once more, with the amount, before it spends: six clips of
  // eight seconds (3,84 $), and at most 1,60 $ to look at each of them, then at the whole film.
  await expect(page.getByText(/^Dépenser jusqu’à 5,\d\d\s\$ \?$/)).toBeVisible();
  await page.getByRole("button", { name: "Confirmer" }).click();
  // One clip per shot: they come one after the other, and are kept together once all are there.
  const { clips: asked } = await api<Clips>(`/api/v1/episodes/${id}/clips`);
  await expect(page.getByTestId("take-verdict")).toHaveCount(asked.length, { timeout: 90_000 });
  await press(`Garder les ${asked.length} prises prêtes`, { paid: false });
  await status("final_review");
  // What the clips say was written down by a service, so that the subtitles follow the voices.
  const { clips } = await api<Clips>(`/api/v1/episodes/${id}/clips`);
  for (const { takes } of clips) {
    const { request } = await detail(takes[0]!.generation_id);
    // Each starts from the validated image of its shot, and from nothing else (ST-37): exactly
    // when it is silent, with the voice of whoever speaks otherwise (ST-43).
    const route = request.endpoint.replace("meta/muse-video-2/", "");
    expect(["reference-to-video", "image-to-video"]).toContain(route);
    if (route === "image-to-video") expect(request.input.image_url).toBeTruthy();
    else expect(request.input.reference_image_urls).toHaveLength(1);
  }

  const film = page.getByTestId("montage-film");
  await expect(film).toBeVisible({ timeout: 120_000 });

  // The film in the creator's hands (TM-03): a shot shortened, its colours brought to those of the
  // one before, a title; then the studio makes that film, and nothing is paid.
  const spent = (await api<{ spent_usd: number }>(`/api/v1/episodes/${id}`)).spent_usd;
  await page.getByTestId("open-table").click();
  const pieces = page.getByTestId("piece");
  await expect(pieces).toHaveCount(asked.length, { timeout: 60_000 });
  await pieces.nth(1).click();
  await page.getByTestId("length").fill("3");
  await page.keyboard.press("Enter");
  await expect(pieces.nth(1)).toHaveAttribute("data-frames", "72");
  await page.getByTestId("match-near").click();
  await expect(page.getByTestId("match-note")).toBeVisible({ timeout: 30_000 });
  await page.getByRole("tab", { name: "Titres" }).click();
  await page.getByTestId("shelf-written").first().click();
  await page.getByTestId("title-text").fill("La lettre");
  const frames = await pieces.evaluateAll((all) =>
    all.reduce((sum, p) => sum + Number((p as HTMLElement).dataset.frames), 0),
  );
  await page.getByTestId("use-montage").click();
  await page.getByTestId("is-film").getByRole("link").click({ timeout: 30_000 });
  await expect(page.getByTestId("montage-version")).toContainText("version 1");
  await expect(action).toBeEnabled({ timeout: 120_000 });
  await press("Approuver et publier", { paid: false });
  await status("published");
  await page
    .getByRole("navigation", { name: "Étapes de l’épisode" })
    .getByRole("button", { name: /^Export/ })
    .click();
  await expect(page.getByTestId("export-film")).toHaveCount(3, { timeout: 30_000 });
  const { files } = await api<Montage>(`/api/v1/episodes/${id}/montage`);
  for (const key of ["direct", "close", "moment"]) {
    const saved = page.waitForEvent("download");
    await page.getByTestId(`download-${key}`).click();
    const { asset } = files.find((f) => f.key === key)!;
    expect([asset.width, asset.height]).toEqual([1080, 1920]);
    if (key === "direct") expect(asset.duration_ms / 1000).toBeCloseTo(frames / 24, 0);
    expect(sha256Hex(readFileSync((await (await saved).path())!))).toBe(asset.sha256);
  }
  const { spent_usd } = await api<{ spent_usd: number }>(`/api/v1/episodes/${id}`);
  expect(spent_usd).toBe(spent);
});

/** The card of a network, and what it says of its post. */
const card = (network: string) =>
  page.locator(`[data-testid="publication"][data-network="${network}"]`);
const state = (network: string) => card(network).getByTestId("publication-state");
const NETWORKS = ["youtube", "facebook", "tiktok", "instagram", "x"];

test("T2: the accounts are those that Buffer and Zernio say, never a played one", async () => {
  await page.getByTestId("episode-distribute").click();
  // Nobody was asked yet which accounts there are: the tab leads to where they are read.
  await page.getByTestId("connect-accounts").click();
  await expect(page.getByRole("heading", { name: "Comptes de diffusion", level: 1 })).toBeVisible();
  await expect(page.getByTestId("distribution-played")).toHaveCount(0);
  await expect(page.getByTestId("service-setup")).toHaveCount(0); // both keys are there
  await page.getByTestId("check-accounts").click();
  await expect(page.getByTestId("account")).toHaveCount(NETWORKS.length);
  await expect(page.getByTestId("network-youtube")).toContainText("Studio Démo");
  await expect(page.getByTestId("network-tiktok")).toContainText(/studio\.demo/i);
  await expect(page.getByTestId("service-buffer")).toContainText(/demandes restantes sur/);
  // A message that Zernio did not sign is refused, on the address it calls in production.
  const forged = await context.request.post("/api/v1/distribution/webhooks/zernio", {
    data: { id: "evt-1", type: "post.published" },
  });
  expect(forged.status()).toBe(401);
});

test("T2: the episode goes to its five accounts; Facebook refuses, and is sent again alone", async () => {
  test.setTimeout(180_000);
  await rail("Production").click();
  await page.getByTestId("episode-card").first().click();
  await page.getByTestId("episode-distribute").click();
  await expect(page.getByTestId("played")).toHaveCount(0);
  await page.getByTestId("prepare-cards").click();
  await expect(page.getByTestId("publication")).toHaveCount(NETWORKS.length);
  const no = card("youtube").getByRole("radio", { name: "Non" });
  await no.click();
  await expect(no).toBeChecked();
  await card("youtube").getByTestId("publication-visibility").selectOption("private");

  // Claude writes the words of the five networks in one call, at a price said before.
  await page.getByTestId("write-words").click();
  await expect(card("youtube").getByTestId("publication-title")).toHaveValue(
    "Qui a éteint le phare ?",
    { timeout: 60_000 },
  );

  // Nothing leaves before this one confirmation, which names every account.
  await page.getByTestId("review-send").click();
  const dialog = page.getByTestId("send-dialog");
  await expect(dialog.getByTestId("send-line")).toHaveCount(NETWORKS.length);
  await expect(dialog.locator('[data-testid="send-line"][data-network="youtube"]')).toContainText(
    "Privée",
  );
  await dialog.getByRole("button", { name: "Diffuser sur 5 comptes" }).click();
  await expect(dialog).toBeHidden();

  // Four are online; the refusal of the fifth stops nobody else, and says what to do.
  for (const network of NETWORKS.filter((n) => n !== "facebook")) {
    await expect(state(network)).toHaveText("En ligne", { timeout: 90_000 });
    await expect(card(network).getByTestId("publication-link")).toHaveAttribute("href", /^https:/);
  }
  await expect(state("facebook")).toHaveText("Pas parti", { timeout: 90_000 });
  await expect(card("facebook").getByTestId("publication-problem")).toContainText(
    "Facebook a refusé la publication",
  );
  await expect(page.getByTestId("next-bar")).toContainText("1 envoi vous attend");
  const online = async () => {
    const { cards } = await api<{ cards: { network: string; state: string; url: string }[] }>(
      `/api/v1/episodes/${episode}/distribution`,
    );
    return Object.fromEntries(cards.map((c) => [c.network, c.url]));
  };
  const before = await online();
  await card("facebook").getByTestId("retry-publication").click();
  await expect(state("facebook")).toHaveText("En ligne", { timeout: 90_000 });
  // Only that one left again: the four others are the same posts.
  expect({ ...(await online()), facebook: null }).toEqual({ ...before, facebook: null });
  await expect(page.getByTestId("next-bar")).toContainText("Diffusé sur");
});

test("T2: the episode is in the accounts too, to the cent", async () => {
  await rail("Coûts").click();
  const report = await api<Report>("/api/v1/costs");
  expect(report.totals.reserved_usd).toBe(0);
  const heard = report.by_model.find((m) => m.key === "fal.scribe-v2")!;
  expect(heard.totals.calls).toBeGreaterThan(0);
  const budget = await api<Budget>("/api/v1/budget");
  expect(budget.daily.spent_usd).toBeCloseTo(report.totals.spent_usd, 4);
  // The one episode of the studio is of the universe on screen.
  const production = report.by_space.find((s) => s.key === "episode")!;
  await expect(page.getByTestId("cost-kpi-production")).toContainText(
    dollars(production.totals.spent_usd),
  );
  // The words for the networks have their own line, and the networks themselves cost nothing.
  const words = report.by_space.find((s) => s.key === "distribution")!;
  expect(words.totals.calls).toBe(1);
  expect(words.totals.spent_usd).toBeGreaterThan(0);
  await page.getByRole("button", { name: "Rapprocher", exact: true }).click();
  await expect(page.getByTestId("cost-reconcile-result")).toContainText(
    `${billed(report)} appels retrouvés chez fal, 0 corrigé`,
  );
});

test("T3: the video models are tried on the real requests, and the cheap one films", async () => {
  test.setTimeout(180_000);
  await rail("Qualité").click();
  const panel = page.getByTestId("model-trials");
  // Seedance is there, six times dearer: it is said, and it is not ticked.
  await expect(panel.getByRole("checkbox", { name: "Essayer Muse Video 2" })).toBeChecked();
  await expect(panel.getByRole("checkbox", { name: "Essayer HeyGen Video 1" })).toBeChecked();
  await expect(panel.getByRole("checkbox", { name: "Essayer Seedance 2.5" })).not.toBeChecked();
  await expect(panel).toContainText("6 fois plus cher : jamais choisi tout seul");
  await panel.getByTestId("launch-trials").click();
  const confirm = panel.getByRole("button", { name: /^Confirmer/ });
  await expect(confirm).toBeVisible(); // six clips of each cost more than a dollar
  await confirm.click();
  await expect(panel).not.toHaveAttribute("data-running", "0");
  await expect(panel).toHaveAttribute("data-running", "0", { timeout: 150_000 });
  await expect(panel.locator('[data-testid="trial-verdict"][data-status="judged"]')).toHaveCount(
    12,
  );
  await expect(panel.getByTestId("who-films")).toContainText(
    "Muse Video 2 (fal) filme tous vos plans.",
  );
  // They are paid like the rest, on a line of their own.
  const report = await api<Report>("/api/v1/costs");
  expect(report.totals.reserved_usd).toBe(0);
  const budget = await api<Budget>("/api/v1/budget");
  expect(budget.daily.spent_usd).toBeCloseTo(report.totals.spent_usd, 4);

  // What a person chooses comes before what the trials say (ST-51).
  await page.getByRole("banner").getByTestId("video-model").click();
  await page
    .getByTestId("video-model-menu")
    .getByRole("radio", { name: /HeyGen Video 1/ })
    .click();
  await page.keyboard.press("Escape");
  await expect(panel.getByTestId("who-films")).toContainText("Vous avez choisi HeyGen Video 1");
});
