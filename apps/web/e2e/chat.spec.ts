import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Locator, type Page } from "@playwright/test";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
import { login } from "./helpers";
import { fetchBytes, pixels } from "./media";

// Claude's panel v1 (docs/plan.md 14 and 17.3; L1-12) in a Lab exploration, with the real API,
// the Lab worker and object storage (scripts/e2e_api.py). Claude answers from the FakeLLM's
// `chat.lab` purpose: it compares every image it is sent, and proposes the number of variants
// asked of the first entity mentioned. Nothing it proposes leaves before « Lancer ».

const editor = (page: Page) => page.getByRole("textbox", { name: "Message à Claude" });
const answers = (page: Page) =>
  page.locator('[data-testid="claude-message"][data-role="assistant"]');
const groups = (page: Page) => page.getByTestId("generation-group");

async function generationCount(page: Page, explorationId: string): Promise<number> {
  const response = await page.request.get(
    `/api/v1/generations?exploration_id=${explorationId}&limit=50`,
  );
  expect(response.ok()).toBe(true);
  return ((await response.json()) as { items: unknown[] }).items.length;
}

/** Centre colour of the image an `<img>` shows, from the bytes behind its `src`. */
async function shownColour(page: Page, img: Locator) {
  const src = await img.getAttribute("src");
  const { colours } = await pixels(page, await fetchBytes(page, src!), "centre");
  return colours[0]!;
}

/** Writes a message, `@mir` + Entrée inserting Mira's pill, and sends it. */
async function ask(page: Page, text: string) {
  await editor(page).click();
  const [before, after] = text.split("@Mira");
  await page.keyboard.type(before!);
  if (after !== undefined) {
    await page.keyboard.type("@mir");
    await expect(
      page.getByTestId("mention-menu").getByRole("option", { name: /Mira/ }),
    ).toBeVisible();
    await page.keyboard.press("Enter");
    await page.keyboard.type(after);
  }
  const sent = page.waitForRequest(
    (r) => r.method() === "POST" && r.url().endsWith("/api/v1/chat"),
  );
  const count = await answers(page).count();
  await page.keyboard.press("ControlOrMeta+Enter");
  const body = (await sent).postDataJSON() as { mode: string; selection: unknown[] };
  await expect(answers(page)).toHaveCount(count + 1, { timeout: 20_000 });
  // Pinned by position: later answers must not move it.
  return { body, answer: answers(page).nth(count) };
}

test.beforeEach(async ({ page }) => {
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
});

