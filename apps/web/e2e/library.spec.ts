import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
import { centreColour, routeSolidImages } from "./fixtures";
import { login } from "./helpers";

// Library v1 (docs/plan.md 17.5, S8 and S9; U1-07) on the seeded Moon Laundromat universe:
// Mira and Gus (characters), the laundromat (location), the red sock (prop), all canonical.

const MIRA_IMAGE = "b1111111-1111-4111-8111-111111111111";
const LIBRARY = "/u/moon-laundromat/library";

/** The demo's entities: other specs leave drafts in this universe, which the library shows. */
const DEMO = ["mira", "gus", "laundromat", "red-sock"];

const cards = (page: Page) => page.getByTestId("entity-card");
const card = (page: Page, name: string) => cards(page).filter({ hasText: name });

/**
 * Patches the real `GET /universes/{id}/entities` answer: Mira gets a main image and the tag
 * "raincoat" (the e2e database has no stored media); a `tag` filter keeps the tagged cards.
 * Returns the URLs asked, to check what the screen sent.
 */
async function routeLibrary(page: Page): Promise<URL[]> {
  const asked: URL[] = [];
  await page.route(/\/api\/v1\/universes\/[^/]+\/entities(\?|$)/, async (route) => {
    if (route.request().method() !== "GET") return route.fallback();
    const url = new URL(route.request().url());
    asked.push(new URL(url));
    const tags = url.searchParams.getAll("tag");
    url.searchParams.delete("tag");
    const response = await route.fetch({ url: url.toString() });
    const body = await response.json();
    type Card = { slug: string; tags: string[] };
    // Gus has none: an episode made by another spec may have given him one.
    const none = {
      thumbnail_asset_id: null,
      image_asset_id: null,
      references: 0,
      anchors: 0,
      candidates: 0,
    };
    const items = body.items.map((e: Card) =>
      e.slug === "mira"
        ? {
            ...e,
            thumbnail_asset_id: MIRA_IMAGE,
            thumbnail_width: 768,
            thumbnail_height: 1024,
            tags: ["raincoat", "curly hair", "sock hunter"],
            references: 3,
            anchors: 1,
          }
        : { ...e, ...(e.slug === "gus" ? none : {}) },
    );
    const kept = items.filter(
      (e: Card) => DEMO.includes(e.slug) && tags.every((t) => e.tags.includes(t)),
    );
    return route.fulfill({
      json: {
        ...body,
        items: kept,
        facets: {
          ...body.facets,
          kinds: { character: 2, location: 1, prop: 1 },
          tags: [{ tag: "raincoat", count: 1 }],
        },
      },
    });
  });
  return asked;
}

// An answer still being patched when a test ends is nobody's failure.
test.afterEach(({ page }) => page.unrouteAll({ behavior: "ignoreErrors" }));

test.beforeEach(async ({ page }) => {
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
  await routeSolidImages(page, { [MIRA_IMAGE]: { colour: "#e0a020", width: 768, height: 1024 } });
});

test("Mira and Gus are cards with the Canon badge, Mira with her image", async ({ page }) => {
  await routeLibrary(page);
  await page.goto(LIBRARY);
  await expect(cards(page)).toHaveCount(4);
  for (const name of ["Mira", "Gus"]) {
    const badge = card(page, name).locator('[data-slot="lifecycle-badge"]');
    await expect(badge).toHaveText("Canon");
    await expect(badge).toHaveAttribute("data-lifecycle", "canonical");
  }
  // Mira's image is the one served for her asset, drawn whole at its 3:4 ratio.
  const image = card(page, "Mira").getByTestId("entity-card-image");
  await expect(image).toHaveAttribute("src", `/api/v1/assets/${MIRA_IMAGE}/content`);
  expect(await centreColour(image)).toBe("#e0a020");
  const box = (await image.boundingBox())!;
  expect(box.width / box.height).toBeCloseTo(768 / 1024, 2);
  await expect(card(page, "Mira")).toContainText("Personnage · 3 réf. · 1 officielle");
  await expect(card(page, "Mira").locator('[data-slot="tag-chip"]')).toHaveText([
    "raincoat",
    "curly hair",
  ]);
  await expect(card(page, "Mira")).toContainText("+1");
  // Gus has no reference yet: a placeholder, no image request.
  await expect(card(page, "Gus").getByTestId("entity-card-image")).toHaveCount(0);
  await expect(card(page, "Gus")).toContainText("Aucune référence");
});

