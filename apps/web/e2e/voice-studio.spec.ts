import { expect, test, type Page } from "@playwright/test";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
import { chooseUniverse, login } from "./helpers";
import { fetchBytes, fingerprintFrequency, readWavTone } from "./media";

// The voice studio (S10, L2-07): ready voices say the same line and are compared by ear; two
// voices in a dialogue Claude wrote, read whole and in order, one line said again alone; the
// voice found is given to a character. Each sound is checked: the fakes speak 15 characters a
// second, at a frequency that is the voice and its line.

const PRICE = /\d+,\d{2}\s?\$/;
const LINE = "Personne ne disparaît ici, monsieur. On ressort juste un peu plus propre.";

async function api<T>(page: Page, method: "GET" | "POST", path: string, data?: object): Promise<T> {
  const response = await page.request.fetch(`/api/v1${path}`, {
    method,
    data,
    headers: { "Idempotency-Key": crypto.randomUUID() },
  });
  expect(response.ok(), `${method} ${path}: ${await response.text()}`).toBe(true);
  return (await response.json()) as T;
}

/** The sound shown is this voice saying this line. */
async function says(page: Page, assetId: string, voice: string, line: string) {
  const tone = readWavTone(await fetchBytes(page, `/api/v1/assets/${assetId}/content`));
  expect(Math.abs(tone.frequency - fingerprintFrequency(`${voice}: ${line}`, 0))).toBeLessThan(2);
  expect(tone.durationS).toBeCloseTo(line.length / 15, 1);
}

