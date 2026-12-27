import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
import { login } from "./helpers";

// S18 « Qualité » (M9-05, ADR 0019): what the studio says of its clips, against what a person kept.

test.beforeEach(async ({ page }) => {
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
});
test.afterEach(({ page }) => page.unrouteAll({ behavior: "ignoreErrors" }));

test("the page says what the API measured, and reads the decisions again", async ({ page }) => {
  await page.getByRole("link", { name: "Qualité", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Qualité", level: 1 })).toBeVisible();
  const read = page.waitForResponse(
    (r) => r.url().endsWith("/api/v1/learning/run") && r.request().method() === "POST",
  );
  await page.getByTestId("learn-now").click();
  const learned = await (await read).json();
  await expect(page.getByText("Le studio a relu vos décisions.")).toBeVisible();
  await expect(page.getByTestId("quality-decisions").locator("dd").first()).toHaveText(
    String(learned.decisions),
  );
  // From thirty decisions there is something to draw; until then the page says how far it is.
  await expect(
    page.getByTestId(learned.calibration ? "confidence-chart" : "confidence-waiting"),
  ).toBeVisible();
  const axe = await new AxeBuilder({ page }).include('[data-testid="quality-screen"]').analyze();
  expect(axe.violations).toEqual([]);
});

test("the correction is drawn, read with the arrows and written in a table", async ({ page }) => {
  await page.route("**/api/v1/learning", (route) =>
    route.fulfill({
      json: {
        decisions: 40,
        needed: 30,
        calibration: {
          learned_at: new Date().toISOString(),
          decisions: 40,
          error_before: 0.284,
          error_after: 0.04,
          active: true,
          before: [
            { said: 0.6, kept: 0.25, clips: 20 },
            { said: 0.9, kept: 0.7, clips: 20 },
          ],
          after: [
            { said: 0.27, kept: 0.25, clips: 20 },
            { said: 0.7, kept: 0.7, clips: 20 },
          ],
        },
        first_pass: { right: 21, clips: 30 },
        first_pass_days: 90,
        audits: { right: 4, clips: 5 },
        audit_share: 0.1,
        accept_at: 0.85,
        faces: {
          measured: true,
          needed: 200,
          every_days: 7,
          universes: [
            {
              name: "Moon Laundromat",
              slug: "moon-laundromat",
              people: [
                { name: "Mira", figures: 400 },
                { name: "Gus", figures: 230 },
              ],
              lesson: {
                learned_at: new Date().toISOString(),
                figures: 480,
                mistakes_before: 0.11,
                mistakes_after: 0.03,
                active: true,
              },
            },
          ],
        },
        references: {
          stage: "kept",
          decided: 84,
          needed: 20,
          trial: 50,
          learned: { right: 26, clips: 33 },
          rules: { right: 34, clips: 51 },
          ways: [
            { label: null, share: { right: 40, clips: 60 } },
            { label: "Moins d’images", share: { right: 20, clips: 24 } },
          ],
        },
      },
    }),
  );
  await page.goto("/quality");
  const error = page.getByTestId("quality-error");
  await expect(error).toContainText("4 points");
  await expect(error).toContainText("28 points avant correction");
  await expect(page.getByTestId("quality-first")).toContainText(/70\s%/);

  await expect(page.getByTestId("faces-universe")).toContainText(
    /Moon Laundromat.*sur 3\s% des images, contre 11\s%/,
  );

  const choice = page.getByTestId("references");
  await expect(choice).toContainText(/Oui : 79\s% \(26 sur 33\)/);
  await expect(choice.getByRole("row", { name: "Moins d’images 83 % (20 sur 24)" })).toBeVisible();

  const chart = page.getByTestId("confidence-chart");
  await expect(chart).toHaveAttribute("data-points", "4");
  await chart.getByRole("slider").focus();
  await page.keyboard.press("End");
  await expect(page.getByTestId("point-read")).toHaveText(
    /^Le studio se disait sûr à 90\s% ; vous avez gardé 70\s% de ces 20 clips\.$/,
  );
  await page.keyboard.press("Home");
  await expect(page.getByTestId("point-read")).toHaveText(/^Corrigé, le studio .* 27\s%/);
  await page.getByText("Voir les chiffres").click();
  await expect(page.getByTestId("confidence-table").getByRole("row")).toHaveCount(5);
});

test("the video models are tried, judged and watched, their price first", async ({ page }) => {
  test.setTimeout(90_000);
  await page.goto("/quality");
  const panel = page.getByTestId("model-trials");
  await expect(panel.getByTestId("who-films")).toContainText("filme tous vos plans");
  await expect(panel).toHaveAttribute("data-running", "0", { timeout: 60_000 }); // a run before this one

  const launch = panel.getByTestId("launch-trials");
  await expect(launch).toBeEnabled();
  await expect(panel.locator('[data-slot="cost-chip"]')).toContainText("$"); // before anything starts
  const asked = page.waitForResponse(
    (r) => r.url().endsWith("/api/v1/model-trials") && r.request().method() === "POST",
  );
  await launch.click();
  // Six clips of each model to look at, two images a second: more than 1 $ at most, so it asks.
  await panel
    .getByRole("alertdialog", { name: "Confirmer la dépense" })
    .getByRole("button", { name: "Confirmer" })
    .click();
  expect((await asked).status()).toBe(202);
  await expect(panel).not.toHaveAttribute("data-running", "0");
  await expect(launch).toBeDisabled();
  await expect(panel).toHaveAttribute("data-running", "0", { timeout: 60_000 });

  const shots = panel.getByTestId("trial-shot");
  await expect(shots).toHaveCount(6);
  // Each by both models of these tests, side by side.
  await expect(panel.locator('[data-testid="trial-verdict"][data-status="judged"]')).toHaveCount(
    12,
  );
  await shots.first().getByTestId("media-open").first().click();
  const viewer = page.getByTestId("viewer");
  await expect(viewer).toBeVisible();
  const film = viewer.locator("video").first();
  await expect.poll(() => film.evaluate((v: HTMLVideoElement) => v.duration)).toBeCloseTo(4, 0);
  await page.keyboard.press("Escape");
  await expect(viewer).toBeHidden();

  // The clips of the trials are not those of a universe: none is listed.
  const listed = await page.request.get("/api/v1/universes");
  expect(JSON.stringify(await listed.json())).not.toContain("studio-model-trials");
  const axe = await new AxeBuilder({ page }).include('[data-testid="model-trials"]').analyze();
  expect(axe.violations).toEqual([]);
});

test("a person says what the night may spend on trials", async ({ page }) => {
  await page.goto("/quality");
  const night = page.getByTestId("night-trials");
  const stop = night.getByRole("button", { name: "Arrêter" });
  await expect(night).toBeVisible();
  if (await stop.isVisible()) await stop.click(); // left by another run
  await expect(night).toHaveAttribute("data-allowed", "none");
  await expect(night).toContainText("Le studio ne lance rien tout seul.");

  const amount = night.getByLabel(/Au plus/);
  await amount.fill("500");
  await expect(night.getByText(/par nuit au plus/)).toBeVisible();
  await expect(night.getByRole("button", { name: "Autoriser" })).toBeDisabled();
  await amount.fill("2,5");
  await night.getByRole("button", { name: "Autoriser" }).click();
  await expect(night).toHaveAttribute("data-allowed", "2.5");
  await page.reload();
  await expect(night).toHaveAttribute("data-allowed", "2.5");
  await stop.click();
  await expect(night).toHaveAttribute("data-allowed", "none");
});