test("kind tabs, search, lifecycle and tags filter the cards and stay in the URL", async ({
  page,
}) => {
  const asked = await routeLibrary(page);
  await page.goto(LIBRARY);
  await expect(cards(page)).toHaveCount(4);
  const kind = (value: string) =>
    page.locator(`[data-testid="kind-filter"][data-value="${value}"]`);
  await expect(kind("all")).toHaveText(/^Tout\s*4$/);
  await expect(kind("character")).toHaveText(/^Personnages\s*2$/);

  await kind("location").click();
  await expect(page).toHaveURL(/\?kind=location$/);
  await expect(cards(page)).toHaveText([/Moon Laundromat/]);
  await expect(kind("location")).toHaveAttribute("aria-pressed", "true");
  await kind("all").click();
  await expect(cards(page)).toHaveCount(4);

  await page.getByLabel("Rechercher une entité").fill("mir");
  await expect(page).toHaveURL(/\?q=mir$/);
  await expect(cards(page)).toHaveText([/Mira/]);
  expect(asked.at(-1)!.searchParams.get("q")).toBe("mir");
  // The URL keeps the filters across a reload.
  await page.reload();
  await expect(page.getByLabel("Rechercher une entité")).toHaveValue("mir");
  await expect(cards(page)).toHaveText([/Mira/]);
  await page.getByRole("button", { name: "Effacer les filtres" }).click();
  await expect(page).toHaveURL(/\/library$/);
  await expect(cards(page)).toHaveCount(4);

  // « En cours » leaves nothing: the demo's entities are all in the canon.
  const view = (id: string) => page.locator(`[data-testid="lifecycle-filter"][data-value="${id}"]`);
  await expect(view("all")).toHaveAttribute("aria-pressed", "true");
  await view("canon").click();
  await expect(page).toHaveURL(/lifecycle=approved&lifecycle=canonical$/);
  await expect(cards(page)).toHaveCount(4);
  await view("progress").click();
  await expect(page).toHaveURL(/lifecycle=draft&lifecycle=candidate$/);
  await expect(page.getByTestId("library-empty")).toContainText("Rien ne correspond.");
  await page
    .getByTestId("library-empty")
    .getByRole("button", { name: "Effacer les filtres" })
    .click();
  await expect(cards(page)).toHaveCount(4);

  await page.getByTestId("tag-filter-trigger").click();
  await page.getByTestId("tag-option").filter({ hasText: "raincoat" }).click();
  await expect(page).toHaveURL(/\?tag=raincoat$/);
  await expect(cards(page)).toHaveText([/Mira/]);
  expect(asked.at(-1)!.searchParams.getAll("tag")).toEqual(["raincoat"]);
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Retirer le tag raincoat" }).click();
  await expect(cards(page)).toHaveCount(4);
});

test("a card opens the entity sheet, whose tabs are in the URL", async ({ page }) => {
  await routeLibrary(page);
  await page.goto(LIBRARY);
  await card(page, "Mira").click();
  await expect(page).toHaveURL(/\/library\/mira$/);
  const header = page.getByTestId("entity-sheet-header");
  await expect(header.getByRole("heading", { name: "Mira" })).toBeVisible();
  await expect(header.locator('[data-slot="lifecycle-badge"]')).toHaveText("Canon");
  expect(await centreColour(header.getByTestId("entity-sheet-image"))).toBe("#e0a020");
  await expect(page.getByRole("tab", { name: "Identité" })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await expect(page.getByRole("table", { name: "Attributs de base" })).toBeVisible();

  // Arrow keys move between tabs; the URL follows, and a link opens the same tab.
  await page.getByRole("tab", { name: "Identité" }).focus();
  await page.keyboard.press("ArrowRight");
  await expect(page).toHaveURL(/\/library\/mira\?tab=references$/);
  await page.goto(`${LIBRARY}/mira?tab=history`);
  await expect(page.getByRole("tab", { name: "Historique" })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await expect(page.getByTestId("entity-history")).toContainText("Condition ajoutée : bandage");

  // Mention her to Claude from the sheet.
  await page.getByRole("button", { name: "Mentionner à Claude" }).click();
  const editor = page.getByRole("textbox", { name: "Message à Claude" });
  await expect(editor.locator('[data-slot="mention-pill"]')).toHaveText(/Mira/);
});

test("library and sheet have no serious accessibility violation", async ({ page }) => {
  await routeLibrary(page);
  for (const path of [LIBRARY, `${LIBRARY}/mira`, `${LIBRARY}/mira?tab=state`]) {
    await page.goto(path);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await expect(page.locator('[aria-busy="true"]')).toHaveCount(0);
    const results = await new AxeBuilder({ page }).analyze();
    const serious = results.violations.filter((v) =>
      ["serious", "critical"].includes(v.impact ?? ""),
    );
    expect(serious, `${path}: ${JSON.stringify(serious, null, 2)}`).toEqual([]);
  }
});
