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
  "image-model",
  "video-model",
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
  "journey-place",
  "journey-profile",
  "journey-compare",
  "journey-sheet",
  "journey-voice",
  "journey-canon",
  "capsule-review",
  "capsule-board",
  "capsule-card",
  "review-queue",
  "add-reference",
  "claude-chat",
  "claude-cards",
  "autopilot",
  "episodes",
  "episode-script",
  "episode-chat",
  "episode-shots",
  "continuity",
  "episode-repairs",
  "shot-takes",
  "episode-montage",
  "cutting-table",
  "episode-export",
  "start-form",
  "home",
  "library-gallery",
  "wardrobe",
  "zone",
  "stage",
  "compare",
  "story-map",
  "canon-diff",
  "versions",
  "lineage",
  "style",
  "release-notice",
  "costs",
  "quality",
  "accounts",
  "publications",
  "send",
  "model-trials",
] as const;

test.beforeEach(async ({ page }) => {
  await page.goto("/dev/ui");
  await expect(page.getByRole("heading", { name: "Galerie de composants" })).toBeVisible();
  await page.evaluate(() => document.fonts.ready);
});

for (const id of SECTIONS) {
  test(`section ${id}`, async ({ page }) => {
    // Alone on the page: a section never moves, by a fraction of a pixel, with those above.
    await page.addStyleTag({
      content: `[data-testid^="section-"]:not([data-testid="section-${id}"]) { display: none; }`,
    });
    if (id === "media" || id === "journey-voice" || id === "capsule-card") {
      // Waveforms are drawn once wavesurfer.js has loaded (and decoded the tones).
      const waves = page.getByTestId(`section-${id}`).getByTestId("waveform");
      await expect
        .poll(() =>
          waves.evaluateAll(
            (ws) => ws.length > 0 && ws.every((w) => w.getAttribute("data-drawn") === "true"),
          ),
        )
        .toBe(true);
    }
    if (id === "cutting-table") {
      // The film is laid out over the room there is, which only a mounted page knows.
      const first = page.getByTestId(`section-${id}`).getByTestId("piece").first();
      await expect.poll(async () => (await first.boundingBox())?.width ?? 0).toBeGreaterThan(100);
    }
    // The editors draw their content once mounted.
    const pills = { "prompt-editor": 4, "episode-script": 1 }[id as string];
    if (pills) {
      await expect(
        page.getByTestId(`section-${id}`).locator('[data-slot="mention-pill"]'),
      ).toHaveCount(pills);
    }
    if (
      id === "library" ||
      id === "lab-explorations" ||
      id === "shot-takes" ||
      id === "publications" ||
      id === "send" ||
      id === "cutting-table" ||
      id.startsWith("episode") ||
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
    // What the graphics card draws is not the same on every machine: its place is.
    const drawn = page.getByTestId(`section-${id}`).locator("canvas[data-engine]");
    if (id === "stage") await expect(drawn).toHaveCount(2);
    const film = page.getByTestId(`section-${id}`).getByTestId("film-screen").locator("canvas");
    await expect(page.getByTestId(`section-${id}`)).toHaveScreenshot(`${id}.png`, {
      mask: id === "stage" ? [drawn] : id === "cutting-table" ? [film] : [],
    });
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
