import { type Locator, type Page, expect, test } from "@playwright/test";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
import { castUniverse, episodeAt, filmed, get, post } from "./episodes";
import { login } from "./helpers";
import { type RGB, closeTo, fetchBytes, pixels, solidPng, videoFrame } from "./media";

// TM-03 and TM-04 (ADR 0026): the film in the hands of a person. They cut a shot, lengthen
// another, carry one elsewhere, remove one, add an image, a sound and a title; what the table
// shows is what the studio makes, once they use it. Nothing of it costs anything.

type Asset = { id: string; duration_ms: number };
type Table = {
  edit: { fps: number; pieces: { id: string; asset_id: string | null; frames: number }[] };
  takes: { kept: boolean; asset: Asset; shot_ids: string[]; action_end_s: number | null }[];
  versions: { number: number }[];
};
type Montage = {
  seconds: number;
  version: number;
  draft: boolean;
  cuts: { start_s: number; seconds: number; shot_id: string | null }[];
  openings: { key: string; preview: Asset | null }[];
};

const content = (id: string) => `/api/v1/assets/${id}/content`;
/** « 180@0 »: its images, and where it starts in the film. */
const pieces = (page: Page) =>
  page
    .getByTestId("piece")
    .evaluateAll((all) =>
      all.map((p) => `${(p as HTMLElement).dataset.frames}@${(p as HTMLElement).dataset.start}`),
    );
const pull = async (page: Page, piece: Locator, side: "start" | "end", by: number) => {
  const box = (await piece.boundingBox())!;
  const x = side === "start" ? box.x + 4 : box.x + box.width - 5;
  await page.mouse.move(x, box.y + 34);
  await page.mouse.down();
  await page.mouse.move(x + by, box.y + 34, { steps: 6 });
  await page.mouse.up();
};
/** What the film's screen shows at its centre. */
const onScreen = async (page: Page): Promise<RGB> => {
  const shown = await page.getByTestId("film-screen").screenshot();
  return (await pixels(page, shown, "centre")).colours[0]!;
};
const like = (page: Page, colour: RGB, tolerance = 14) =>
  expect
    .poll(async () => closeTo(await onScreen(page), colour, tolerance), { timeout: 15_000 })
    .toBe(true);

