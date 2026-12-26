import { type Page, expect, test } from "@playwright/test";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
import { castUniverse, episodeAt, get, post } from "./episodes";
import { login } from "./helpers";

// ST-44: who wears what is settled before anything is drawn. Clothes no approved image shows stop
// the episode until a person answers; the sheet is read and corrected in place, for free.

test("clothes without an image stop the storyboard until somebody answers", async ({
  page,
}, info) => {
  test.setTimeout(180_000);
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
  const { id: universe } = await castUniverse(page, "suite");
  const id = await episodeAt(
    page,
    universe,
    "Zoé se lève en chemise de nuit et trouve une lettre",
    "script_gate",
  );
  await post(page, `/episodes/${id}/gates/script`, { decision: "approve", confirm_usd: 50 });

  await page.goto(`/e/${id}?tab=storyboard`);
  const note = page.getByTestId("continuity-note").and(page.locator('[data-blocking="true"]'));
  await expect(note).toHaveCount(1, { timeout: 60_000 });
  await expect(note).toContainText("Vêtements");
  await expect(note.getByTestId("make-outfit")).toHaveAttribute(
    "href",
    /library\/zoe\?tab=outfits/,
  );
  await expect(page.getByText("La fiche de continuité attend une réponse")).toBeVisible();
  await expect(page.getByTestId("episode-action")).toHaveCount(0);

  // ----- the sheet, corrected in place
  const sheet = page.getByTestId("continuity-sheet");
  await sheet.locator("summary").click();
  const look = sheet.getByTestId("continuity-look").first();
  await expect(look).toHaveAttribute("data-outfit", "missing");
  await look.getByLabel("Chaussures").fill("chaussettes rayées");
  await look.getByRole("button", { name: "Enregistrer" }).click();
  await expect(look.getByRole("button", { name: "Enregistrer" })).toHaveCount(0);
  const saved = await get<{ sheet: { looks: { shoes: string }[] } }>(
    page,
    `/episodes/${id}/continuity`,
  );
  expect(saved.sheet.looks[0]!.shoes).toBe("chaussettes rayées");
  await page.screenshot({ path: info.outputPath("continuity.png") });

  // ----- the shot says what it opens on
  await expect(page.getByTestId("shot-continuity")).toContainText("chemise de nuit");

  // ----- « Dessiner d'après les mots »: the storyboard can go on
  await note.getByTestId("note-intended").click();
  await expect(note).toHaveCount(0);
  await expect(page.locator('[data-testid="continuity-note"][data-intended="true"]')).toHaveCount(
    1,
  );
  await expect(page.getByTestId("episode-action")).toContainText("Dessiner le storyboard");
});

// ST-46: once drawn, the images are compared with each other, all together. The one that is wrong
// is drawn again with what is said of it; nothing is filmed before.

test("images that contradict each other stop the clips until one is drawn again", async ({
  page,
}, info) => {
  test.setTimeout(240_000);
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
  const { id: universe } = await castUniverse(page, "raccord");
  const id = await episodeAt(page, universe, "Zoé court vers une lettre", "storyboard");
  const { shots } = await get<{ shots: { id: string; shot: { description: string } }[] }>(
    page,
    `/episodes/${id}/storyboard`,
  );
  const second = shots[1]!;
  const edited = await page.request.patch(`/api/v1/shots/${second.id}`, {
    data: { description: `${second.shot.description} Elle est pieds nus.` },
  });
  expect(edited.ok(), await edited.text()).toBe(true);

  await page.goto(`/e/${id}?tab=storyboard`);
  const action = page.getByTestId("episode-action");
  await expect(action).toContainText("Dessiner le storyboard");
  await expect(page.getByTestId("board-check")).toHaveCount(0);
  await action.click();
  const confirm = page.getByRole("button", { name: /Confirmer|Dépenser/ });
  await confirm.click({ timeout: 3_000 }).catch(() => undefined); // asked above a certain price

  const note = page.getByTestId("board-check").getByTestId("continuity-note");
  await expect(note).toHaveCount(1, { timeout: 120_000 });
  await expect(note).toHaveAttribute("data-blocking", "true");
  await expect(note).toContainText("Chaussures");
  await expect(page.getByText("Des images se contredisent")).toBeVisible();
  await expect(action).toHaveCount(0); // no way to the clips
  await page.screenshot({ path: info.outputPath("contradiction.png") });

  // ----- the remark opens the image it is about, and its own words are ready to send
  await note.getByTestId("note-redraw-open").click();
  await expect(page.getByRole("dialog").getByRole("textbox")).toHaveValue(/baskets blanches/);
  await page.keyboard.press("Escape");

  // ----- the one action of the screen: draw the wrong image again, at its price
  const before = await images(page, id);
  const mend = page.getByTestId("mend-images");
  await expect(mend).toBeEnabled();
  await mend.click();
  await confirm.click({ timeout: 3_000 }).catch(() => undefined);
  await expect(page.getByTestId("board-agrees")).toBeVisible({ timeout: 120_000 });
  // Its animatic is made again first, for free.
  await expect(action).toContainText("Approuver l’animatique", { timeout: 60_000 });
  const after = await images(page, id);
  expect(after.filter((sha, i) => sha !== before[i])).toHaveLength(1);
});

