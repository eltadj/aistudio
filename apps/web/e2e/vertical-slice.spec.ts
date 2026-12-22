import { expect, test, type Locator, type Page, type TestInfo } from "@playwright/test";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
import { login } from "./helpers";
import {
  type RGB,
  closeTo,
  fetchBytes,
  fingerprintColour,
  fingerprintText,
  pixels,
  sha256Hex,
  videoFrame,
} from "./media";

// L1 milestone criterion (docs/plan.md 20, L1; ticket L1-13): from an empty universe, in the
// browser, a new character goes from a description to a 6 s video, with the estimate shown
// before every paid step, the budget agreeing with `cost_ledger`, and every medium checked
// as section 19 says (bytes, fingerprint colour, duration). The real API, the Lab worker,
// Temporal and object storage run with fake providers (scripts/e2e_api.py): Claude answers
// from a FakeLLM, fake.image and fake.video paint the fingerprint. The media end up on a
// contact sheet attached to the run (contact-sheet.png, a CI artifact).
//
// The universe is made through the API: creating one in the browser is S2, ticket L2-10.

/** The views set of config/lab_presets.yaml: front, ¾ left and right, profiles, back. */
const VIEW_YAWS = [0, -45, 45, -90, 90, 180];
const EXPRESSIONS = 6;
const VIDEO_S = 6;
/** A PNG shown as is keeps its colour; JPEG thumbnails and H.264 frames stay this close. */
const EXACT = 1;
const LOSSY = 8;
/** A cost chip: "≈ 0,00 $", "0,03 $". */
const MONEY = /\d,\d{2}\u202f\$/;

interface Output {
  id: string;
  index: number;
  tags: string[];
  attrs: { view_yaw?: number | null; expression?: string | null };
  asset: { id: string; sha256: string; thumbnail_asset_id: string | null };
}
interface Detail {
  id: string;
  status: string;
  request: { prompt: string; instruction?: string; references: { sha256: string }[] };
  outputs: Output[];
  sheet: { sheet_id: string; set: string; cells: { key: string }[] } | null;
  created_at: string;
}
interface Budget {
  day_start: string;
  lab: { spent_usd: number };
  daily: { spent_usd: number };
}
interface Ledger {
  settled_usd: string;
  lab_settled_usd: string;
  settlements: number;
}

async function api<T>(page: Page, path: string): Promise<T> {
  const response = await page.request.get(path);
  expect(response.ok(), path).toBe(true);
  return (await response.json()) as T;
}

async function generations(page: Page, explorationId: string): Promise<Detail[]> {
  const feed = await api<{ items: { id: string }[] }>(
    page,
    `/api/v1/generations?exploration_id=${explorationId}&limit=50`,
  );
  return Promise.all(feed.items.map((g) => api<Detail>(page, `/api/v1/generations/${g.id}`)));
}

/** The colour at the centre of what an `<img>` shows, read from the bytes behind its `src`. */
async function shown(page: Page, img: Locator): Promise<{ sha: string; colour: RGB }> {
  const bytes = await fetchBytes(page, (await img.getAttribute("src"))!);
  const { colours } = await pixels(page, bytes, "centre");
  return { sha: sha256Hex(bytes), colour: colours[0]! };
}

/** Where the fake painted an output: its generation's text, first reference and index. */
function expectedColour(generation: Detail, index: number): RGB {
  const { prompt, instruction, references } = generation.request;
  return fingerprintColour(
    fingerprintText(prompt, instruction ?? ""),
    references[0]?.sha256 ?? null,
    index,
  );
}

const money = (usd: number) =>
  `${new Intl.NumberFormat("fr-FR", { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(usd)}\u202f$`;

/** Every medium of the run on one page, as a PNG attached to the test (and a CI artifact). */
async function contactSheet(
  page: Page,
  testInfo: TestInfo,
  media: readonly { label: string; assetId: string }[],
) {
  const tiles = [];
  for (const m of media) {
    const bytes = await fetchBytes(page, `/api/v1/assets/${m.assetId}/content`);
    const mime = bytes[0] === 0x89 ? "image/png" : "image/jpeg";
    tiles.push(
      `<figure><img src="data:${mime};base64,${bytes.toString("base64")}"><figcaption>${m.label}</figcaption></figure>`,
    );
  }
  const sheet = await page.context().newPage();
  await sheet.setViewportSize({ width: 1200, height: 800 });
  await sheet.setContent(
    `<!doctype html><style>
      body{margin:16px;background:#111;color:#ddd;font:12px sans-serif}
      main{display:flex;flex-wrap:wrap;gap:12px}
      figure{margin:0;display:flex;flex-direction:column;gap:4px}
      img{height:160px;width:auto;border-radius:4px}
    </style><h1>Vertical slice · ${media.length} médias</h1><main>${tiles.join("")}</main>`,
  );
  await expect
    .poll(() => sheet.evaluate(() => [...document.images].every((i) => i.naturalWidth > 0)))
    .toBe(true);
  const path = testInfo.outputPath("contact-sheet.png");
  await sheet.screenshot({ path, fullPage: true });
  await testInfo.attach("contact-sheet", { path, contentType: "image/png" });
  await sheet.close();
}

