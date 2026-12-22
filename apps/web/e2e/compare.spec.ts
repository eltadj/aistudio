import { type Locator, type Page, expect, test } from "@playwright/test";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
import { login } from "./helpers";
import { closeTo, pixels } from "./media";

// L2-04: two results compared from the gallery. Two videos share one player and stay on the
// same frame, the wipe shows A on one side and B on the other, and the panel says what changed
// in the prompt, the references and the settings.

interface Output {
  id: string;
  asset: { id: string; duration_ms: number | null };
}

async function call<T>(page: Page, method: "post" | "get", path: string, data?: unknown) {
  const r = await page.request[method](`/api/v1${path}`, {
    ...(data === undefined ? {} : { data }),
    headers: { "Idempotency-Key": crypto.randomUUID() },
  });
  expect(r.ok(), `${path}: ${await r.text()}`).toBe(true);
  return (await r.json()) as T;
}

/** A free exploration with one result per draft, open in the console. */
async function made(page: Page, drafts: Record<string, unknown>[]) {
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
  const slug = `cmp-${Date.now().toString(36)}${Math.floor(Math.random() * 1296).toString(36)}`;
  const universe = await call<{ id: string }>(page, "post", "/universes", { slug, name: slug });
  const x = await call<{ id: string }>(page, "post", `/universes/${universe.id}/explorations`, {
    kind: "free",
    title: "Comparer",
  });
  const outputs: Output[] = [];
  for (const draft of drafts) {
    const g = await call<{ id: string }>(page, "post", "/generations", {
      exploration_id: x.id,
      spec_draft: { ir_version: "1", operator: "generate", n_outputs: 1, ...draft },
    });
    const read = () => call<{ outputs: Output[] }>(page, "get", `/generations/${g.id}`);
    await expect.poll(async () => (await read()).outputs.length, { timeout: 60_000 }).toBe(1);
    outputs.push((await read()).outputs[0]!);
  }
  await page.goto(`/u/${slug}/lab/${x.id}`);
  return outputs;
}

/** Picks the two results (⌘/Ctrl click) and opens their comparison. */
async function compare(page: Page) {
  const cards = page.getByTestId("output-card").locator("[data-output-button]");
  await expect(cards).toHaveCount(2);
  await expect(page.getByTestId("compare-two")).toBeHidden();
  await cards.nth(0).click();
  await cards.nth(1).click({ modifiers: ["ControlOrMeta"] });
  await page.getByTestId("compare-two").click();
  await expect(page.getByTestId("viewer-compare")).toBeVisible();
}

test("two videos stay on the same frame after playing, pausing, stepping and seeking", async ({
  page,
}) => {
  const video = (prompt: string, duration: number) => ({
    media: "video",
    backend_id: "fake.video",
    prompt,
    params: { duration, ratio: "9:16" },
  });
  await made(page, [video("A guard walks slowly", 4), video("A guard runs in the rain", 6)]);
  await compare(page);
  const stage = page.getByTestId("viewer-compare");
  const videos = stage.getByTestId("compare-video");
  await expect(videos).toHaveCount(2);
  await expect
    .poll(() =>
      videos.evaluateAll((vs) => vs.every((v) => (v as HTMLVideoElement).readyState >= 3)),
    )
    .toBe(true);

  /** The frame each is really on, read from the element, not from what the page says. */
  const frames = () =>
    videos.evaluateAll((vs) =>
      vs.map((v) => Math.floor((v as HTMLVideoElement).currentTime * 24 + 1e-4)),
    );
  const together = async () => {
    const [x, y] = await frames();
    expect(Math.abs(x! - y!)).toBeLessThanOrEqual(1);
    return x!;
  };
  const settled = () =>
    expect
      .poll(() => videos.evaluateAll((vs) => vs.some((v) => (v as HTMLVideoElement).seeking)))
      .toBe(false);

  // One key plays both; while they play they stay together, and so they do once paused.
  let last = 0;
  for (let round = 0; round < 3; round++) {
    await page.keyboard.press(" ");
    await expect(stage).toHaveAttribute("data-playing", "true");
    await expect
      .poll(async () => Math.min(...(await frames())), { timeout: 10_000 })
      .toBeGreaterThan(last + 8);
    await page.keyboard.press(" ");
    await expect(stage).toHaveAttribute("data-playing", "false");
    await settled();
    last = await together();
    const shown = await videos.evaluateAll((vs) => vs.map((v) => v.getAttribute("data-frame")));
    expect(shown).toEqual([String(last), String(last)]);
  }

  // One frame forward, one back: both move by exactly one.
  await page.keyboard.press(".");
  await settled();
  expect(await frames()).toEqual([last + 1, last + 1]);
  await page.keyboard.press(",");
  await settled();
  expect(await frames()).toEqual([last, last]);

  // Past the end of the shorter one, it holds its last frame while the other goes on.
  await page.getByTestId("compare-seek").fill("120");
  await settled();
  const [short, long] = (await frames()).sort((x, y) => x - y);
  expect([short, long]).toEqual([95, 120]);

  // Only one of the two is heard.
  const muted = () => videos.evaluateAll((vs) => vs.map((v) => (v as HTMLVideoElement).muted));
  expect((await muted()).filter((m) => !m)).toHaveLength(1);
});