async function images(page: Page, id: string): Promise<(string | undefined)[]> {
  const board = await get<{ shots: { image: { sha256: string } | null }[] }>(
    page,
    `/episodes/${id}/storyboard`,
  );
  return board.shots.map((s) => s.image?.sha256);
}

// ST-48: the finished film is watched as a whole, sound included, before it is published. The shot
// that is wrong is filmed again with what is said of it, then only what changed is watched again.

test("a film that contradicts itself is not published until a shot is filmed again", async ({
  page,
}, info) => {
  test.setTimeout(300_000);
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
  const { id: universe } = await castUniverse(page, "film");
  const id = await episodeAt(page, universe, "Zoé court vers une lettre", "storyboard");
  const { shots } = await get<{ shots: { id: string; shot: { description: string } }[] }>(
    page,
    `/episodes/${id}/storyboard`,
  );
  const second = shots[1]!;
  const edited = await page.request.patch(`/api/v1/shots/${second.id}`, {
    data: { description: `${second.shot.description} La porte est du mauvais côté.` },
  });
  expect(edited.ok(), await edited.text()).toBe(true);
  await filmed(page, id);

  await page.goto(`/e/${id}?tab=montage`);
  const check = page.getByTestId("film-check");
  const note = check.getByTestId("continuity-note");
  await expect(note).toHaveCount(1, { timeout: 120_000 });
  await expect(note).toHaveAttribute("data-blocking", "true");
  await expect(note).toContainText("Décor");
  await expect(check.getByTestId("film-viewer")).toContainText("une lettre");
  await expect(page.getByText("Le film se contredit")).toBeVisible();
  await expect(page.getByTestId("episode-action")).toHaveCount(0); // nothing to publish
  await page.screenshot({ path: info.outputPath("film.png") });

  // ----- the remark leads to its instant
  const { cuts } = await get<{ cuts: { start_s: number }[] }>(page, `/episodes/${id}/montage`);
  await note.getByTestId("note-show").click();
  const video = page.locator("video").first();
  await expect
    .poll(() => video.evaluate((v: HTMLVideoElement) => v.currentTime))
    .toBeGreaterThanOrEqual(cuts[1]!.start_s - 0.05);

  // ----- the shot is filmed again with the words of the remark, at its price
  await note.getByTestId("note-refilm-open").click();
  await expect(page.getByRole("dialog").getByRole("textbox")).toHaveValue(/porte à droite/);
  const again = page.getByTestId("note-refilm");
  await expect(again).toBeEnabled();
  await again.click();
  const confirm = page.getByRole("button", { name: /Confirmer|Dépenser/ });
  await confirm.click({ timeout: 3_000 }).catch(() => undefined);
  await expect(page.getByText("5 clips choisis sur 6")).toBeVisible({ timeout: 120_000 });
  const kept = page.getByRole("button", { name: "Garder la prise prête" });
  await kept.click({ timeout: 120_000 });
  await page.goto(`/e/${id}?tab=montage`);
  await expect(page.getByTestId("film-agrees")).toBeVisible({ timeout: 120_000 });
  await expect(page.getByTestId("episode-action")).toContainText("publier", { timeout: 60_000 });
});

/** Every take to look at is kept as it arrives, until the film can be put together. */
async function keep(page: Page, id: string) {
  type Clips = { clips: { takes: { id: string; status: string }[] }[] };
  await expect
    .poll(
      async () => {
        const { clips } = await get<Clips>(page, `/episodes/${id}/clips`);
        const ready = clips.flatMap((c) => c.takes).filter((t) => t.status === "needs_review");
        for (const take of ready) {
          await post(page, "/reviews", { item_type: "take", item_id: take.id, verdict: "accept" });
        }
        return (await get<{ status: string }>(page, `/episodes/${id}`)).status;
      },
      { timeout: 120_000 },
    )
    .toBe("final_review");
}

/** From the storyboard to a film whose every clip is kept. */
async function filmed(page: Page, id: string) {
  const until = (waits: string) =>
    expect
      .poll(async () => (await get<{ waits: string }>(page, `/episodes/${id}`)).waits, {
        timeout: 120_000,
      })
      .toBe(waits);
  await post(page, `/episodes/${id}/steps/storyboard`, { confirm_usd: 50 });
  await until("animatic_gate");
  await post(page, `/episodes/${id}/gates/animatic`, { decision: "approve", confirm_usd: 50 });
  await until("clips");
  await post(page, `/episodes/${id}/steps/clips`, { confirm_usd: 50 });
  await keep(page, id);
}
