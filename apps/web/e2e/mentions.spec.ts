import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page, type Route } from "@playwright/test";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
import { centreColour, routeSolidImages } from "./fixtures";
import { login } from "./helpers";

// Mentions (docs/plan.md 17.13 and 19, U1-06) on the seeded "Moon Laundromat" universe.
// The real API answers GET /mentions; the e2e stack has no object store, so the test adds a
// thumbnail id to Mira's answer and serves that image as a solid colour.

const MIRA = "00000000-0000-4000-8000-000000000001";
const THUMB = "a0000000-0000-4000-8000-0000000000a1";
const COLOUR = "#e0a020";

interface MentionJson {
  id: string;
  name: string;
  thumbnail_asset_id: string | null;
}

/** Mira gets a thumbnail; `rename` changes her name in every answer from then on. */
async function routeMentions(page: Page) {
  const state = { name: null as string | null };
  await page.route(/\/api\/v1\/mentions\?/, async (route: Route) => {
    const response = await route.fetch();
    const body = (await response.json()) as MentionJson[];
    const patched = body.map((m) =>
      m.id === MIRA ? { ...m, thumbnail_asset_id: THUMB, name: state.name ?? m.name } : m,
    );
    await route.fulfill({ status: response.status(), json: patched });
  });
  await routeSolidImages(page, { [THUMB]: { colour: COLOUR, width: 64, height: 64 } });
  return {
    rename: (name: string) => {
      state.name = name;
    },
  };
}

async function universeId(page: Page): Promise<string> {
  const response = await page.request.get("/api/v1/universes");
  const body = (await response.json()) as { items: { id: string; slug: string }[] };
  return body.items.find((u) => u.slug === "moon-laundromat")!.id;
}

const editor = (page: Page) => page.getByRole("textbox", { name: "Message à Claude" });
const menu = (page: Page) => page.getByTestId("mention-menu");
const pillIn = (page: Page) => editor(page).locator('[data-slot="mention-pill"]');
/** The person's message in the conversation (Claude's answer follows it). */
const sentMessage = (page: Page) =>
  page.locator('[data-testid="claude-message"][data-role="user"]').last();

// An answer still being patched when a test ends is nobody's failure.
test.afterEach(({ page }) => page.unrouteAll({ behavior: "ignoreErrors" }));

test.beforeEach(async ({ page }) => {
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
});

test("typing @mi lists Mira with her thumbnail, Enter inserts her pill, the request carries her id", async ({
  page,
}) => {
  await routeMentions(page);
  await page.goto("/u/moon-laundromat/library");
  await editor(page).click();
  await page.keyboard.type("Le frère de @mi");

  const option = menu(page).getByRole("option", { name: /Mira/ });
  await expect(option).toHaveAttribute("data-entity-id", MIRA);
  await expect(option).toHaveAttribute("aria-selected", "true");
  const thumb = option.getByRole("img", { name: "Vignette de Mira" });
  await expect(thumb).toBeVisible();
  expect(await centreColour(thumb)).toBe(COLOUR);

  await page.keyboard.press("Enter");
  await expect(menu(page)).toBeHidden();
  await expect(pillIn(page)).toHaveAttribute("data-entity-id", MIRA);
  await expect(pillIn(page)).toHaveText(/Mira/);
  await page.keyboard.type("plie le linge");

  const sent = page.waitForRequest(
    (r) => r.method() === "POST" && r.url().endsWith("/api/v1/chat"),
  );
  await page.keyboard.press("ControlOrMeta+Enter");
  const body = (await sent).postDataJSON() as {
    universe_id: string;
    workspace: string;
    message: { language: string; segments: Record<string, unknown>[] };
  };
  expect(body.universe_id).toBe(await universeId(page));
  expect(body.workspace).toBe("lab");
  expect(body.message.language).toBe("fr");
  expect(body.message.segments).toEqual([
    { ir_version: "1", kind: "text", text: "Le frère de " },
    {
      ir_version: "1",
      kind: "mention",
      entity: { ir_version: "1", entity_id: MIRA, slug: "mira" },
      label: "Mira",
    },
    { ir_version: "1", kind: "text", text: " plie le linge" },
  ]);
  // The message is shown with the pill, and the box is empty again.
  const message = sentMessage(page);
  await expect(message).toContainText("Le frère de");
  await expect(message.locator('[data-slot="mention-pill"]')).toHaveAttribute(
    "data-entity-id",
    MIRA,
  );
  await expect(pillIn(page)).toHaveCount(0);
});