test("a person makes the montage, and the film is the one they made", async ({ page }, info) => {
  test.setTimeout(420_000);
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
  const { id: universe } = await castUniverse(page, "montage");
  const id = await episodeAt(page, universe, "Zoé trouve une lettre", "storyboard");
  await filmed(page, id);

  // ----- from the tab of the episode to the table
  await page.goto(`/e/${id}?tab=montage`);
  await page.getByTestId("open-table").click({ timeout: 90_000 });
  await expect(page.getByRole("heading", { name: /Table de montage/ })).toBeVisible();
  const first = await get<Table>(page, `/episodes/${id}/film-edit`);
  const lengths = first.edit.pieces.map((p) => p.frames);
  const all = page.getByTestId("piece");
  await expect(all).toHaveCount(lengths.length);
  await expect(page.getByTestId("is-film")).toBeVisible();
  const clips = await Promise.all(
    first.edit.pieces.map(async (p) => {
      const bytes = await fetchBytes(page, content(p.asset_id!));
      return (await videoFrame(page, bytes, 1)).centre;
    }),
  );
  await like(page, clips[0]!);

  // ----- it plays: the clock follows, and goes on in the next shot
  const clock = page.getByTestId("film-clock");
  const frame = async () => Number(await clock.getAttribute("data-frame"));
  await page.keyboard.press("ArrowDown");
  expect(await frame()).toBe(lengths[0]);
  await like(page, clips[1]!);
  for (let n = 0; n < 2; n++) await page.keyboard.press("Shift+ArrowLeft");
  await page.keyboard.press("Space");
  await expect.poll(frame, { timeout: 15_000 }).toBeGreaterThan(lengths[0]! + 5);
  await page.keyboard.press("Space");
  const stopped = await frame();
  await page.waitForTimeout(400);
  expect(await frame()).toBe(stopped);

  // ----- cut in two, and shortened by its end: what follows closes up
  await page.keyboard.press("ArrowUp");
  await page.keyboard.press("ArrowUp");
  for (let n = 0; n < 6; n++) await page.keyboard.press("Shift+ArrowRight");
  await page.getByTestId("cut-here").click();
  await expect(all).toHaveCount(lengths.length + 1);
  expect((await pieces(page)).slice(0, 2)).toEqual(["60@0", `${lengths[0]! - 60}@60`]);
  await page.getByTestId("remove-picked").click(); // the second half
  await expect(all).toHaveCount(lengths.length);
  expect((await pieces(page)).slice(0, 2)).toEqual(["60@0", `${lengths[1]}@60`]);

  // ----- cut where the gesture is over, as Claude saw it
  await all.nth(0).click();
  const { action_end_s, asset } = first.takes.find(
    (t) => t.asset.id === first.edit.pieces[0]!.asset_id,
  )!;
  expect(action_end_s).toBeGreaterThan(0);
  await expect(page.getByTestId("gesture-note")).toContainText("avant cette coupe");
  await page.getByTestId("cut-on-gesture").click();
  await expect(page.getByTestId("gesture-note")).toContainText("quand le geste est fini");
  const kept = Number((await pieces(page))[0]!.split("@")[0]);
  expect(kept / 24).toBeGreaterThan(action_end_s!);
  expect(kept / 24).toBeLessThan(asset.duration_ms! / 1000);
  await page.keyboard.press("Control+z");
  expect((await pieces(page))[0]).toBe("60@0");

  // ----- lengthened beyond its clip: it is said, and can be slowed down instead
  await all.nth(0).click();
  await page.getByTestId("length").fill("9");
  await page.keyboard.press("Enter");
  await expect.poll(async () => (await pieces(page))[0]).toBe("216@0");
  await expect(page.getByTestId("held")).toBeVisible();
  await page.getByTestId("slow-to-fill").click();
  await expect(page.getByTestId("held")).toHaveCount(0);

  // ----- by the mouse: an edge, then the whole shot carried to the front
  const before = await pieces(page);
  await pull(page, all.nth(1), "end", -30);
  const shorter = await pieces(page);
  expect(Number(shorter[1]!.split("@")[0])).toBeLessThan(Number(before[1]!.split("@")[0]));
  const from = (await all.nth(1).boundingBox())!;
  const to = (await all.nth(0).boundingBox())!;
  await page.mouse.move(from.x + from.width / 2, from.y + 40);
  await page.mouse.down();
  await page.mouse.move(to.x + 8, from.y + 40, { steps: 8 });
  await page.mouse.up();
  await expect.poll(async () => (await pieces(page))[1]).toMatch(/^216@/);
  await page.keyboard.press("Escape");
  await page.getByTestId("ruler").click({ position: { x: 3, y: 8 } });
  await like(page, clips[1]!);

  // ----- a step back, and forth again
  const carried = await pieces(page);
  await page.getByTestId("undo").click();
  expect(await pieces(page)).toEqual(shorter);
  await page.getByTestId("redo").click();
  expect(await pieces(page)).toEqual(carried);

  // ----- the colours of a shot brought to those of the one before it, as much as wanted
  await all.nth(1).click();
  await like(page, clips[0]!);
  await page.getByTestId("match-near").click();
  await expect(page.getByTestId("match-note")).toContainText("Accordé à", { timeout: 20_000 });
  await expect(page.getByTestId("match-strength")).toHaveValue("0.6");
  const apart = (a: RGB, b: RGB) => Math.hypot(...a.map((v, n) => v - b[n]!));
  await expect
    .poll(async () => apart(await onScreen(page), clips[1]!) / apart(clips[0]!, clips[1]!))
    .toBeLessThan(0.95); // two colours far apart: it stops before the end
  await page.getByTestId("match-strength").fill("0");
  await like(page, clips[0]!);
  await page.getByTestId("match-strength").fill("0.6");
  await expect.poll(async () => apart(await onScreen(page), clips[0]!)).toBeGreaterThan(15);
  const matched = await onScreen(page);
  // The other way round: the shots of the place follow this one, and that is taken back.
  await page.getByTestId("match-place").click();
  await expect(page.getByTestId("match-note")).toContainText("à celui-ci", { timeout: 20_000 });
  await page.getByTestId("undo").click();
  await expect(page.getByTestId("match-note")).toHaveCount(0);
  await page.getByTestId("ruler").click({ position: { x: 3, y: 8 } });

  // ----- an image, a sound and a title of their own
  await page.getByRole("tab", { name: "Médias" }).click();
  const RED: RGB = [200, 30, 40];
  await page.getByTestId("import-file").setInputFiles({
    name: "carton.png",
    mimeType: "image/png",
    buffer: solidPng(540, 960, RED),
  });
  await page.getByTestId("shelf-file").filter({ hasText: "carton" }).click({ timeout: 20_000 });
  await expect(all).toHaveCount(lengths.length + 1);
  await expect.poll(async () => (await pieces(page))[0]).toMatch(/@0$/);
  await expect(all.first()).toContainText("carton");
  await like(page, RED, 6);
  await page.getByRole("tab", { name: "Sons" }).click();
  await page.getByTestId("import-file").setInputFiles({
    name: "musique.wav",
    mimeType: "audio/wav",
    buffer: tone(4),
  });
  await page.getByTestId("shelf-file").filter({ hasText: "musique" }).click({ timeout: 20_000 });
  await expect(page.getByTestId("sound")).toHaveCount(1);
  await page.getByRole("tab", { name: "Titres" }).click();
  await page.getByTestId("shelf-written").first().click();
  await page.getByTestId("title-text").fill("La lettre");
  await expect(page.getByTestId("film-title")).toHaveText("La lettre");
  await expect(page.getByTestId("save-state")).toHaveAttribute("data-status", "saved", {
    timeout: 10_000,
  });
  await page.screenshot({ path: info.outputPath("table.png") });

  // ----- closed and opened again, everything is there; the film has not moved
  const made = await pieces(page);
  await page.reload();
  await expect(all).toHaveCount(made.length, { timeout: 30_000 });
  expect(await pieces(page)).toEqual(made);
  const waiting = await get<Montage>(page, `/episodes/${id}/montage`);
  expect([waiting.version, waiting.draft]).toEqual([0, true]);
  expect(waiting.cuts.map((c) => Math.round(c.seconds * 24))).toEqual(lengths);

  // ----- used: the studio makes that film
  await page.getByTestId("use-montage").click();
  await expect(page.getByTestId("is-film")).toBeVisible({ timeout: 20_000 });
  await page.getByTestId("is-film").getByRole("link").click();
  const watched = page.getByTestId("montage-film");
  await expect(page.getByTestId("montage-version")).toContainText("version 1");
  const seconds = made.reduce((sum, p) => sum + Number(p.split("@")[0]), 0) / 24;
  await expect
    .poll(
      async () => {
        const now = await get<Montage>(page, `/episodes/${id}/montage`);
        return now.openings.find((o) => o.key === "direct")?.preview?.duration_ms ?? 0;
      },
      { timeout: 90_000 },
    )
    .toBeGreaterThan(seconds * 1000 - 120);
  const film = await get<Montage>(page, `/episodes/${id}/montage`);
  expect([film.version, film.draft]).toEqual([1, false]);
  expect(film.seconds).toBeCloseTo(seconds, 2);
  expect(
    film.cuts.map((c) => `${Math.round(c.seconds * 24)}@${Math.round(c.start_s * 24)}`),
  ).toEqual(made);
  expect(film.cuts[0]!.shot_id).toBeNull();
  const bytes = await fetchBytes(page, content(film.openings[0]!.preview!.id));
  const at = async (n: number) =>
    (await videoFrame(page, bytes, film.cuts[n]!.start_s + film.cuts[n]!.seconds / 2)).centre;
  expect(closeTo(await at(0), RED, 12), String(await at(0))).toBe(true);
  expect(closeTo(await at(1), clips[1]!, 14), String(await at(1))).toBe(true);
  expect(closeTo(await at(2), matched, 14), `${await at(2)} for ${matched}`).toBe(true);
  await expect(watched).toBeVisible({ timeout: 60_000 });
  await expect(page.getByTestId("cut")).toHaveCount(made.length);
  await page.screenshot({ path: info.outputPath("film.png") });

  // ----- the montage of the studio can be taken up again, and that can be undone
  await page.getByTestId("open-table").click();
  await page.getByTestId("versions").click();
  await expect(page.getByTestId("version")).toHaveCount(2);
  await page
    .getByTestId("version")
    .filter({ hasText: "Montage du studio" })
    .getByRole("button")
    .click();
  await expect(all).toHaveCount(lengths.length);
  await page.getByTestId("undo").click();
  expect(await pieces(page)).toEqual(made);
  await expect(page.getByTestId("is-film")).toBeVisible();

  // ----- published, it can still be cut: its files are made again, and it is said first
  await expect
    .poll(async () => (await get<{ waits: string }>(page, `/episodes/${id}`)).waits, {
      timeout: 60_000,
    })
    .toBe("final_gate");
  await post(page, `/episodes/${id}/gates/final`, { decision: "approve" });
  type File = { key: string; asset: Asset };
  const direct = async () => {
    const now = await get<{ released: boolean; files: File[] }>(page, `/episodes/${id}/montage`);
    return now.released ? now.files.find((f) => f.key === "direct")?.asset : undefined;
  };
  await expect.poll(async () => (await direct())?.id, { timeout: 90_000 }).toBeTruthy();
  const published = (await direct())!;
  await page.reload();
  await all.first().click({ timeout: 30_000 });
  await page.keyboard.press("Delete");
  await expect(all).toHaveCount(made.length - 1);
  await page.getByTestId("use-montage").click();
  await expect(page.getByText("Une vidéo déjà partie vers un réseau")).toBeVisible();
  await page.getByTestId("use-montage-confirm").click();
  await expect(page.getByTestId("is-film")).toContainText("Voir ses fichiers", { timeout: 20_000 });
  await expect
    .poll(async () => (await direct())?.duration_ms ?? Infinity, { timeout: 90_000 })
    .toBeLessThan(published.duration_ms - 500);
  expect((await get<{ status: string }>(page, `/episodes/${id}`)).status).toBe("published");
});

/** A sound of `seconds`, 440 Hz, mono, 16 bits. */
function tone(seconds: number): Buffer {
  const rate = 24_000;
  const data = Buffer.alloc(rate * seconds * 2);
  for (let n = 0; n < rate * seconds; n++)
    data.writeInt16LE(Math.round(9000 * Math.sin((2 * Math.PI * 440 * n) / rate)), n * 2);
  const head = Buffer.alloc(44);
  head.write("RIFF", 0);
  head.writeUInt32LE(36 + data.length, 4);
  head.write("WAVEfmt ", 8);
  head.writeUInt32LE(16, 16);
  head.writeUInt16LE(1, 20);
  head.writeUInt16LE(1, 22);
  head.writeUInt32LE(rate, 24);
  head.writeUInt32LE(rate * 2, 28);
  head.writeUInt16LE(2, 32);
  head.writeUInt16LE(16, 34);
  head.write("data", 36);
  head.writeUInt32LE(data.length, 40);
  return Buffer.concat([head, data]);
}
