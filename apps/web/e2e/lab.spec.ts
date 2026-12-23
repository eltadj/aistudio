import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Locator, type Page } from "@playwright/test";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
import { login } from "./helpers";
import {
  type RGB,
  bandCentres,
  bandValues,
  canonicalJson,
  closeTo,
  displayedSize,
  fetchBytes,
  fingerprintColour,
  fingerprintText,
  grey,
  pixels,
  sha256Hex,
  solidPng,
} from "./media";

// Creative Lab S3 and S4 (docs/plan.md 17.5; L1-06) on the seeded Moon Laundromat universe,
// with the real API, the Lab worker (Temporal) and object storage (scripts/e2e_api.py). Mira
// has three approved images (anchor, -45°, +45°) of solid colours; fake.image paints the
// section 19 fingerprint into every output.

const MIRA_COLOURS: RGB[] = [
  [196, 72, 48],
  [48, 120, 196],
  [72, 160, 88],
];
const UPLOAD_COLOUR: RGB = [30, 200, 160];
/** JPEG thumbnails of a solid colour stay within a few levels of it. */
const THUMB_TOLERANCE = 8;

interface Output {
  id: string;
  index: number;
  state: string;
  asset: { id: string; sha256: string; thumbnail_asset_id: string | null };
}
interface Detail {
  id: string;
  status: string;
  request: {
    prompt: string;
    instruction?: string;
    references: { sha256: string; tag: string }[];
    spec_hash: string;
    size: string;
    n: number;
  };
  request_hash: string;
  spec: { references: { item: { asset_id: string; sha256: string } }[] };
  outputs: Output[];
}

const planned = (page: Page, filter = "") =>
  page.locator(`[data-testid="planned-reference"]${filter}`);

async function generation(page: Page, id: string): Promise<Detail> {
  const response = await page.request.get(`/api/v1/generations/${id}`);
  expect(response.ok()).toBe(true);
  return (await response.json()) as Detail;
}

/** Centre colour of the image an `<img>` shows, from the bytes behind its `src`. */
async function shownColour(page: Page, img: Locator): Promise<RGB> {
  const src = await img.getAttribute("src");
  const { colours } = await pixels(page, await fetchBytes(page, src!), "centre");
  return colours[0]!;
}

test.beforeEach(async ({ page }) => {
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
});

