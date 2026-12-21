import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
import {
  FRAMES_WEBM,
  capsuleItem,
  centreColour,
  routeCapsule,
  routeCapsulePages,
  routeSolidImages,
  wavTone,
} from "./fixtures";
import { login } from "./helpers";

// Media components (docs/plan.md 17.13, U1-04) on Mira's capsule, served with fake media:
// solid-colour images, a 12-frame video whose frames each have their own colour, a tone.

const RED = "a1111111-1111-4111-8111-111111111111";
const VIDEO = "a2222222-2222-4222-8222-222222222222";
const AUDIO = "a3333333-3333-4333-8333-333333333333";
const GREEN = "a4444444-4444-4444-8444-444444444444";

const gallery = (page: Page) => page.getByRole("listbox", { name: "Références de la capsule" });
const cards = (page: Page) => gallery(page).getByRole("option");
const viewer = (page: Page) => page.getByTestId("viewer");

async function openCapsule(page: Page) {
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
  await page.goto("/u/moon-laundromat/library/mira?tab=references");
}

test.describe("capsule with fake media", () => {
  test.beforeEach(async ({ page }) => {
    await routeCapsule(page, [
      capsuleItem({
        id: "c0000000-0000-4000-8000-000000000000",
        assetId: RED,
        width: 768,
        height: 1024,
      }),
      capsuleItem({
        id: "c1000000-0000-4000-8000-000000000000",
        assetId: VIDEO,
        kind: "video",
        width: 72,
        height: 128,
        durationMs: 1000,
        fps: 12,
        mime: "video/webm",
      }),
      capsuleItem({
        id: "c2000000-0000-4000-8000-000000000000",
        assetId: AUDIO,
        kind: "audio",
        width: null,
        height: null,
        durationMs: 2000,
        mime: "audio/wav",
      }),
      capsuleItem({
        id: "c3000000-0000-4000-8000-000000000000",
        assetId: GREEN,
        width: 1024,
        height: 1024,
      }),
    ]);
    await routeSolidImages(page, {
      [RED]: { colour: "#ff0000", width: 768, height: 1024 },
      [GREEN]: { colour: "#00ff00", width: 1024, height: 1024 },
      [VIDEO]: { body: FRAMES_WEBM, contentType: "video/webm" },
      [AUDIO]: { body: wavTone(2), contentType: "audio/wav" },
    });
    await openCapsule(page);
    await expect(cards(page)).toHaveCount(4);
  });

  test("cards draw each media at its real ratio", async ({ page }) => {
    const media = page.getByTestId("media-card");
    await expect(media.nth(0)).toHaveAttribute("data-kind", "image");
    await expect(media.nth(1)).toHaveAttribute("data-kind", "video");
    await expect(media.nth(2)).toHaveAttribute("data-kind", "audio");
    const image = media.nth(0).locator("img");
    expect(await centreColour(image)).toBe("#ff0000");
    const box = (await image.boundingBox())!;
    expect(box.width / box.height).toBeCloseTo(0.75, 2);
    const video = media.nth(1).getByTestId("card-video");
    await expect(video).toHaveAttribute("preload", "metadata");
    const videoBox = (await video.boundingBox())!;
    expect(videoBox.width / videoBox.height).toBeCloseTo(72 / 128, 2);
    await expect(media.nth(1)).toContainText("0:01");
    await expect(media.nth(2)).toContainText("0:02");
  });

  test("a hovered video plays muted, then stops", async ({ page }) => {
    const video = page.getByTestId("card-video");
    await page.getByTestId("media-card").nth(1).hover();
    await expect
      .poll(() => video.evaluate((v: HTMLVideoElement) => !v.paused && v.muted))
      .toBe(true);
    await page.mouse.move(0, 0);
    await expect.poll(() => video.evaluate((v: HTMLVideoElement) => v.paused)).toBe(true);
  });

  test("the viewer opens, zooms and navigates", async ({ page }) => {
    await cards(page).nth(0).dblclick();
    await expect(viewer(page)).toBeVisible();
    await expect(page.getByTestId("viewer-position")).toHaveText("1 / 4");
    const image = page.getByTestId("viewer-image");
    await expect(image).toHaveAttribute("src", `/api/v1/assets/${RED}/content`);
    expect(await centreColour(image)).toBe("#ff0000");
    await expect(page.getByTestId("viewer-info")).toContainText("768 × 1024");

    // The drawn width follows the zoom (read once painted: the box lags the style).
    const stage = page.getByTestId("viewer-stage");
    const fitted = await image.evaluate((img: HTMLImageElement) => img.offsetWidth);
    const drawn = async () => Math.round((await image.boundingBox())!.width);
    await expect.poll(drawn).toBe(fitted);
    await page.getByRole("button", { name: "Zoomer", exact: true }).click();
    await expect(stage).toHaveAttribute("data-zoom", "1.25");
    await expect(page.getByTestId("viewer-zoom")).toHaveText("125\u00a0%");
    await expect.poll(drawn).toBe(Math.round(fitted * 1.25));
    await page.keyboard.press("+");
    await expect(stage).toHaveAttribute("data-zoom", "1.5625");
    await expect.poll(drawn).toBe(Math.round(fitted * 1.5625));
    await page.keyboard.press("0");
    await expect(stage).toHaveAttribute("data-zoom", "1");
    await stage.hover();
    await page.mouse.wheel(0, -100);
    await expect(stage).not.toHaveAttribute("data-zoom", "1");

    await page.keyboard.press("ArrowRight");
    await expect(page.getByTestId("viewer-position")).toHaveText("2 / 4");
    await expect(page.getByTestId("viewer-video")).toBeVisible();
    await page.getByRole("button", { name: "Média suivant" }).click();
    await page.getByRole("button", { name: "Média suivant" }).click();
    await expect(page.getByTestId("viewer-position")).toHaveText("4 / 4");
    await expect(page.getByRole("button", { name: "Média suivant" })).toBeDisabled();
    // A new item opens at fit zoom.
    await expect(page.getByTestId("viewer-stage")).toHaveAttribute("data-zoom", "1");
    expect(await centreColour(page.getByTestId("viewer-image"))).toBe("#00ff00");
    await page.keyboard.press("ArrowLeft");
    await expect(page.getByTestId("viewer-position")).toHaveText("3 / 4");

    // Escape closes and gives the focus back to the card shown last.
    await page.keyboard.press("Escape");
    await expect(viewer(page)).toBeHidden();
    await expect(cards(page).nth(2)).toBeFocused();
  });

  test("the viewer compares side by side, shows the whole set and downloads (ST-18)", async ({
    page,
  }) => {
    await cards(page).nth(0).dblclick();
    await expect(viewer(page)).toBeVisible();

    // The stored file is downloaded under the server's name (kind and hash), not the page's.
    const download = page.getByTestId("viewer-download");
    await expect(download).toHaveAttribute("href", `/api/v1/assets/${RED}/content?download=true`);

    // C pins the red image; moving on shows it beside the green one.
    await page.keyboard.press("c");
    await expect(page.getByTestId("viewer-compare-toggle")).toHaveAttribute("aria-pressed", "true");
    await page.keyboard.press("ArrowRight");
    await page.keyboard.press("ArrowRight");
    await page.keyboard.press("ArrowRight");
    await expect(page.getByTestId("viewer-position")).toHaveText("4 / 4");
    const panes = page.getByTestId("viewer-compare-pane");
    await expect(panes).toHaveCount(2);
    expect(await centreColour(panes.nth(0).locator("img"))).toBe("#ff0000");
    expect(await centreColour(panes.nth(1).locator("img"))).toBe("#00ff00");
    await page.keyboard.press("c");
    await expect(page.getByTestId("viewer-compare")).toBeHidden();
    expect(await centreColour(page.getByTestId("viewer-image"))).toBe("#00ff00");

    // G shows every item; a click shows that one alone.
    await page.keyboard.press("g");
    const tiles = page.getByTestId("viewer-grid-item");
    await expect(tiles).toHaveCount(4);
    await expect(tiles.nth(3)).toHaveAttribute("aria-current", "true");
    await tiles.nth(0).click();
    await expect(page.getByTestId("viewer-grid")).toBeHidden();
    await expect(page.getByTestId("viewer-position")).toHaveText("1 / 4");
    expect(await centreColour(page.getByTestId("viewer-image"))).toBe("#ff0000");

    // F asks for the whole screen (headless Chromium grants it).
    await page.keyboard.press("f");
    await expect(viewer(page)).toHaveAttribute("data-fullscreen", "true");
    await page.keyboard.press("f");
    await expect(viewer(page)).toHaveAttribute("data-fullscreen", "false");
  });

  test("the video plays and steps frame by frame", async ({ page }) => {
    await cards(page).nth(1).focus();
    await page.keyboard.press(" ");
    const video = page.getByTestId("viewer-video");
    await expect
      .poll(() => video.evaluate((v: HTMLVideoElement) => v.readyState))
      .toBeGreaterThanOrEqual(2);
    await expect(page.getByTestId("viewer-frame")).toContainText("image 1/12");
    const first = await centreColour(video);

    await page.getByRole("button", { name: "Image suivante" }).click();
    await expect(video).toHaveAttribute("data-frame", "1");
    await expect(page.getByTestId("viewer-frame")).toContainText("image 2/12");
    await expect.poll(() => centreColour(video)).not.toBe(first);
    const second = await centreColour(video);

    await page.keyboard.press(".");
    await expect(video).toHaveAttribute("data-frame", "2");
    await expect.poll(() => centreColour(video)).not.toBe(second);
    await page.keyboard.press(",");
    await expect(video).toHaveAttribute("data-frame", "1");
    await expect.poll(() => centreColour(video)).toBe(second);

    // Playing moves the video forward.
    await page.getByRole("button", { name: "Lecture" }).click();
    await expect
      .poll(() => video.evaluate((v: HTMLVideoElement) => v.currentTime))
      .toBeGreaterThan(0.4);
    await expect(page.getByRole("button", { name: "Pause" })).toBeVisible();
  });

  test("the open viewer has no serious accessibility violation", async ({ page }) => {
    for (const index of [0, 1]) {
      await cards(page).nth(index).dblclick();
      await expect(viewer(page)).toBeVisible();
      const results = await new AxeBuilder({ page }).include('[data-testid="viewer"]').analyze();
      const serious = results.violations.filter((v) => ["serious", "critical"].includes(v.impact!));
      expect(
        serious.map((v) => ({ id: v.id, nodes: v.nodes.map((n) => n.target.join(" ")) })),
      ).toEqual([]);
      await page.keyboard.press("Escape");
      await expect(viewer(page)).toBeHidden();
    }
  });

  test("audio shows its waveform and plays", async ({ page }) => {
    await cards(page).nth(2).dblclick();
    const player = viewer(page).getByTestId("audio-player");
    await expect(player).toBeVisible();
    await expect(player.getByTestId("waveform")).toHaveAttribute("data-drawn", "true");
    await expect(player.getByTestId("audio-time")).toHaveText("0:00 / 0:02");
    await player.getByRole("button", { name: /Lire/ }).click();
    await expect(player).toHaveAttribute("data-playing", "true");
    await expect(player.getByTestId("audio-time")).toHaveText("0:01 / 0:02", { timeout: 5000 });
  });
});

