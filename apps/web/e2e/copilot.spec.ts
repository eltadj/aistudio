import { expect, test, type Locator, type Page } from "@playwright/test";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
import { chooseUniverse, login } from "./helpers";
import { closeTo, fetchBytes, fingerprintColour, fingerprintText, pixels } from "./media";

// The contextual copilot (ST-22), in a universe made for the run, with the real API, the Lab
// worker and storage (scripts/e2e_api.py). Claude answers from the FakeLLM (`contextual`): what
// is tested is what it is shown (the image on screen, what the exploration is about), that each
// request becomes a priced card, and that « Lancer » gives an image or a video made from the one
// on screen. fake.image paints a fingerprint of its prompt and first reference: the colour on
// screen proves which request the picture shown came from.

const THUMB_TOLERANCE = 8;

interface Detail {
  id: string;
  media: string;
  operator: string;
  source_output_id: string | null;
  spec: { params: Record<string, unknown>; source_asset_id: string | null };
  request: {
    prompt: string;
    instruction?: string;
    references: { sha256: string; role: string }[];
    source?: { sha256: string };
  };
  outputs: { id: string; asset: { id: string; sha256: string; width: number; height: number } }[];
}

const panel = (page: Page) => page.getByTestId("chat-panel");
const context = (page: Page) => page.getByTestId("claude-context");
const answers = (page: Page) =>
  page.locator('[data-testid="claude-message"][data-role="assistant"]');

async function api<T>(page: Page, path: string): Promise<T> {
  const response = await page.request.get(path);
  expect(response.ok(), path).toBe(true);
  return (await response.json()) as T;
}

/** A suggestion of the panel, sent as it is; the answer's card. */
async function suggest(page: Page, text: string) {
  const count = await answers(page).count();
  await panel(page).getByRole("button", { name: text }).click();
  const editor = page.getByRole("textbox", { name: "Message à Claude" });
  await expect(editor).toHaveText(text);
  await expect(editor).toBeFocused();
  await expect(page.getByTestId("claude-cost")).toContainText("$");
  const sent = page.waitForRequest(
    (r) => r.method() === "POST" && r.url().endsWith("/api/v1/chat"),
  );
  await page.keyboard.press("ControlOrMeta+Enter");
  const body = (await sent).postDataJSON() as { selection: { kind: string; id: string }[] };
  await expect(answers(page)).toHaveCount(count + 1, { timeout: 20_000 });
  return { body, card: answers(page).nth(count).getByTestId("chat-card") };
}

/** « Lancer », then the result of variant `n`, shown in the card itself. */
async function launch(page: Page, card: Locator, n = 0): Promise<Detail> {
  await expect(card.getByTestId("card-launch-cost")).toContainText("$");
  await card.getByTestId("card-launch").click();
  await expect(card).toHaveAttribute("data-launched", "true", { timeout: 20_000 });
  const variant = card.getByTestId("card-variant").nth(n);
  await expect(variant.getByTestId("variant-result")).toHaveAttribute("data-status", "completed", {
    timeout: 90_000,
  });
  const id = (await variant.getAttribute("data-generation-id"))!;
  return api<Detail>(page, `/api/v1/generations/${id}`);
}

async function newUniverse(page: Page) {
  const suffix = `${Date.now().toString(36)}${Math.floor(Math.random() * 1296).toString(36)}`;
  const universe = { slug: `copilote-${suffix}`, name: `Copilote ${suffix}` };
  const created = await page.request.post("/api/v1/universes", {
    data: universe,
    headers: { "Idempotency-Key": crypto.randomUUID() },
  });
  expect(created.status(), await created.text()).toBe(201);
  const { id } = (await created.json()) as { id: string };
  await page.reload();
  await chooseUniverse(page, universe.name);
  return { ...universe, id };
}

/** An exploration of a new character or place, open on its gallery with one picture made. */
async function exploration(
  page: Page,
  universe: { id: string; slug: string },
  kind: "character" | "location",
  title: string,
  prompt: string,
) {
  const created = await page.request.post(`/api/v1/universes/${universe.id}/explorations`, {
    data: { kind, title },
    headers: { "Idempotency-Key": crypto.randomUUID() },
  });
  expect(created.status(), await created.text()).toBe(201);
  const { id } = (await created.json()) as { id: string };
  await page.goto(`/u/${universe.slug}/lab/${id}?step=4`);
  // Nothing on screen yet: Claude still knows what it is about.
  await expect(context(page)).toHaveText(`Contexte : ${title}`);
  await page.getByRole("textbox", { name: "Prompt" }).click();
  await page.keyboard.type(prompt);
  await page.getByTestId("launch").click();
  const group = page.getByTestId("generation-group").first();
  await expect(group).toHaveAttribute("data-status", "completed", { timeout: 60_000 });
  const detail = await api<Detail>(
    page,
    `/api/v1/generations/${(await group.getAttribute("data-generation-id"))!}`,
  );
  return { id, detail };
}

test.beforeEach(async ({ page }) => {
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
});