test("@Mira brings her references, one removed and one import added, 4 images arrive live, kept and rejected, the inspector shows the exact request", async ({
  page,
}) => {
  test.setTimeout(150_000);

  // S3: a new free exploration opens S4.
  await page.goto("/u/moon-laundromat/lab");
  await page.getByTestId("lab-new").click();
  await page.getByRole("menuitem", { name: "Exploration libre" }).click();
  await expect(page).toHaveURL(/\/u\/moon-laundromat\/lab\/[0-9a-f-]{36}$/);
  await expect(page.getByTestId("gallery-empty")).toBeVisible();

  // The prompt mentions Mira: her approved images join as thumbnails, automatically.
  await page.getByRole("textbox", { name: "Prompt" }).click();
  await page.keyboard.type("@mir");
  await expect(
    page.getByTestId("mention-menu").getByRole("option", { name: /Mira/ }),
  ).toBeVisible();
  await page.keyboard.press("Enter");
  await page.keyboard.type("plie le linge sous la pluie");

  const auto = planned(page, '[data-source="auto"]');
  await expect(auto).toHaveCount(3);
  for (const ref of await auto.all()) {
    const img = ref.locator("img");
    await expect(img).toBeVisible();
    expect((await displayedSize(img)).width).toBeGreaterThan(0);
    const colour = await shownColour(page, img);
    expect(MIRA_COLOURS.some((c) => closeTo(colour, c, THUMB_TOLERANCE))).toBe(true);
  }
  const autoIds = await auto.evaluateAll((nodes) => nodes.map((n) => n.dataset.assetId!));

  // Remove one of them…
  const removed = autoIds.at(-1)!;
  await planned(page, `[data-asset-id="${removed}"]`)
    .getByRole("button", { name: /Retirer la référence/ })
    .click();
  await expect(planned(page, `[data-asset-id="${removed}"]`)).toHaveCount(0);
  await expect(auto).toHaveCount(2);

  // …and import an image of our own.
  const png = solidPng(96, 128, UPLOAD_COLOUR);
  await page.getByTestId("reference-upload").setInputFiles({
    name: "moodboard.png",
    mimeType: "image/png",
    buffer: png,
  });
  const imported = planned(page, '[data-source="manual"]');
  await expect(imported).toHaveCount(1, { timeout: 20_000 });
  const importedId = (await imported.getAttribute("data-asset-id"))!;
  expect(closeTo(await shownColour(page, imported.locator("img")), UPLOAD_COLOUR, 8)).toBe(true);
  await expect(page.getByTestId("reference-count")).toHaveText(/^3 \/ \d+$/);

  // The estimate shows before launch (the fake model costs nothing).
  await expect(page.getByTestId("launch-cost")).toContainText("0,00");
  await expect(page.getByTestId("launch")).toBeEnabled();

  // ST-16 · Each reference says where it goes in the request a launch sends: the fake carries
  // them, in order, under their tags.
  await expect(planned(page).last()).toHaveAttribute("data-field", "references[2].url");
  const shown = await planned(page).evaluateAll((nodes) =>
    nodes.map((n) => ({
      tag: n.dataset.tag!,
      asset: n.dataset.assetId!,
      field: n.dataset.field ?? "",
      auto: n.dataset.source === "auto",
    })),
  );
  expect(shown.map((r) => [r.tag, r.field])).toEqual([
    ["@Image1", "references[0].url"],
    ["@Image2", "references[1].url"],
    ["@Image3", "references[2].url"],
  ]);
  await expect(planned(page, '[data-lost="true"]')).toHaveCount(0);
  await page.getByTestId("launch").click();

  // Four images arrive live, without a reload.
  const group = page.getByTestId("generation-group").first();
  await expect(group).toBeVisible();
  const cards = group.getByTestId("output-card");
  await expect(cards).toHaveCount(4, { timeout: 60_000 });
  await expect(group).toHaveAttribute("data-status", "completed");
  const detail = await generation(page, (await group.getAttribute("data-generation-id"))!);
  const request = detail.request;
  expect(request.n).toBe(4);

  // The request carries the import and Mira's two remaining images, not the removed one.
  expect(request.references.map((r) => r.sha256)).toContain(sha256Hex(png));
  const sent = detail.spec.references.map((r) => r.item.asset_id);
  expect(sent).toHaveLength(3);
  expect(sent).toContain(importedId);
  expect(sent).not.toContain(removed);
  // Mention → image: each tag the tray showed is, in the stored request, the image it showed;
  // Mira's mention names her own tags in the provider text.
  const shaOf = new Map(detail.spec.references.map((r) => [r.item.asset_id, r.item.sha256]));
  for (const r of shown)
    expect(request.references.find((x) => x.tag === r.tag)?.sha256).toBe(shaOf.get(r.asset));
  const miraTags = shown.filter((r) => r.auto).map((r) => r.tag);
  expect(request.prompt).toContain(`Mira (${miraTags.join(" ")})`);

  // Section 19 on the 4 images: the bytes are the output's, the pixels its fingerprint, and
  // the gallery shows its thumbnail at the real ratio.
  const [width, height] = request.size.split("x").map(Number) as [number, number];
  const text = fingerprintText(request.prompt, request.instruction ?? "");
  const firstRef = request.references[0]?.sha256 ?? null;
  for (const card of await cards.all()) {
    const index = Number(await card.getAttribute("data-index"));
    const output = detail.outputs.find((o) => o.index === index)!;
    await expect(card).toHaveAttribute("data-asset-id", output.asset.id);

    const original = await fetchBytes(page, `/api/v1/assets/${output.asset.id}/content`);
    expect(sha256Hex(original)).toBe(output.asset.sha256);
    const expected = fingerprintColour(text, firstRef, index);
    const decoded = await pixels(page, original, [
      [width >> 1, height >> 1],
      ...bandCentres(width, height),
    ]);
    expect([decoded.width, decoded.height]).toEqual([width, height]);
    expect(decoded.colours[0]).toEqual(expected);
    expect(decoded.colours.slice(1)).toEqual(bandValues(index, request.spec_hash).map(grey));

    const img = card.locator("img");
    await expect(img).toHaveAttribute(
      "src",
      `/api/v1/assets/${output.asset.thumbnail_asset_id ?? output.asset.id}/content`,
    );
    const shown = await displayedSize(img);
    expect(shown.width / shown.height).toBeCloseTo(width / height, 2);
    expect(closeTo(await shownColour(page, img), expected, THUMB_TOLERANCE)).toBe(true);
  }
  const fourColours = new Set(
    detail.outputs.map((o) => fingerprintColour(text, firstRef, o.index).join(",")),
  );
  expect(fourColours.size).toBe(4);

  // Keep one, reject another: the rejected one leaves the gallery.
  const keptId = (await cards.nth(0).getAttribute("data-output-id"))!;
  const rejectedId = (await cards.nth(1).getAttribute("data-output-id"))!;
  const card = (id: string) => page.locator(`[data-testid="output-card"][data-output-id="${id}"]`);
  await card(keptId).hover();
  await card(keptId)
    .getByRole("button", { name: /^Garder Image/ })
    .click();
  await expect(card(keptId)).toHaveAttribute("data-state", "kept");
  await expect(card(keptId).getByTestId("kept-mark")).toBeVisible();
  await card(rejectedId).hover();
  await card(rejectedId)
    .getByRole("button", { name: /^Rejeter Image/ })
    .click();
  await expect(card(rejectedId)).toHaveCount(0);
  await expect(cards).toHaveCount(3);
  const states = Object.fromEntries(
    (await generation(page, detail.id)).outputs.map((o) => [o.id, o.state]),
  );
  expect(states[keptId]).toBe("kept");
  expect(states[rejectedId]).toBe("rejected");

  // The inspector of the kept output: its hash, the exact request and its sha256.
  await card(keptId).locator("[data-output-button]").click();
  await expect(page).toHaveURL(new RegExp(`[?&]output=${keptId}`));
  const inspector = page.getByTestId("inspector");
  await expect(inspector).toHaveAttribute("data-output-id", keptId);
  const keptOutput = detail.outputs.find((o) => o.id === keptId)!;
  await expect(inspector.getByTestId("output-sha256")).toHaveAttribute(
    "data-value",
    keptOutput.asset.sha256,
  );
  await inspector.getByTestId("inspector-details").locator("summary").first().click();
  await inspector.getByTestId("inspector-request").locator("summary").click();
  const body = inspector.getByTestId("inspector-request-body");
  await expect(body).toBeVisible();
  const shownRequest = JSON.parse((await body.textContent())!) as unknown;
  expect(shownRequest).toEqual(request);
  const hash = inspector.getByTestId("inspector-request-hash");
  await expect(hash).toHaveAttribute("data-value", detail.request_hash);
  expect(sha256Hex(canonicalJson(shownRequest))).toBe(detail.request_hash);
  await inspector.getByTestId("inspector-references").locator("summary").click();
  const listed = await inspector
    .getByTestId("inspector-references")
    .locator("li")
    .evaluateAll((nodes) => nodes.map((n) => n.dataset.assetId));
  expect(listed).toEqual(sent);

  const a11y = await new AxeBuilder({ page }).include("#main").analyze();
  expect(a11y.violations).toEqual([]);

  // The filters are the URL's: "Rejetées" shows the rejected output, and only it.
  await page.getByRole("button", { name: "Rejetées" }).click();
  await expect(page).toHaveURL(/[?&]state=rejected/);
  await expect(page.getByTestId("output-card")).toHaveCount(1);
  await expect(page.getByTestId("output-card")).toHaveAttribute("data-output-id", rejectedId);
});