test("two outputs compared, each cited; three variants priced, launched only by a click", async ({
  page,
}) => {
  test.setTimeout(150_000);

  // An exploration with four images.
  await page.goto("/u/moon-laundromat/lab");
  await page.getByTestId("lab-new").click();
  await page.getByRole("menuitem", { name: "Exploration libre" }).click();
  await expect(page).toHaveURL(/\/u\/moon-laundromat\/lab\/[0-9a-f-]{36}$/);
  const explorationId = page.url().split("/").at(-1)!;
  await page.getByRole("textbox", { name: "Prompt" }).click();
  await page.keyboard.type("Une laverie la nuit, néons");
  await page.getByTestId("launch").click();
  const outputs = groups(page).first().getByTestId("output-card");
  await expect(outputs).toHaveCount(4, { timeout: 60_000 });

  // Click the first image, Ctrl-click the third: both are Claude's context.
  await outputs.nth(0).getByRole("button").first().click();
  await outputs
    .nth(2)
    .getByRole("button")
    .first()
    .click({ modifiers: ["ControlOrMeta"] });
  await expect(outputs.nth(0)).toHaveAttribute("data-picked", "true");
  await expect(outputs.nth(1)).toHaveAttribute("data-picked", "false");
  await expect(outputs.nth(2)).toHaveAttribute("data-picked", "true");
  const context = page.getByTestId("claude-context");
  await expect(context).toHaveAttribute("data-count", "2");
  await expect(context).toContainText("2 images");
  const picked = [
    {
      id: (await outputs.nth(0).getAttribute("data-output-id"))!,
      assetId: (await outputs.nth(0).getAttribute("data-asset-id"))!,
    },
    {
      id: (await outputs.nth(2).getAttribute("data-output-id"))!,
      assetId: (await outputs.nth(2).getAttribute("data-asset-id"))!,
    },
  ];
  await expect(context.getByTestId("context-thumb")).toHaveCount(2);
  await expect(page.getByTestId("claude-cost")).not.toContainText("…");

  // « Compare ces deux images »: the answer cites both, the card shows both.
  const compared = await ask(page, "Compare ces deux images");
  expect(compared.body.mode).toBe("copilot");
  expect(compared.body.selection).toEqual(picked.map((p) => ({ kind: "output", id: p.id })));
  const sent = page.locator('[data-testid="claude-message"][data-role="user"]').last();
  await expect(sent).toContainText("Vous · 2 en contexte");
  const answer = compared.answer;
  await expect(answer.getByTestId("claude-answer")).toContainText(/l’image 1\b/i);
  await expect(answer.getByTestId("claude-answer")).toContainText(/l’image 2\b/i);
  const card = answer.getByTestId("chat-card");
  await expect(card).toHaveAttribute("data-kind", "comparison");
  const items = card.getByTestId("compared-image");
  await expect(items).toHaveCount(2);
  for (const [n, p] of picked.entries()) {
    await expect(items.nth(n)).toHaveAttribute("data-asset-id", p.assetId);
    await expect(items.nth(n)).toHaveAttribute("data-item-id", p.id);
    // The thumbnail is the output's own image: the same colour as in the gallery.
    const thumb = items.nth(n).getByRole("img", { name: `Image ${n + 1}` });
    await expect(thumb).toBeVisible();
    const gallery = outputs
      .nth(n === 0 ? 0 : 2)
      .locator("img")
      .first();
    expect(await shownColour(page, thumb)).toEqual(await shownColour(page, gallery));
  }
  await expect(items.nth(0)).toHaveAttribute("data-preferred", "true");
  await expect(answer.locator('[data-slot="cost-chip"]').first()).toBeVisible();

  // « Propose 3 variantes de @Mira »: a card of three prompts and a cost, nothing launched.
  await page.getByRole("button", { name: "Vider la sélection" }).click();
  const proposed = await ask(page, "Propose 3 variantes de @Mira");
  const proposal = proposed.answer.getByTestId("chat-card");
  await expect(proposal).toHaveAttribute("data-kind", "generation");
  await expect(proposal).toHaveAttribute("data-launched", "false");
  const variants = proposal.getByTestId("card-variant");
  await expect(variants).toHaveCount(3);
  for (const variant of await variants.all()) {
    await expect(variant).toHaveAttribute("data-launchable", "true");
    await expect(variant.locator('[data-slot="mention-pill"]')).toHaveText(/Mira/);
    // Mira's approved images go with every prompt, as the composer would send them.
    await expect(
      variant.getByRole("list", { name: "Références" }).getByRole("listitem"),
    ).toHaveCount(3);
  }
  await expect(proposal.getByTestId("card-launch-cost")).toContainText("$");
  expect(await generationCount(page, explorationId)).toBe(1);
  await expect(groups(page)).toHaveCount(1);

  // In Director too, a proposal waits for the click. « Auto » conducts a guided journey (L2-09):
  // it is not offered here.
  const modes = page.getByTestId("mode-switcher").getByRole("radio");
  await expect(modes).toHaveText(["Director", "Copilot"]);
  await modes.filter({ hasText: "Director" }).click();
  await expect(modes.filter({ hasText: "Director" })).toHaveAttribute("aria-checked", "true");
  const other = await ask(page, "Propose 2 variantes de @Mira");
  expect(other.body.mode).toBe("director");
  await expect(other.answer.getByTestId("card-variant")).toHaveCount(2);
  await expect(other.answer.getByTestId("chat-card")).toHaveAttribute("data-launched", "false");
  expect(await generationCount(page, explorationId)).toBe(1);

  // « Lancer » on the three variants: three generations, live in the gallery.
  await proposal.getByTestId("card-launch").click();
  const confirm = proposal.getByTestId("card-launch-confirm");
  if (await confirm.isVisible()) await confirm.getByRole("button", { name: "Confirmer" }).click();
  await expect(proposal).toHaveAttribute("data-launched", "true", { timeout: 20_000 });
  await expect(proposal.getByTestId("card-launched")).toHaveText("3 générations lancées");
  await expect(groups(page)).toHaveCount(4, { timeout: 30_000 });
  const launched = await variants.evaluateAll((nodes) => nodes.map((n) => n.dataset.generationId!));
  expect(new Set(launched).size).toBe(3);
  for (const id of launched) {
    const group = page.locator(`[data-testid="generation-group"][data-generation-id="${id}"]`);
    await expect(group.getByTestId("output-card")).toHaveCount(1, { timeout: 60_000 });
    await expect(group).toHaveAttribute("data-status", "completed");
  }
  expect(await generationCount(page, explorationId)).toBe(4);

  // The conversation is the exploration's: it is still there after a reload.
  await page.reload();
  await expect(answers(page)).toHaveCount(3);
  await expect(answers(page).nth(1).getByTestId("chat-card")).toHaveAttribute(
    "data-launched",
    "true",
  );

  const results = await new AxeBuilder({ page }).include('[data-testid="chat-panel"]').analyze();
  const serious = results.violations.filter((v) => ["serious", "critical"].includes(v.impact!));
  expect(serious.map((v) => ({ id: v.id, nodes: v.nodes.map((n) => n.target.join(" ")) }))).toEqual(
    [],
  );
});
