import { expect, test } from "@playwright/test";

// Captures of the component gallery (docs/plan.md 19). toHaveScreenshot waits for two
// identical consecutive captures, then compares them with the versioned reference.

const SECTIONS = [
  "tokens",
  "lifecycle-badge",
  "cost-chip",
  "tag-chip",
  "mention-pill",
  "prompt-editor",
  "meta-row",
  "ref-chip",
  "selection",
  "media",
  "job-progress",
  "stream-status",
  "library",
  "lab-explorations",
  "lab-composer",
  "lab-gallery",
  "journey-rail",
  "journey-profile",
  "journey-compare",
  "journey-sheet",
  "capsule-review",
  "capsule-board",
  "capsule-card",
  "capsule-inbox",
] as const;

test.beforeEach(async ({ page }) => {
  await page.goto("/dev/ui");
  await expect(page.getByRole("heading", { name: "Galerie de composants" })).toBeVisible();
  await page.evaluate(() => document.fonts.ready);
});

for (const id of SECTIONS) {
  test(`section ${id}`, async ({ page }) => {
    if (id === "media") {
      // The waveform is drawn once wavesurfer.js has loaded.
      await expect(page.getByTestId("waveform")).toHaveAttribute("data-drawn", "true");
    }
    if (id === "prompt-editor") {
      // The editors draw their content once mounted.
      await expect(
        page.getByTestId("section-prompt-editor").locator('[data-slot="mention-pill"]'),
      ).toHaveCount(4);
    }
    if (
      id === "library" ||
      id === "lab-explorations" ||
      id.startsWith("journey-") ||
      id.startsWith("capsule-")
    ) {
      // Card images load lazily, once on screen.
      const section = page.getByTestId(`section-${id}`);
      await section.scrollIntoViewIfNeeded();
      await expect
        .poll(() =>
          section
            .locator("img")
            .evaluateAll((imgs) => imgs.every((i) => (i as HTMLImageElement).complete)),
        )
        .toBe(true);
    }
    await expect(page.getByTestId(`section-${id}`)).toHaveScreenshot(`${id}.png`);
  });
}

test("mention identity card", async ({ page }) => {
  await page
    .getByTestId("section-mention-pill")
    .locator('[data-slot="mention-pill"]')
    .first()
    .focus();
  await expect(page.locator('[data-slot="mention-card"]')).toHaveScreenshot("mention-card.png");
});