test("voices are compared, talk to each other in order, and one becomes a character's", async ({
  page,
}) => {
  test.setTimeout(120_000);
  await page.setViewportSize({ width: 1440, height: 900 });
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
  const name = `Voix ${Date.now()}`;
  const universe = await api<{ id: string; slug: string }>(page, "POST", "/universes", {
    name,
    slug: `voix-${Date.now()}`,
    style: { format: "9:16", episode_s: 45 },
  });
  await api(page, "POST", `/universes/${universe.id}/explorations`, {
    kind: "character",
    title: "Arthur Penn",
  });
  await page.reload();
  await chooseUniverse(page, name);

  // A voice exploration, from the Lab's « Nouveau »: the studio, no prompt and no gallery.
  await page.goto(`/u/${universe.slug}/lab`);
  await page.getByTestId("lab-new").click();
  await page.getByRole("menuitem", { name: "Voix" }).click();
  const studio = page.getByTestId("voice-step");
  await expect(studio).toBeVisible();
  await expect(page.getByTestId("composer")).toHaveCount(0);

  // ---------------------------------------------------------------- ready voices, compared
  await expect(studio.getByTestId("voice-option")).toHaveCount(22);
  await studio.getByRole("button", { name: "Homme", exact: true }).click();
  await expect(studio.getByTestId("voice-option")).toHaveCount(12);
  const launch = studio.getByTestId("speak-line");
  await expect(launch).toBeDisabled();
  await studio.getByTestId("voice-option").filter({ hasText: "George" }).click();
  await studio.getByTestId("voice-option").filter({ hasText: "Bill" }).click();
  await studio.getByTestId("voice-line").fill(LINE);
  await expect(studio.getByTestId("speak-line-cost")).toHaveText(PRICE);
  await expect(launch).toHaveText("Comparer ces voix");
  await launch.click();
  const takes = studio.getByTestId("voice-take");
  await expect(takes).toHaveCount(2, { timeout: 60_000 });
  for (const [i, voice] of ["George", "Bill"].entries()) {
    await expect(takes.nth(i)).toContainText(voice);
    await says(page, (await takes.nth(i).getAttribute("data-asset-id"))!, voice, LINE);
  }
  // One voice at a time: the second stops the first.
  const playing = (i: number) => takes.nth(i).getByTestId("audio-player");
  await takes.nth(0).getByTestId("audio-toggle").click();
  await expect(playing(0)).toHaveAttribute("data-playing", "true");
  await takes.nth(1).getByTestId("audio-toggle").click();
  await expect(playing(1)).toHaveAttribute("data-playing", "true");
  await expect(playing(0)).toHaveAttribute("data-playing", "false");
  await takes.nth(1).getByTestId("audio-toggle").click();

  // ---------------------------------------------------------------- a dialogue, in order
  await studio.getByTestId("voice-tab-dialogue").click();
  await studio.getByTestId("dialogue-first").selectOption({ label: "Aria · expressive, voilée" });
  await studio
    .getByTestId("dialogue-second")
    .selectOption({ label: "George · chaleureuse, conteur" });
  await expect(studio.getByTestId("write-dialogue-cost")).toHaveText(PRICE);
  await studio.getByTestId("write-dialogue").click();
  const drafts = studio.getByTestId("draft-line");
  await expect(drafts).toHaveCount(4);
  const texts: string[] = [];
  for (let i = 0; i < 4; i++) {
    texts.push(await drafts.nth(i).getByRole("textbox").inputValue());
    await expect(drafts.nth(i).getByRole("button").first()).toHaveText(i % 2 ? "George" : "Aria");
  }
  // Short, so the whole exchange is heard within the test.
  for (let i = 0; i < 4; i++) {
    texts[i] = texts[i]!.slice(0, 12 + i * 3).trim();
    await drafts.nth(i).getByRole("textbox").fill(texts[i]!);
  }
  await expect(studio.getByTestId("speak-dialogue-cost")).toHaveText(PRICE);
  await studio.getByTestId("speak-dialogue").click();
  const dialogue = studio.getByTestId("dialogue");
  const lines = dialogue.getByTestId("dialogue-line");
  await expect(lines).toHaveCount(4);
  const whole = dialogue.getByTestId("play-dialogue");
  await expect(whole).toBeEnabled({ timeout: 60_000 });
  for (let i = 0; i < 4; i++) {
    const assetId = (await lines.nth(i).getAttribute("data-asset-id"))!;
    await says(page, assetId, i % 2 ? "George" : "Aria", texts[i]!);
  }
  // What is read, and for how long: the lines one after the other, never two at once.
  await page.evaluate(() => {
    const read: { index: number; at: number }[] = [];
    (window as unknown as { read: typeof read }).read = read;
    new MutationObserver((changes) => {
      for (const c of changes) {
        const line = c.target as HTMLElement;
        if (line.dataset.reading === "true")
          read.push({ index: Number(line.dataset.index), at: performance.now() });
      }
    }).observe(document.querySelector('[data-testid="dialogue"]')!, {
      subtree: true,
      attributeFilter: ["data-reading"],
    });
  });
  await whole.click();
  await expect(whole).toHaveText("Arrêter");
  await expect(whole).toHaveText("Tout écouter", { timeout: 20_000 });
  const read = await page.evaluate(
    () => (window as unknown as { read: { index: number; at: number }[] }).read,
  );
  expect(read.map((r) => r.index)).toEqual([0, 1, 2, 3]);
  for (let i = 0; i < 3; i++) {
    const heard = (read[i + 1]!.at - read[i]!.at) / 1000;
    expect(heard).toBeGreaterThan((texts[i]!.length / 15) * 0.9);
  }

  // One line said again, by the same voice, at its place: the others do not move.
  const before = await lines.nth(0).getAttribute("data-asset-id");
  await lines.nth(1).getByTestId("redo-line").click();
  const again = lines.nth(1).getByRole("textbox", { name: "Nouvelle réplique 2" });
  await again.fill("Jamais, voyons.");
  await expect(lines.nth(1).getByTestId("redo-launch-cost")).toHaveText(PRICE);
  await lines.nth(1).getByTestId("redo-launch").click();
  await expect(lines.nth(1)).toContainText("Jamais, voyons.");
  await expect(whole).toBeEnabled({ timeout: 60_000 });
  await expect(lines).toHaveCount(4);
  await says(
    page,
    (await lines.nth(1).getAttribute("data-asset-id"))!,
    "George",
    "Jamais, voyons.",
  );
  expect(await lines.nth(0).getAttribute("data-asset-id")).toBe(before);

  // ---------------------------------------------------------------- the voice of someone
  await studio.getByTestId("voice-tab-ready").click();
  await takes.nth(1).getByTestId("choose-voice").click();
  const give = studio.getByTestId("give-voice");
  await expect(give).toContainText("pas encore de voix");
  const arthur = give.getByTestId("give-to").filter({ hasText: "Arthur Penn" });
  const slug = await arthur.getAttribute("data-slug"); // a draft's, provisional
  await arthur.click();
  await expect(give).toHaveCount(0);
  await expect(takes.nth(1).getByTestId("voice-is-chosen")).toBeVisible();

  // Their sheet has it, and says where to change it.
  await page.goto(`/u/${universe.slug}/library/${slug}?tab=voice`);
  const theirs = page.getByTestId("entity-voice");
  await expect(theirs).toContainText(LINE);
  await says(page, (await theirs.getAttribute("data-asset-id"))!, "Bill", LINE);
  await page.getByTestId("open-voice-studio").click();
  await expect(page).toHaveURL(/\/lab\/[0-9a-f-]+\?step=11/);
  await expect(page.getByTestId("voice-chosen")).toBeVisible();
  // A character's voice takes part in a dialogue under their name.
  await page.getByTestId("voice-tab-dialogue").click();
  await expect(page.getByTestId("dialogue-first").locator("option:checked")).toHaveText(
    "Arthur Penn",
  );
});
