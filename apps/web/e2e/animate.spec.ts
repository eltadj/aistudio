import { expect, test, type Page } from "@playwright/test";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
import { login } from "./helpers";
import {
  closeTo,
  fetchBytes,
  fingerprintColour,
  fingerprintText,
  sha256Hex,
  videoFrame,
} from "./media";

// « Animer cette image » (ST-11) on the seeded Moon Laundromat universe: from an image of the
// Lab gallery, the composer opens on a video whose first frame is that image (the inspector's
// action, or the viewer's), shows its estimate, and the video it makes was asked with that
// image as its only, keyframe reference. fake.video paints the fingerprint of the prompt and
// its first reference: the colour on screen proves which image the video came from.

const VIDEO_TOLERANCE = 8;

interface Detail {
  backend_id: string;
  request: {
    prompt: string;
    instruction?: string;
    duration: number;
    references: { sha256: string; role: string }[];
  };
  outputs: { asset: { id: string; sha256: string; kind: string } }[];
}

async function api<T>(page: Page, path: string): Promise<T> {
  const response = await page.request.get(path);
  expect(response.ok(), await response.text()).toBe(true);
  return (await response.json()) as T;
}

test.beforeEach(async ({ page }) => {
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
});

test("an image of the gallery becomes the first frame of a video, chosen from the inspector or the viewer", async ({
  page,
}) => {
  test.setTimeout(180_000);
  await page.goto("/u/moon-laundromat/lab");
  await page.getByTestId("lab-new").click();
  await page.getByRole("menuitem", { name: "Exploration libre" }).click();
  await expect(page).toHaveURL(/\/u\/moon-laundromat\/lab\/[0-9a-f-]{36}$/);

  // An image first.
  await page.getByRole("textbox", { name: "Prompt" }).click();
  await page.keyboard.type("une machine à laver sur la lune");
  await page.getByTestId("launch").click();
  const imageGroup = page.getByTestId("generation-group").first();
  await expect(imageGroup).toHaveAttribute("data-status", "completed", { timeout: 60_000 });
  const imageDetail = await api<Detail>(
    page,
    `/api/v1/generations/${(await imageGroup.getAttribute("data-generation-id"))!}`,
  );
  const image = imageDetail.outputs[0]!.asset;

  // The viewer offers it too; the inspector's action (A) is what this run uses.
  await imageGroup.getByTestId("output-card").first().locator("[data-output-button]").dblclick();
  await expect(page.getByTestId("viewer-animate")).toBeVisible();
  await page.getByTestId("viewer-animate").click();
  await expect(page.getByTestId("viewer")).toBeHidden();
  await expect(page).toHaveURL(new RegExp(`[?&]animate=${image.id}`));
  // The same image from the inspector: the gallery without the choice, then its action.
  const url = new URL(page.url());
  url.searchParams.delete("animate");
  await page.goto(url.toString());
  await imageGroup.getByTestId("output-card").first().locator("[data-output-button]").click();
  await page.getByTestId("inspector").getByRole("button", { name: "Animer" }).click();
  await expect(page).toHaveURL(new RegExp(`[?&]animate=${image.id}`));

  // The composer makes a video, the image in its prompt, planned as the only reference.
  const composer = page.getByTestId("composer");
  await expect(
    composer.locator('[data-testid="media-switch"] [data-media="video"]'),
  ).toHaveAttribute("aria-pressed", "true");
  const planned = page.locator('[data-testid="planned-reference"]');
  await expect(planned).toHaveCount(1, { timeout: 20_000 });
  await expect(planned).toHaveAttribute("data-asset-id", image.id);
  await expect(page.getByTestId("launch-cost")).toContainText("0,00");
  await page.getByRole("textbox", { name: "Prompt" }).click();
  await page.keyboard.press("End");
  await page.keyboard.type(" Le hublot tourne.");

  // Mira named, the image still goes alone: she is in it (ST-37). The person may decide
  // otherwise, and sees it: her references too, or the image as an inspiration only (ST-38).
  await page.keyboard.type(" @Mira");
  await page.getByRole("option", { name: /Mira/ }).first().click();
  const starts = composer.getByTestId("opening-words");
  await expect(starts).toContainText("où Mira est déjà : aucune autre référence ne part");
  await expect(planned).toHaveCount(1);
  await expect(planned).toHaveAttribute("data-part", "start");
  await composer.getByTestId("bring-references").click();
  await expect(starts).toContainText("les autres références peuvent l’en éloigner");
  await expect(planned.first()).toHaveAttribute("data-asset-id", image.id);
  expect(await planned.count()).toBeGreaterThan(1);
  await composer.getByRole("button", { name: "Ne garder que l’image" }).click();
  await expect(planned).toHaveCount(1);
  await composer.getByRole("button", { name: "Inspiration" }).click();
  await expect(starts).toContainText("sans partir d’elle");
  expect(await planned.count()).toBeGreaterThan(1);
  await composer.getByRole("button", { name: "Rétablir" }).click();
  await expect(starts).toContainText("part exactement de cette image");
  await expect(planned).toHaveCount(1);
  await page.getByTestId("launch").click();
  await expect(page).not.toHaveURL(/[?&]animate=/);

  const videoGroup = page.locator('[data-testid="generation-group"][data-media="video"]').first();
  await expect(videoGroup).toHaveAttribute("data-status", "completed", { timeout: 90_000 });
  const video = await api<Detail>(
    page,
    `/api/v1/generations/${(await videoGroup.getAttribute("data-generation-id"))!}`,
  );
  // The stored request carries the image, as a keyframe, and nothing else.
  expect(video.request.references).toEqual([
    expect.objectContaining({ sha256: image.sha256, role: "keyframe" }),
  ]);
  expect(video.request.prompt).toContain("Le hublot tourne.");

  // The clip on screen is painted from that image (fingerprint of the prompt and first ref).
  const clip = video.outputs[0]!.asset;
  const cardVideo = videoGroup.getByTestId("card-video");
  await expect(cardVideo).toHaveAttribute("src", `/api/v1/assets/${clip.id}/content`);
  const bytes = await fetchBytes(page, (await cardVideo.getAttribute("src"))!);
  expect(sha256Hex(bytes)).toBe(clip.sha256);
  const decoded = await videoFrame(page, bytes, video.request.duration / 2);
  const expected = fingerprintColour(
    fingerprintText(video.request.prompt, video.request.instruction ?? ""),
    image.sha256,
    0,
  );
  expect(closeTo(decoded.centre, expected, VIDEO_TOLERANCE)).toBe(true);
});