test("a new exploration opens at once, even while the list is slow to come back", async ({
  page,
}) => {
  await page.goto("/u/moon-laundromat/lab");
  await expect(page.getByTestId("exploration-card").first()).toBeVisible();
  let asked = 0;
  await page.route("**/api/v1/universes/*/explorations*", async (route) => {
    if (route.request().method() !== "GET") return route.fallback();
    asked += 1;
    await new Promise((done) => setTimeout(done, 20_000));
    await route.fulfill({ json: { items: [], next_cursor: null } }).catch(() => undefined);
  });
  await page.getByTestId("lab-new").click();
  await page.getByRole("menuitem", { name: "Scène" }).click();
  await expect(page).toHaveURL(/\/lab\/[0-9a-f-]{36}$/, { timeout: 10_000 });
  await expect(page.getByRole("textbox", { name: "Prompt" })).toBeVisible();
  expect(asked).toBeGreaterThan(0);
  await page.unrouteAll({ behavior: "ignoreErrors" });
});

test("keyboard: K keeps and X rejects the selected output; the exploration list shows the new one", async ({
  page,
}) => {
  test.setTimeout(120_000);
  await page.goto("/u/moon-laundromat/lab");
  await page.getByTestId("lab-new").click();
  await page.getByRole("menuitem", { name: "Scène" }).click();
  await expect(page).toHaveURL(/\/lab\/[0-9a-f-]{36}$/);
  const url = page.url();

  await page.getByRole("textbox", { name: "Prompt" }).click();
  await page.keyboard.type("Une laverie la nuit");
  await expect(page.getByTestId("launch-cost")).toContainText("0,00");
  await page.keyboard.press("ControlOrMeta+Enter");
  const cards = page.getByTestId("output-card");
  await expect(cards).toHaveCount(4, { timeout: 60_000 });

  // Without ?output, the first output is selected; K keeps it.
  await cards.nth(0).locator("[data-output-button]").click();
  const first = (await cards.nth(0).getAttribute("data-output-id"))!;
  await page.keyboard.press("k");
  await expect(cards.nth(0)).toHaveAttribute("data-state", "kept");
  // → moves to the next one; X rejects it, and the inspector moves on to its neighbour.
  await page.keyboard.press("ArrowRight");
  const second = (await cards.nth(1).getAttribute("data-output-id"))!;
  await expect(page.getByTestId("inspector")).toHaveAttribute("data-output-id", second);
  await page.keyboard.press("x");
  await expect(page.locator(`[data-output-id="${second}"]`)).toHaveCount(0);
  await expect(page.getByTestId("inspector")).not.toHaveAttribute("data-output-id", second);
  await expect(page.getByTestId("inspector")).not.toHaveAttribute("data-output-id", first);

  // The S3 grid lists the exploration with its generation.
  await page.goto("/u/moon-laundromat/lab?kind=scene");
  const tile = page.locator(`a[data-testid="exploration-card"][href="${new URL(url).pathname}"]`);
  await expect(tile).toHaveCount(1);
  await expect(tile).toContainText("1 génération");
});
