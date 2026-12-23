import { expect, test, type Page } from "@playwright/test";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
import { castUniverse, episodeAt, get } from "./episodes";
import { login } from "./helpers";
import { draw, fetchBytes, sha256Hex } from "./media";

// M7-02: what a person sees wrong in a clip, noted at its moment and its place, is a defect like
// the studio's: its repairs follow at once, each with its price, and the person judges the result.

interface Take {
  id: string;
  status: string;
  parent_take_id: string | null;
  instruction: string | null;
  clip: { id: string; sha256: string } | null;
  defects: {
    id: string;
    origin: string;
    status: string;
    description: string;
    start_s: number;
    end_s: number;
  }[];
}
interface Clip {
  unit: { key: string };
  takes: Take[];
}
const clipsOf = async (page: Page, episode: string) =>
  (await get<{ clips: Clip[] }>(page, `/episodes/${episode}/clips`)).clips;

test("a note on a zone and a moment is a defect, repaired, then kept", async ({ page }, info) => {
  test.setTimeout(240_000);
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
  const { id: universe, slug } = await castUniverse(page, "notes");
  const episode = await episodeAt(page, universe, "Zoé allume le phare", "takes");
  const shot = async (name: string) => {
    const file = info.outputPath(`${name}.png`);
    await page.screenshot({ path: file });
    await info.attach(name, { path: file, contentType: "image/png" });
  };

  // ----- in the queue: two images later, N opens the note at the moment the film shows
  await page.goto(`/inbox?tab=takes&universe=${slug}`);
  const item = page.getByTestId("review-item");
  await expect(item).toBeVisible({ timeout: 30_000 });
  const id = await item.getAttribute("data-item-id");
  const { unit } = (await clipsOf(page, episode)).find((c) => c.takes[0]!.id === id)!;
  const takes = async () =>
    (await clipsOf(page, episode)).find((c) => c.unit.key === unit.key)!.takes;
  const [first] = await takes();
  const film = page.getByTestId("review-film");
  await expect
    .poll(() => film.evaluate((v: HTMLVideoElement) => v.readyState), { timeout: 15_000 })
    .toBeGreaterThanOrEqual(2);
  await film.evaluate((v: HTMLVideoElement) => {
    v.pause();
    v.currentTime = 1.5;
  });
  await page.keyboard.press("n");
  const viewer = page.getByTestId("viewer");
  const panel = viewer.getByTestId("note-panel");
  await expect(panel).toBeVisible();
  await expect(panel.getByTestId("note-moment")).toContainText("0:01,5");
  await expect
    .poll(() => viewer.locator("video").evaluate((v: HTMLVideoElement) => v.currentTime))
    .toBeCloseTo(1.5, 1);
  await expect(panel.getByTestId("save-note")).toBeDisabled();
  await draw(page, viewer.getByTestId("zone-layer"), [
    [0.25, 0.5],
    [0.75, 0.8],
  ]);
  const words = "Zoé tient la lampe de la main droite.";
  await panel.getByRole("textbox", { name: "Ce que l’on doit voir" }).fill(words);
  await shot("note");
  await panel.getByTestId("save-note").click();

  // ----- saved: the ways to repair it, with their price, right there
  await expect(panel.getByTestId("noted")).toContainText(words);
  await expect(panel.getByTestId("repair-way").first()).toBeVisible({ timeout: 15_000 });
  await shot("reparations");
  const noted = (await takes())[0]!.defects.at(-1)!;
  expect(noted).toMatchObject({ origin: "human", status: "open", description: words });
  expect(noted.start_s).toBeLessThanOrEqual(1.5);
  expect(noted.end_s).toBeGreaterThan(1.5);
  await panel.getByTestId("repair").click();
  await expect(viewer).toBeHidden();

  // ----- another take, made for that note; the first one is untouched
  await expect
    .poll(async () => (await takes()).map((t) => t.status), { timeout: 60_000 })
    .toEqual(["needs_review", "needs_review"]);
  const [repaired, before] = await takes();
  expect(repaired!.parent_take_id).toBe(first!.id);
  expect(before!.clip!.sha256).toBe(first!.clip!.sha256);
  await page.locator(`[data-testid="inbox-item"][data-item-id="${repaired!.id}"]`).click();
  await expect(item).toHaveAttribute("data-item-id", repaired!.id);
  await expect(page.getByTestId("repair-story")).toContainText(words);
  const src = (await page.getByTestId("review-film").getAttribute("src"))!;
  expect(sha256Hex(await fetchBytes(page, src))).toBe(repaired!.clip!.sha256);
  await shot("a-juger");
  await page.keyboard.press("a");
  await expect(page.getByTestId("review-said")).toContainText("prise gardée");
  const settled = await takes();
  expect(settled[0]!.status).toBe("accepted");
  expect(settled[1]!.defects.at(-1)!.status).toBe("fixed");

  // ----- in the episode: a note taken back no longer counts
  await page.goto(`/e/${episode}?tab=clips`);
  const clip = page.locator(`[data-testid="clip"][data-unit="${unit.key}"]`);
  await clip.getByTestId("note-open").click();
  await viewer.getByRole("textbox", { name: "Ce que l’on doit voir" }).fill("Plus lent.");
  await viewer.getByTestId("save-note").click();
  await expect(viewer.getByTestId("noted")).toContainText("Plus lent.");
  await page.keyboard.press("Escape");
  await expect(async () => {
    await page.keyboard.press("Escape");
    await expect(viewer).toHaveCount(0, { timeout: 1_000 });
  }).toPass({ timeout: 15_000 });
  await expect(clip.getByTestId("take-verdict")).toHaveText("Un défaut à réparer");
  await expect(clip.getByTestId("defect")).toContainText("Votre note");
  await clip.getByRole("button", { name: "Retirer cette note" }).click();
  await expect(clip.getByTestId("take-verdict")).toHaveText("Vérifié : rien à signaler");
  await expect(clip.getByTestId("clip-state")).toHaveText("Choisi");
});