const rail = (page: Page, name: RegExp) =>
  page.getByTestId("journey-rail").getByRole("button", { name });

let universe: { slug: string; name: string };

test.beforeEach(async ({ page }) => {
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
  const suffix = `${Date.now().toString(36)}${Math.floor(Math.random() * 1296).toString(36)}`;
  universe = { slug: `tranche-${suffix}`, name: `Tranche ${suffix}` };
});

test("vertical slice: from a description to a 6 s video, every paid step priced first, the budget equal to the ledger", async ({
  page,
}, testInfo) => {
  test.setTimeout(360_000);
  const started = new Date().toISOString();
  const media: { label: string; assetId: string }[] = [];

  // 0 · S2 Start: the universe from the form, then home with it chosen.
  await page.goto("/welcome");
  await page.getByTestId("universe-name").fill(universe.name);
  await expect(page.getByTestId("universe-form")).toContainText(`/u/${universe.slug}`);
  await page.getByTestId("universe-format-16:9").click();
  await page.getByTestId("create-universe").click();
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByTestId("home-universe")).toContainText(universe.name);

  // 1 · « Nouveau personnage », then a description.
  await page.getByTestId("home-new-character").click();
  await expect(page).toHaveURL(new RegExp(`/u/${universe.slug}/lab/[0-9a-f-]{36}\\?step=2$`));
  const explorationId = page.url().match(/lab\/([0-9a-f-]{36})/)![1]!;
  await page.getByRole("textbox", { name: "Description" }).click();
  await page.keyboard.type("Un vieux veilleur de nuit de laverie, voûté, en pull moutarde");
  await expect(page.getByTestId("brief-saved")).toHaveText("Enregistré", { timeout: 10_000 });
  await page.getByTestId("journey-next").click();

  // 2 · Claude structures the description: its estimate first.
  await expect(page).toHaveURL(/[?&]step=3/);
  await expect(page.getByTestId("structure-cost")).toContainText(MONEY);
  await page.getByTestId("structure").click();
  const profile = page.getByTestId("profile-card");
  await expect(profile).toHaveAttribute("data-origin", "claude");
  await expect(profile.getByRole("textbox", { name: "Nom", exact: true })).toHaveValue(
    "Arthur Penn",
  );
  await page.getByTestId("profile-apply").click();
  await expect(page).toHaveURL(/[?&]step=4/);

  // 3 · Four concepts, priced then launched; two compared; the first chosen.
  await expect(page.getByTestId("launch-cost")).toContainText(MONEY);
  await page.getByTestId("launch").click();
  const concepts = page.getByTestId("generation-group").first().getByTestId("output-card");
  await expect(concepts).toHaveCount(4, { timeout: 60_000 });
  const [conceptGeneration] = await generations(page, explorationId);
  expect(conceptGeneration!.outputs).toHaveLength(4);
  for (const output of conceptGeneration!.outputs) {
    // The card shows the output's own thumbnail (or the image itself), with its fingerprint.
    const card = page.locator(`[data-testid="output-card"][data-output-id="${output.id}"]`);
    const img = card.locator("img").first();
    const shownId = output.asset.thumbnail_asset_id ?? output.asset.id;
    await expect(img).toHaveAttribute("src", `/api/v1/assets/${shownId}/content`);
    const { sha, colour } = await shown(page, img);
    expect(sha).toBe((await api<{ sha256: string }>(page, `/api/v1/assets/${shownId}`)).sha256);
    const tolerance = output.asset.thumbnail_asset_id ? LOSSY : EXACT;
    expect(closeTo(colour, expectedColour(conceptGeneration!, output.index), tolerance)).toBe(true);
    media.push({ label: `Concept ${output.index + 1}`, assetId: output.asset.id });
  }
  for (const i of [0, 1]) {
    await concepts.nth(i).getByTestId("compare-toggle").click();
    await expect(concepts.nth(i).getByTestId("compare-toggle")).toBeChecked();
  }
  await page.getByTestId("open-compare").click();
  await expect(page).toHaveURL(/[?&]step=5/);
  const panes = page.getByTestId("compare-pane");
  await expect(panes).toHaveCount(2);
  const conceptImage = panes.nth(0).getByTestId("compare-image");
  const conceptSha = (await conceptImage.getAttribute("data-sha256"))!;
  expect((await shown(page, conceptImage)).sha).toBe(conceptSha);
  await panes.nth(0).getByTestId("choose-concept").click();
  await expect(page).toHaveURL(/[?&]step=7/);

  // 4 · Six views and the expressions, priced then launched; every cell fills.
  const setBox = (set: string) =>
    page.locator(`[data-testid="sheet-set"][data-set="${set}"] input[type="checkbox"]`);
  await expect(setBox("views")).toBeChecked();
  await expect(setBox("expressions")).toBeChecked();
  await expect(page.getByTestId("launch-sheet-cost")).toContainText(MONEY);
  await page.getByTestId("launch-sheet").click();
  const cells = page.getByTestId("sheet-cell");
  const cellCount = VIEW_YAWS.length + EXPRESSIONS;
  await expect(cells).toHaveCount(cellCount);
  await expect(page.locator('[data-testid="sheet-cell"][data-state="done"]')).toHaveCount(
    cellCount,
    { timeout: 90_000 },
  );
  await expect(page.getByTestId("sheet-count")).toHaveText(`${cellCount}/${cellCount}`);
  // One generation of one image per cell (ADR 0008).
  const sheets = (await generations(page, explorationId))
    .filter((g) => g.sheet)
    .sort((a, b) => a.created_at.localeCompare(b.created_at));
  const views = sheets.filter((g) => g.sheet!.set === "views");
  const expressions = sheets.filter((g) => g.sheet!.set === "expressions");
  // Written in one transaction: they share created_at, so the angles are compared as a set.
  expect(views.map((g) => g.outputs[0]!.attrs.view_yaw!).sort((a, b) => a - b)).toEqual(
    [...VIEW_YAWS].sort((a, b) => a - b),
  );
  expect(expressions).toHaveLength(EXPRESSIONS);
  expect(expressions.every((g) => g.outputs[0]!.attrs.expression)).toBe(true);
  for (const generation of [...views, ...expressions]) {
    // Each made from the chosen concept, as the first reference sent, one image only.
    expect(generation.request.references[0]!.sha256).toBe(conceptSha);
    expect(generation.outputs).toHaveLength(1);
    const output = generation.outputs[0]!;
    const img = page.locator(`[data-testid="sheet-cell"][data-output-id="${output.id}"] img`);
    const { colour } = await shown(page, img);
    expect(closeTo(colour, expectedColour(generation, 0), LOSSY)).toBe(true);
    const what = generation.sheet!.set === "views" ? "Vue" : "Expression";
    media.push({
      label: `${what} ${output.attrs.view_yaw ?? output.attrs.expression}`,
      assetId: output.asset.id,
    });
  }

  // 5 · Tags: Claude suggests (priced first), a person keeps one, refuses one, adds one.
  await rail(page, /Étiquettes/).click();
  await expect(page).toHaveURL(/[?&]step=8/);
  await expect(page.getByTestId("tag-item")).toHaveCount(cellCount);
  const frontView = views.find((g) => g.outputs[0]!.attrs.view_yaw === 0)!;
  const front = frontView.outputs[0]!;
  await page
    .locator(`[data-testid="tag-item"][data-output-id="${front.id}"]`)
    .getByRole("button")
    .first()
    .click();
  const editor = page.getByTestId("tag-editor");
  await expect(page.getByTestId("suggest-tags-cost")).toContainText(MONEY);
  await page.getByTestId("suggest-tags").click();
  const suggested = editor.getByTestId("suggested-list");
  await suggested.getByRole("button", { name: "Accepter le tag pull-moutarde" }).click();
  await suggested.getByRole("button", { name: "Refuser le tag planche" }).click();
  await editor.getByRole("textbox", { name: "Ajouter un tag" }).fill("voûté");
  await editor.getByRole("textbox", { name: "Ajouter un tag" }).press("Enter");
  await expect(editor.getByTestId("tag-list")).toContainText("pull-moutarde");
  await expect(editor.getByTestId("tag-list")).toContainText("voûté");
  await expect
    .poll(async () => {
      const detail = await api<Detail>(page, `/api/v1/generations/${frontView.id}`);
      return detail.outputs.find((o) => o.id === front.id)!.tags;
    })
    .toEqual(["pull-moutarde", "voûté"]);

  // 6 · References: the sheet proposed, the concept marked as anchor, each one approved.
  await rail(page, /Références/).click();
  await expect(page).toHaveURL(/[?&]step=10/);
  const tray = page.getByTestId("proposal-tray");
  await expect(tray.getByTestId("proposal-item")).toHaveCount(cellCount);
  await expect(page.getByTestId("propose-references")).toHaveText(
    `Proposer ${cellCount} références`,
  );
  await page.getByTestId("propose-references").click();
  const board = page.getByTestId("reference-board");
  await expect(board).toHaveAttribute("data-candidates", String(cellCount + 1));
  await expect(page.getByTestId("review-label")).toHaveText(/^Officielle/);
  await page.keyboard.press("a");
  await page.getByRole("button", { name: "En faire la référence officielle" }).click();
  for (let left = cellCount; left > 0; left--) {
    await expect(board).toHaveAttribute("data-candidates", String(left));
    await expect(page.getByTestId("review-approve")).toBeEnabled();
    await page.keyboard.press("a");
  }
  await expect(board).toHaveAttribute("data-approved", String(cellCount + 1));

  // 7 · The capsule, checked (priced first), then the entry into canon, approved.
  // The bar goes on: the voice, which can wait, then the identity card.
  await page.getByTestId("journey-next").click();
  await expect(page).toHaveURL(/[?&]step=11/);
  await expect(page.getByTestId("next-done")).toHaveText("La voix est facultative");
  await page.getByTestId("journey-next").click();
  await expect(page).toHaveURL(/[?&]step=12/);
  await expect(page.getByTestId("check-capsule-cost")).toContainText(MONEY);
  await page.getByTestId("check-capsule").click();
  await expect(page.getByTestId("capsule-checklist")).toHaveAttribute("data-complete", "true");
  const check = (key: string) => page.locator(`[data-testid="capsule-check"][data-key="${key}"]`);
  for (const key of ["anchor", "views", "expressions"]) {
    await expect(check(key)).toHaveAttribute("data-ok", "true");
  }
  await expect(check("views").getByTestId("capsule-check-count")).toHaveText("6/6");
  await page.getByTestId("capsule-details").locator("summary").click();
  await expect(page.getByTestId("coherence-ok")).toBeVisible();
  await expect(page.getByTestId("capsule-manifest")).toContainText(
    `${cellCount + 1} références approuvées`,
  );
  await page.getByTestId("capsule-to-canon").click();
  await expect(page).toHaveURL(/[?&]step=13/);
  await page.getByTestId("propose-canon").click();
  await expect(page.getByTestId("canon-diff")).toHaveAttribute("data-status", "awaiting_approval");
  await page.getByTestId("approve-canon").click();
  await expect(page.getByTestId("toast")).toContainText("Arthur Penn est au canon");
  await expect(page).toHaveURL(/[?&]step=14/);
  await expect(page.getByTestId("canon-done")).toContainText("Arthur Penn est au canon");

  // 8 · In the Lab, « @Arthur Penn salue la caméra »: a 6 s video, priced, that plays.
  await page.getByTestId("experiment-with").click();
  await expect(page).toHaveURL(new RegExp(`/u/${universe.slug}/lab/[0-9a-f-]{36}$`));
  const prompt = page.getByRole("textbox", { name: "Prompt" });
  await expect(prompt.locator('[data-slot="mention-pill"]')).toContainText("Arthur Penn");
  await prompt.click();
  await page.keyboard.press("ControlOrMeta+a");
  await page.keyboard.press("Backspace");
  await page.keyboard.type("@Arth");
  await expect(
    page.getByTestId("mention-menu").getByRole("option", { name: /Arthur Penn/ }),
  ).toBeVisible();
  await page.keyboard.press("Enter");
  await page.keyboard.type("salue la caméra");
  await expect(prompt).toHaveText(/Arthur Penn\s+salue la caméra/);
  await page.getByTestId("media-switch").locator('[data-media="video"]').click();
  await page.getByTestId("composer-settings").click();
  const picker = page.getByTestId("model-picker");
  await picker.locator('[data-param="duration"]').fill(String(VIDEO_S));
  await picker.locator('[data-param="ratio"]').selectOption("16:9");
  await expect(page.getByTestId("launch")).toHaveText(/Générer la vidéo/);
  await expect(page.getByTestId("launch-cost")).toContainText(MONEY);
  await page.getByTestId("launch").click();

  const videoGroup = page.getByTestId("generation-group").first();
  await expect(videoGroup.getByTestId("generation-video")).toHaveText(`${VIDEO_S} s · 16:9`);
  await expect(videoGroup).toHaveAttribute("data-status", "completed", { timeout: 90_000 });
  const video = await api<
    Detail & {
      request: { duration: number; ratio: string };
      outputs: (Output & { asset: { duration_ms: number; fps: number } })[];
    }
  >(page, `/api/v1/generations/${(await videoGroup.getAttribute("data-generation-id"))!}`);
  expect([video.request.duration, video.request.ratio]).toEqual([VIDEO_S, "16:9"]);
  expect(video.request.prompt).toContain("Arthur Penn");
  expect(video.request.prompt).toContain("salue la caméra");
  // His anchor (the concept chosen) leads the references sent.
  expect(video.request.references[0]!.sha256).toBe(conceptSha);
  const clip = video.outputs[0]!;
  const frame = 1 / clip.asset.fps;
  expect(Math.abs(clip.asset.duration_ms / 1000 - VIDEO_S)).toBeLessThanOrEqual(frame);
  const cardVideo = videoGroup.getByTestId("card-video");
  await expect(cardVideo).toHaveAttribute("src", `/api/v1/assets/${clip.asset.id}/content`);
  const clipBytes = await fetchBytes(page, (await cardVideo.getAttribute("src"))!);
  expect(sha256Hex(clipBytes)).toBe(clip.asset.sha256);
  await expect
    .poll(() => cardVideo.evaluate((v: HTMLVideoElement) => v.readyState))
    .toBeGreaterThanOrEqual(1);
  expect(
    Math.abs((await cardVideo.evaluate((v: HTMLVideoElement) => v.duration)) - VIDEO_S),
  ).toBeLessThanOrEqual(frame);
  const decoded = await videoFrame(page, clipBytes, 1);
  expect(decoded.width / decoded.height).toBeCloseTo(16 / 9, 2);
  expect(closeTo(decoded.centre, expectedColour(video, 0), LOSSY)).toBe(true);
  await videoGroup.getByTestId("output-card").hover();
  await expect
    .poll(() => cardVideo.evaluate((v: HTMLVideoElement) => v.currentTime))
    .toBeGreaterThan(0);
  expect(clip.asset.thumbnail_asset_id).toBeTruthy();
  media.push({ label: `Vidéo ${VIDEO_S} s (affiche)`, assetId: clip.asset.thumbnail_asset_id! });

  // The budget shown and the ledger agree: today's settlements, and this run's.
  await page.reload();
  const budget = await api<Budget>(page, "/api/v1/budget");
  const today = await api<Ledger>(
    page,
    `/api/v1/dev/cost-ledger?since=${encodeURIComponent(budget.day_start)}`,
  );
  expect(Number(today.lab_settled_usd)).toBeCloseTo(budget.lab.spent_usd, 6);
  expect(Number(today.settled_usd)).toBeCloseTo(budget.daily.spent_usd, 6);
  // The live stream opens once the page is hydrated: the pill answers clicks from then on.
  await expect(page.locator("#jobs-drawer")).toHaveAttribute("data-stream", "open");
  await page.getByTestId("budget-pill").click();
  const detail = page.getByRole("dialog", { name: "Détail du budget" });
  await expect(detail).toContainText(`Réglé ${money(Number(today.lab_settled_usd))}`);
  await expect(detail).toContainText(`Réglé ${money(Number(today.settled_usd))}`);
  const run = await api<Ledger>(
    page,
    `/api/v1/dev/cost-ledger?since=${encodeURIComponent(started)}`,
  );
  // Claude's actions and the capsule check were paid; the fake generations cost nothing.
  expect(run.settlements).toBeGreaterThan(0);
  expect(Number(run.settled_usd)).toBeGreaterThan(0);
  await page.keyboard.press("Escape");

  await contactSheet(page, testInfo, media);
  expect(media).toHaveLength(4 + cellCount + 1);
});
