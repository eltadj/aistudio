import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";
import type { components } from "@studio/ts-types/api";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
import { get, post } from "./episodes";
import { login } from "./helpers";
import { fetchBytes } from "./media";

// D-07: a published episode sent to the creator's accounts, on played networks. The episode is
// made at once (`POST /dev/published-episodes`); everything after it is done on screen.

type Sheet = components["schemas"]["EpisodeDistributionOut"];

async function published(page: Page, title: string): Promise<string> {
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
  const { episode_id } = await post<{ episode_id: string }>(page, "/dev/published-episodes", {
    title,
  });
  return episode_id;
}
const card = (page: Page, network: string) =>
  page.locator(`[data-testid="publication"][data-network="${network}"]`);
const bar = (page: Page) => page.getByTestId("next-bar");
const state = (page: Page, network: string) => card(page, network).getByTestId("publication-state");

/** The cards of the five accounts, prepared from the tab. */
async function prepared(page: Page, episode: string) {
  await page.goto(`/e/${episode}?tab=distribution`);
  await page.getByTestId("prepare-cards").click();
  await expect(page.getByTestId("publication")).toHaveCount(5);
}

test("a published episode goes to several accounts, after one confirmation", async ({
  page,
}, info) => {
  test.setTimeout(120_000);
  const episode = await published(page, "Le phare s’éteint");
  await page.goto(`/e/${episode}?tab=distribution`);
  await expect(page.getByTestId("played")).toBeVisible();
  await expect(bar(page)).toContainText("L’épisode peut partir sur 5 comptes");
  await page.getByTestId("prepare-cards").click();
  await expect(page.getByTestId("publication")).toHaveCount(5);

  // Nothing has left: YouTube asks a question only a person answers.
  await expect(bar(page)).toContainText("4 envois prêts sur 5");
  await expect(state(page, "youtube")).toHaveText("À compléter");
  await expect(card(page, "youtube").getByTestId("publication-ai")).toBeChecked();
  const no = card(page, "youtube").getByRole("radio", { name: "Non" });
  await no.click();
  await expect(no).toBeChecked();
  await expect(state(page, "youtube")).toHaveText("Prêt à partir");
  await expect(bar(page)).toContainText("5 envois prêts");

  // Claude proposes the words of each network; the ones before can come back.
  const title = card(page, "youtube").getByTestId("publication-title");
  await expect(title).toHaveValue("Le phare s’éteint");
  await page.getByTestId("write-words").click();
  await expect(title).toHaveValue("Qui a éteint le phare ?");
  await expect(card(page, "youtube").getByTestId("publication-tags")).toHaveValue(
    "phare, animation",
  );
  await page.getByTestId("former-words").click();
  await expect(title).toHaveValue("Le phare s’éteint");

  // A text too long for its network is said at its place, and holds this card alone.
  const words = card(page, "x").getByTestId("publication-text");
  await words.fill("La mer monte. ".repeat(25));
  await words.blur();
  await expect(card(page, "x").getByTestId("refusal")).toContainText("280");
  await expect(bar(page)).toContainText("4 envois prêts sur 5");
  await words.fill("Qui a éteint le phare ?");
  await words.blur();
  await expect(state(page, "x")).toHaveText("Prêt à partir");

  // Its thumbnail is an image of the very video that leaves.
  const instagram = card(page, "instagram");
  await instagram.getByTestId("choose-thumbnail").click();
  await page.getByRole("slider", { name: /Moment de la vidéo/ }).fill("2");
  await page.getByTestId("take-thumbnail").click();
  await expect(instagram.getByTestId("thumbnail")).toContainText("choisie par vous");
  const image = instagram.getByTestId("thumbnail").locator("img");
  const frame = await fetchBytes(page, (await image.getAttribute("src"))!);
  expect(frame.length).toBeGreaterThan(500);

  // Facebook leaves tomorrow, the others at once.
  const facebook = card(page, "facebook");
  await facebook.getByRole("radio", { name: "Programmer" }).click();
  const tomorrow = new Date(Date.now() + 24 * 3_600_000).toISOString().slice(0, 11) + "18:30";
  await facebook.getByTestId("due-at").fill(tomorrow);
  await facebook.getByTestId("due-at").blur();
  await card(page, "youtube").getByTestId("publication-visibility").selectOption("private");
  const axe = await new AxeBuilder({ page }).include('[data-testid="distribution"]').analyze();
  expect(axe.violations).toEqual([]);

  // The one confirmation shows exactly what leaves; TikTok is left out of it.
  await page.getByTestId("review-send").click();
  const dialog = page.getByTestId("send-dialog");
  await expect(dialog.getByTestId("send-line")).toHaveCount(5);
  const line = (network: string) =>
    dialog.locator(`[data-testid="send-line"][data-network="${network}"]`);
  for (const said of ["Studio Démo", "Le phare s’éteint", "Privée", "Dès que vous confirmez"])
    await expect(line("youtube")).toContainText(said);
  await expect(line("youtube")).toContainText("pas conçue pour les enfants");
  await expect(line("facebook")).toContainText("à 18:30");
  await expect(line("x")).toContainText("Qui a éteint le phare ?");
  await line("tiktok").getByRole("checkbox").uncheck();
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
  await info.attach("confirmation", { body: await page.screenshot(), contentType: "image/png" });
  await dialog.getByRole("button", { name: "Diffuser sur 4 comptes" }).click();
  await expect(dialog).toBeHidden();

  // Each one is followed on its own.
  for (const network of ["youtube", "instagram", "x"]) {
    await expect(state(page, network)).toHaveText("En ligne", { timeout: 60_000 });
    await expect(card(page, network).getByTestId("publication-link")).toHaveAttribute(
      "href",
      new RegExp(`^https://${network}\\.example/`),
    );
  }
  await expect(state(page, "facebook")).toHaveText("Programmé");
  await expect(state(page, "tiktok")).toHaveText("Prêt à partir");
  await expect(card(page, "youtube").getByTestId("publication-title")).toHaveCount(0);
  await info.attach("suivi", {
    body: await page.screenshot({ fullPage: true }),
    contentType: "image/png",
  });

  // What has not left yet is taken back, and changed again.
  await facebook.getByTestId("cancel-publication").click();
  await expect(state(page, "facebook")).toHaveText("Prêt à partir");
  await expect(facebook.getByTestId("due-at")).toHaveValue(tomorrow);

  // What was sent is what was shown, and it is said in the history.
  const { cards } = await get<Sheet>(page, `/episodes/${episode}/distribution`);
  const youtube = cards.find((c) => c.network === "youtube")!;
  expect([youtube.state, youtube.visibility, youtube.made_for_kids]).toEqual([
    "published",
    "private",
    false,
  ]);
  await card(page, "youtube").getByText("Historique et détails techniques").click();
  const history = card(page, "youtube").getByTestId("publication-history");
  await expect(history).toContainText("Diffusion confirmée");
  await expect(history).toContainText("En ligne");
});