test("renaming the entity updates the pill's label", async ({ page }) => {
  const mentions = await routeMentions(page);
  await page.goto("/u/moon-laundromat/library");
  await editor(page).click();
  await page.keyboard.type("@mira");
  await expect(menu(page).getByRole("option", { name: /Mira/ })).toBeVisible();
  await page.keyboard.press("Enter");
  await expect(pillIn(page)).toHaveText(/Mira/);
  await page.keyboard.press("ControlOrMeta+Enter");
  // The box empties once the message is stored: it is then the conversation's last one.
  await expect(pillIn(page)).toHaveCount(0);
  const message = sentMessage(page).locator('[data-slot="mention-label"]');
  await expect(message).toHaveText("Mira");
  await page.keyboard.type("@mira");
  await expect(menu(page).getByRole("option", { name: /Mira/ })).toBeVisible();
  await page.keyboard.press("Enter");

  // The entity is renamed: the stream says so, every pill reads the current name.
  mentions.rename("Mirabelle");
  const notice = await page.request.post("/api/v1/dev/events", {
    data: {
      type: "entity.updated",
      universe_id: await universeId(page),
      data: { entity_id: MIRA },
    },
  });
  expect(notice.status()).toBe(202);
  await expect(pillIn(page).locator('[data-slot="mention-label"]')).toHaveText("Mirabelle");
  await expect(message).toHaveText("Mirabelle");
  // The stored mention keeps the id; only the label shown follows the name.
  await expect(pillIn(page)).toHaveAttribute("data-entity-id", MIRA);
  // A refetch the notice started may still be in flight in the patched route.
  await page.unrouteAll({ behavior: "ignoreErrors" });
});

test("the picker follows the arrows, closes with Escape and says when nothing matches", async ({
  page,
}) => {
  await routeMentions(page);
  await page.goto("/u/moon-laundromat/library");
  await editor(page).click();
  await page.keyboard.type("@");
  const options = menu(page).getByRole("option");
  await expect(options).toHaveText([/Gus/, /Mira/, /Moon Laundromat/, /red sock/]);
  await page.keyboard.press("ArrowDown");
  await expect(options.nth(1)).toHaveAttribute("aria-selected", "true");
  await expect(editor(page)).toHaveAttribute(
    "aria-activedescendant",
    (await options.nth(1).getAttribute("id"))!,
  );
  await page.keyboard.press("Escape");
  await expect(menu(page)).toBeHidden();
  // "@Name" typed without choosing stays text: no pill, no mention.
  await expect(pillIn(page)).toHaveCount(0);
  await page.keyboard.type(" puis @zzz");
  await expect(menu(page)).toContainText("Aucune entité pour « zzz ».");
});

test("the palette mentions with @ and opens an entity without", async ({ page }) => {
  await routeMentions(page);
  await page.goto("/u/moon-laundromat/library");
  await page.getByRole("button", { name: "Replier le panneau Claude" }).click();

  await page.keyboard.press("ControlOrMeta+k");
  const palette = page.getByRole("dialog", { name: "Palette de commandes" });
  await palette.getByRole("combobox", { name: "Commande" }).fill("@mi");
  const entity = palette.getByTestId("palette-entity");
  await expect(entity).toHaveText([/Mira/]);
  await page.keyboard.press("Enter");
  await expect(palette).toBeHidden();
  await expect(page.getByTestId("chat-panel")).toHaveAttribute("data-open", "true");
  await expect(pillIn(page)).toHaveAttribute("data-entity-id", MIRA);

  await page.keyboard.press("Escape");
  await page.keyboard.press("ControlOrMeta+k");
  await palette.getByRole("combobox", { name: "Commande" }).fill("laund");
  await expect(palette.getByTestId("palette-entity")).toHaveText([/Moon Laundromat/]);
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/u\/moon-laundromat\/library\/laundromat$/);
});

test("the open picker has no serious accessibility violation", async ({ page }) => {
  await routeMentions(page);
  await page.goto("/u/moon-laundromat/library");
  await editor(page).click();
  await page.keyboard.type("@m");
  await expect(menu(page).getByRole("option")).toHaveCount(2);
  const results = await new AxeBuilder({ page })
    .include('[data-testid="mention-menu"]')
    .include('[data-testid="chat-panel"]')
    .analyze();
  const serious = results.violations.filter((v) => ["serious", "critical"].includes(v.impact!));
  expect(serious.map((v) => `${v.id}: ${v.nodes.map((n) => n.target).join(", ")}`)).toEqual([]);
});
