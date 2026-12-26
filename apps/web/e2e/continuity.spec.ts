import { expect, test } from "@playwright/test";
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