test("a refused post is sent again alone; a lost one waits for a person", async ({ page }) => {
  test.setTimeout(120_000);
  const episode = await published(page, "Le phare refuse");
  await prepared(page, episode);
  for (const [network, mark] of [
    ["x", "[refus]"],
    ["tiktok", "[perdu]"],
  ] as const) {
    const words = card(page, network).getByTestId("publication-text");
    await words.fill(`Le phare ${mark}`);
    await words.blur();
  }
  for (const network of ["instagram", "youtube", "facebook"]) {
    await card(page, network).getByRole("button", { name: "Ne pas diffuser ici" }).click();
    await expect(card(page, network)).toHaveCount(0);
  }
  await page.getByTestId("review-send").click();
  await page.getByTestId("confirm-send").click();

  await expect(state(page, "x")).toHaveText("Pas parti", { timeout: 60_000 });
  const problem = card(page, "x").getByTestId("publication-problem");
  await expect(problem).toContainText("X a refusé la publication");
  await expect(problem).not.toContainText("could not be processed"); // folded, as it was said
  await card(page, "x").getByText("Historique et détails techniques").click();
  await expect(card(page, "x").getByTestId("publication-said")).toContainText(
    "The video could not be processed",
  );
  await card(page, "x").getByTestId("retry-publication").click();
  await expect(state(page, "x")).toHaveText("En ligne", { timeout: 60_000 });

  // Nobody knows whether TikTok has it: « À valider » asks, nothing is sent twice.
  await expect(state(page, "tiktok")).toHaveText("À vérifier", { timeout: 60_000 });
  await expect(bar(page)).toContainText("1 envoi vous attend");
  await page.goto("/inbox?tab=publications");
  const asked = page.getByTestId("review-item").filter({ hasText: "TikTok" });
  await expect(asked).toContainText("Le studio ne sait pas si c’est en ligne");
  const axe = await new AxeBuilder({ page }).include('[data-testid="review-item"]').analyze();
  expect(axe.violations).toEqual([]);
  await asked.getByRole("button", { name: "Ce n’y est pas, renvoyer" }).click();
  await expect(page.getByText("TikTok : le studio renvoie la vidéo").first()).toBeVisible();
  await page.goto(`/e/${episode}?tab=distribution`);
  await expect(state(page, "tiktok")).toHaveText("En ligne", { timeout: 60_000 });
  await expect(bar(page)).toContainText("Diffusé sur TikTok et X");
  await expect(page.getByTestId("episode-another")).toBeVisible();
});

test("the horizontal version is made once, then goes to YouTube as a video", async ({ page }) => {
  test.setTimeout(120_000);
  const episode = await published(page, "Le phare en large");
  await prepared(page, episode);
  await page.getByTestId("make-wide").click();
  await expect(page.getByTestId("make-wide")).toHaveText("Version 16:9 en préparation");
  await expect(page.getByTestId("make-wide")).toHaveCount(0, { timeout: 90_000 });
  await page.getByTestId("add-destination").click();
  await page.getByLabel("Compte", { exact: true }).selectOption({ label: "YouTube, Studio Démo" });
  await page.getByLabel("Vidéo", { exact: true }).selectOption("wide");
  await page.getByTestId("add-card").click();
  await expect(card(page, "youtube")).toHaveCount(2);
  const { cards } = await get<Sheet>(page, `/episodes/${episode}/distribution`);
  const wide = cards.find((c) => c.file_key === "wide")!;
  expect([wide.format, wide.file.width, wide.file.height]).toEqual(["Vidéo", 1920, 1080]);
});