test("the wipe shows A then B, and the panel says what changed", async ({ page }) => {
  const image = (prompt: string, size: string) => ({
    media: "image",
    backend_id: "fake.image",
    prompt,
    params: { size },
  });
  await made(page, [
    image("A night guard in a yellow coat", "1024x1536"),
    image("A night guard in a red coat", "1024x1536"),
  ]);
  await compare(page);
  const panes = page.getByTestId("viewer-compare-pane");
  await expect(panes).toHaveCount(2);

  // What changed: the words, nothing else.
  const changes = page.getByTestId("compare-changes");
  await expect(changes).toHaveAttribute("data-state", "ready");
  const [removed, added] = [
    changes.getByTestId("changes-prompt").locator("del"),
    changes.getByTestId("changes-prompt").locator("ins"),
  ];
  // The gallery shows the latest first: A is the red coat.
  await expect(removed).toHaveText("red");
  await expect(added).toHaveText("yellow");
  await expect(changes.getByTestId("changes-settings")).toBeHidden();
  await expect(changes.getByTestId("changes-references")).toBeHidden();

  // Behind the wipe, the left of the picture is A and the right is B, as painted on screen.
  const side = (which: "a" | "b") => page.locator(`[data-side="${which}"] img`).first();
  const painted = async (target: Locator, x: number) => {
    const shot = await target.screenshot();
    const { width, height } = await pixels(page, shot, "centre");
    const at: [number, number] = [Math.round(width * x), Math.round(height * 0.5)];
    return (await pixels(page, shot, [at])).colours[0]!;
  };
  const [a, b] = [await painted(side("a"), 0.1), await painted(side("b"), 0.6)];
  expect(closeTo(a, b, 10)).toBe(false);
  await page.getByTestId("compare-mode-wipe").click();
  await expect(page.getByTestId("viewer-compare")).toHaveAttribute("data-mode", "wipe");
  const wipe = page.getByTestId("viewer-wipe");
  const box = (await wipe.boundingBox())!;
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width * 0.25, box.y + box.height / 2, { steps: 5 });
  await page.mouse.up();
  await expect(page.getByTestId("viewer-wipe-position")).toHaveValue("25");
  expect(closeTo(await painted(wipe, 0.1), a, 3)).toBe(true);
  expect(closeTo(await painted(wipe, 0.6), b, 3)).toBe(true);
});

test("two images of a character are measured against the official reference", async ({ page }) => {
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
  const slug = `cmp-id-${Date.now().toString(36)}`;
  const universe = await call<{ id: string }>(page, "post", "/universes", { slug, name: slug });
  const x = await call<{ id: string; entity_id: string }>(
    page,
    "post",
    `/universes/${universe.id}/explorations`,
    { kind: "character", title: "Nour" },
  );
  const outputs: Output[] = [];
  for (const prompt of ["Nour, blue scarf", "Nour, green hat"]) {
    const g = await call<{ id: string }>(page, "post", "/generations", {
      exploration_id: x.id,
      spec_draft: {
        ir_version: "1",
        media: "image",
        operator: "generate",
        backend_id: "fake.image",
        prompt,
        params: { size: "1024x1536" },
        n_outputs: 1,
      },
    });
    const read = () => call<{ outputs: Output[] }>(page, "get", `/generations/${g.id}`);
    await expect.poll(async () => (await read()).outputs.length, { timeout: 60_000 }).toBe(1);
    outputs.push((await read()).outputs[0]!);
  }
  // Added as the official image, approved by a person in the same gesture (ST-19).
  const item = await call<{ is_anchor: boolean }>(
    page,
    "post",
    `/generation-outputs/${outputs[0]!.id}/promote`,
    { role: "anchor", approve: true },
  );
  expect(item.is_anchor).toBe(true);

  await page.goto(`/u/${slug}/lab/${x.id}?step=4`);
  await compare(page);
  // The latest first: A is the green hat, B the official image itself.
  const pair = page.getByTestId("identity-pair");
  const measure = page.getByTestId("measure-identity");
  await expect(pair.or(measure).first()).toBeVisible();
  if (await measure.isVisible()) await measure.click();
  const score = (side: "a" | "b") =>
    pair.locator(`[data-side="${side}"]`).getByTestId("identity-gauge");
  await expect(score("b")).toHaveAttribute("data-identity", "1");
  const other = Number(await score("a").getAttribute("data-identity"));
  expect(other).toBeLessThan(1);
});