test("a character on screen: change his jacket, show him in profile, animate the image; each is a card to launch, its result in the card", async ({
  page,
}) => {
  test.setTimeout(180_000);
  const universe = await newUniverse(page);
  const { detail } = await exploration(
    page,
    universe,
    "character",
    "Marcel",
    "Un vieux gardien, moustache blanche",
  );
  const first = detail.outputs[0]!;

  // The image on the stage is the context, without any selection.
  await expect(context(page)).toHaveAttribute("data-count", "1");
  await expect(context(page)).toContainText("Marcel · Image 1/");

  // « Change sa veste »: this image, modified; the rest of the request is the image itself.
  const jacket = await suggest(page, "Change sa veste");
  expect(jacket.body.selection).toEqual([{ kind: "output", id: first.id }]);
  await expect(jacket.card.getByTestId("card-title")).toHaveText("Modifier cette image, au choix");
  await expect(jacket.card.getByRole("img", { name: "Image modifiée" })).toHaveAttribute(
    "src",
    new RegExp(first.asset.id),
  );
  await expect(jacket.card.getByTestId("card-variant")).toHaveCount(2);
  const changed = await launch(page, jacket.card);
  expect(changed.operator).toBe("edit");
  expect(changed.source_output_id).toBe(first.id);
  expect(changed.spec.source_asset_id).toBe(first.asset.id);
  expect(changed.request.source!.sha256).toBe(first.asset.sha256);
  expect(changed.request.references).toEqual([]);
  const result = jacket.card.getByTestId("card-variant").first().getByTestId("variant-result");
  const src = (await result.getByRole("img").getAttribute("src"))!;
  const { colours } = await pixels(page, await fetchBytes(page, src), "centre");
  const expected = fingerprintColour(
    fingerprintText(changed.request.prompt, changed.request.instruction ?? ""),
    null,
    0,
  );
  expect(closeTo(colours[0]!, expected, THUMB_TOLERANCE)).toBe(true);
  // It opens in the viewer, and the gallery has it too.
  await result.getByTestId("media-open").click();
  await expect(page.getByTestId("viewer")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(
    page.locator(`[data-testid="generation-group"][data-generation-id="${changed.id}"]`),
  ).toHaveCount(1);

  // « Montre-le de profil »: a new image guided by the one picked, Marcel named.
  await page.locator(`[data-output-id="${first.id}"] [data-output-button]`).click();
  const profile = await suggest(page, "Montre-le de profil");
  expect(profile.body.selection).toEqual([{ kind: "output", id: first.id }]);
  await expect(profile.card.getByTestId("card-title")).toHaveText("Nouvelle image");
  await expect(profile.card.locator('[data-slot="mention-pill"]')).toHaveText(/Marcel/);
  const side = await launch(page, profile.card);
  expect(side.operator).toBe("generate");
  expect(side.request.references.map((r) => r.sha256)).toEqual([first.asset.sha256]);

  // « Anime cette image »: a video that starts from it, in its frame.
  await page.locator(`[data-output-id="${first.id}"] [data-output-button]`).click();
  const animate = await suggest(page, "Anime cette image");
  await expect(animate.card.getByTestId("card-title")).toHaveText("Nouvelle vidéo");
  const video = await launch(page, animate.card);
  expect(video.media).toBe("video");
  expect(video.request.references).toEqual([
    expect.objectContaining({ sha256: first.asset.sha256, role: "keyframe" }),
  ]);
  expect([first.asset.width, first.asset.height]).toEqual([832, 1216]);
  expect(video.spec.params.ratio).toBe("3:4"); // the closest, not the model's 9:16

  // Emptied, the context stays so until the screen shows something else.
  await panel(page).getByRole("button", { name: "Vider la sélection" }).click();
  await expect(context(page)).toHaveAttribute("data-count", "0");
  await expect(context(page)).toHaveText("Contexte : Marcel");
});

test("a place on screen: another version of it, wide like the place", async ({ page }) => {
  test.setTimeout(150_000);
  const universe = await newUniverse(page);
  const { detail } = await exploration(
    page,
    universe,
    "location",
    "Le quai",
    "Un quai désert, une grue rouge",
  );
  const first = detail.outputs[0]!;
  expect(first.asset.width).toBeGreaterThan(first.asset.height);

  const other = await suggest(page, "Crée une autre version de ce lieu");
  expect(other.body.selection).toEqual([{ kind: "output", id: first.id }]);
  await expect(other.card.getByTestId("card-title")).toHaveText("Nouvelles images");
  await expect(other.card.getByTestId("card-variant")).toHaveCount(2);
  const version = await launch(page, other.card, 1);
  expect(version.request.references.map((r) => r.sha256)).toEqual([first.asset.sha256]);
  expect(version.outputs[0]!.asset.width).toBeGreaterThan(version.outputs[0]!.asset.height);
});

test("a reference picked in the library: the card opens its own exploration in the Lab", async ({
  page,
}) => {
  test.setTimeout(120_000);
  await page.goto("/u/moon-laundromat/library/mira?tab=references");
  // The entity on screen is the context; then the image picked.
  await expect(context(page)).toContainText("Mira");
  const options = page.getByRole("listbox", { name: "Références de la capsule" });
  await options.getByRole("option").first().click();
  await expect(context(page)).toContainText(/^Mira · /);
  const asked = await suggest(page, "Change sa veste");
  expect(asked.body.selection).toHaveLength(1);
  expect(asked.body.selection[0]!.kind).toBe("reference");
  const changed = await launch(page, asked.card);
  expect(changed.operator).toBe("edit");

  await asked.card.getByRole("link", { name: "Ouvrir dans le Lab" }).click();
  await expect(page).toHaveURL(/\/u\/moon-laundromat\/lab\/[0-9a-f-]{36}$/);
  await expect(
    page.locator(`[data-testid="generation-group"][data-generation-id="${changed.id}"]`),
  ).toHaveCount(1);
});