test("2,000 cards scroll without blocking", async ({ page }) => {
  await routeCapsulePages(page, 2000, 200);
  await routeSolidImages(page, {});
  await openCapsule(page);
  const scroller = page.getByTestId("gallery");
  await expect(cards(page).first()).toBeVisible();

  // Long tasks (main thread blocked for 50 ms or more) while scrolling to the end.
  await page.evaluate(() => {
    const w = window as unknown as { longTasks: number[] };
    w.longTasks = [];
    new PerformanceObserver((list) => {
      for (const entry of list.getEntries()) w.longTasks.push(entry.duration);
    }).observe({ type: "longtask", buffered: false });
  });

  // Each step scrolls two screens and waits for two frames: the time it takes is the time
  // to render the new rows.
  const started = Date.now();
  let maxInDom = 0;
  let slowestStep = 0;
  for (let step = 0; step < 400; step += 1) {
    const { done, ms } = await scroller.evaluate(async (node) => {
      const t0 = performance.now();
      node.scrollTop += node.clientHeight * 2;
      await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
      return {
        done: node.querySelector('[aria-posinset="2000"]') !== null,
        ms: performance.now() - t0,
      };
    });
    slowestStep = Math.max(slowestStep, ms);
    maxInDom = Math.max(maxInDom, await cards(page).count());
    if (done) break;
  }
  const elapsed = Date.now() - started;
  const longTasks = await page.evaluate(
    () => (window as unknown as { longTasks: number[] }).longTasks,
  );
  const longest = Math.max(0, ...longTasks);
  test.info().annotations.push({
    type: "render",
    description: `2000 cards in ${elapsed} ms; slowest step ${Math.round(slowestStep)} ms; ${maxInDom} cards in the DOM at most; longest task ${Math.round(longest)} ms`,
  });

  await expect(gallery(page).locator('[aria-posinset="2000"]')).toBeVisible();
  await expect(page.getByTestId("gallery-status")).toContainText("2000 éléments");
  expect(maxInDom).toBeLessThan(120);
  expect(slowestStep).toBeLessThan(250);
  expect(longest).toBeLessThan(250);
  expect(elapsed).toBeLessThan(30_000);
});
