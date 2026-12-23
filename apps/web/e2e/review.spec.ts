import { expect, test } from "@playwright/test";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
import { castUniverse, episodeAt, get, post, proposed } from "./episodes";
import { login } from "./helpers";
import { fetchBytes, videoFrame } from "./media";

// M7-01: ten decisions of every kind, one queue, the keyboard alone. The studio's work before
// (three episodes, an Autopilot, places and images to judge) is done through the API.

interface Item {
  id: string;
  kind: "gate" | "autopilot" | "take" | "canon" | "reference";
  gate?: string;
}
interface Queue {
  items: Item[];
  counts: Record<Item["kind"], number>;
}

test("ten decisions of every kind, with the keyboard alone", async ({ page }, info) => {
  test.setTimeout(240_000);
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
  // The canon an episode needs, approved; then two places that ask to enter it.
  const { id: universe, slug, images, zoe } = await castUniverse(page, "decisions");
  expect(images.length).toBeGreaterThanOrEqual(3);
  await Promise.all([
    episodeAt(page, universe, "Zoé allume le phare", "takes"),
    episodeAt(page, universe, "Zoé trouve une carte", "animatic_gate"),
    episodeAt(page, universe, "Zoé attend un bateau", "script_gate"),
  ]);
  const quay = await proposed(page, universe, {
    kind: "location",
    name: "Le quai",
    slug: "le-quai",
    image: images[2]!,
  });
  const cave = await proposed(page, universe, {
    kind: "location",
    name: "La grotte",
    slug: "la-grotte",
    image: images[1]!,
  });
  for (const [i, role] of ["view", "expression", "detail", "outfit"].entries()) {
    await post(page, `/entities/${zoe}/capsule`, {
      asset_id: images[i % images.length]!,
      role,
    });
  }
  // One action allowed: the Autopilot stops after it.
  const { id: exploration } = await post<{ id: string }>(
    page,
    `/universes/${universe}/explorations`,
    {
      kind: "character",
      title: "Le gardien",
      brief: {
        prompt: {
          ir_version: "1",
          segments: [
            { kind: "text", text: "Un vieux gardien de phare, pull marin, barbe blanche." },
          ],
        },
      },
    },
  );
  await post(page, `/explorations/${exploration}/autopilot`, { budget_usd: "5", max_steps: 1 });
  const path = `/review-queue?universe_id=${universe}`;
  await expect
    .poll(async () => (await get<Queue>(page, path)).items.length, { timeout: 60_000 })
    .toBeGreaterThanOrEqual(10);
  const { items: waiting } = await get<Queue>(page, path);
  // What holds the studio back comes first.
  expect(waiting.map((i) => i.kind)).toEqual([
    ...["gate", "gate", "autopilot"],
    ...waiting.filter((i) => i.kind === "take").map(() => "take"),
    ...["canon", "canon", "reference", "reference", "reference", "reference"],
  ]);

  await page.goto(`/inbox?universe=${slug}`);
  const shown = page.getByTestId("review-item").or(page.getByTestId("review-panel"));
  const isShown = (id: string) =>
    expect(shown).toHaveAttribute("data-item-id", id, { timeout: 15_000 });
  const keys = page.keyboard;
  const shot = async (name: string) => {
    const file = info.outputPath(`review-${name}.png`);
    await page.screenshot({ path: file });
    await info.attach(name, { path: file, contentType: "image/png" });
  };
  let decided = 0;

  // The two gates of the episodes, whichever came first.
  for (const { id } of waiting.filter((i) => i.kind === "gate")) {
    await isShown(id);
    await expect(page.getByTestId("approve-gate")).toBeEnabled({ timeout: 15_000 });
    const film = page.getByTestId("review-film");
    if (await film.count()) {
      const bytes = await fetchBytes(page, (await film.getAttribute("src"))!);
      expect((await videoFrame(page, bytes, 0.1)).durationS).toBeGreaterThan(5);
      await shot("animatique");
    } else {
      await expect(page.getByTestId("script-outline")).toContainText("Zoé");
      await shot("script");
    }
    await keys.press("a");
    decided++;
  }

  // The Autopilot: ten more actions, said on the button.
  const stop = waiting.find((i) => i.kind === "autopilot")!;
  await isShown(stop.id);
  await expect(page.getByTestId("answer-stop")).toContainText(
    "Autoriser 10 actions de plus et continuer",
  );
  await shot("autopilot");
  await keys.press("a");
  decided++;

  // The clips: the first one set aside with a reason, after a look; any other is kept.
  const takes = waiting.filter((i) => i.kind === "take");
  for (const [i, { id }] of takes.entries()) {
    await isShown(id);
    const film = page.getByTestId("review-film");
    await expect(film).toBeVisible();
    await expect
      .poll(() => film.evaluate((v: HTMLVideoElement) => v.readyState), { timeout: 15_000 })
      .toBeGreaterThanOrEqual(2);
    await film.evaluate((v: HTMLVideoElement) => v.pause());
    const at = () => film.evaluate((v: HTMLVideoElement) => v.currentTime);
    const before = await at();
    await keys.press("ArrowRight");
    await expect.poll(at).toBeGreaterThan(before);
    await keys.press(" ");
    await expect.poll(() => film.evaluate((v: HTMLVideoElement) => v.paused)).toBe(false);
    if (i === 0) {
      await keys.press("r");
      await expect(page.getByTestId("reject-reasons")).toBeVisible();
      await shot("clip");
      await keys.press("7");
    } else {
      await keys.press("a");
    }
    decided++;
  }

  // The canon: one place enters, the other is refused.
  await isShown(quay.change);
  // Its face beside its name, and the official image the version would bring, once loaded.
  const pictures = page.getByTestId("canon-proposal").locator("img");
  await expect(pictures).toHaveCount(2);
  await expect
    .poll(() =>
      pictures.evaluateAll((all) =>
        all.every((i) => (i as HTMLImageElement).complete && (i as HTMLImageElement).naturalWidth),
      ),
    )
    .toBeTruthy();
  await shot("canon");
  await keys.press("a");
  decided++;
  await isShown(cave.change);
  await keys.press("r");
  await keys.press("2");
  decided++;

  // The references: skipped, come back to, approved, refused, made official (asked twice).
  const refs = waiting.filter((i) => i.kind === "reference").map((i) => i.id);
  await isShown(refs[0]!);
  await keys.press("j");
  await isShown(refs[1]!);
  await keys.press("k");
  await isShown(refs[0]!);
  await shot("reference");
  await keys.press("a");
  await isShown(refs[1]!);
  await keys.press("r");
  await keys.press("1");
  await isShown(refs[2]!);
  await keys.press("Shift+A");
  await expect(page.getByTestId("anchor-confirm")).toBeVisible();
  await keys.press("Enter");
  await isShown(refs[3]!);
  // « Refaire une zone »: the viewer opens ready to draw; Escape twice comes back.
  await keys.press("e");
  await expect(page.getByTestId("zone-layer")).toBeVisible();
  await expect(async () => {
    await keys.press("Escape");
    await expect(page.getByRole("dialog")).toHaveCount(0, { timeout: 1_000 });
  }).toPass({ timeout: 15_000 });
  await keys.press("a");
  decided += refs.length;
  expect(decided).toBeGreaterThanOrEqual(10);

  // Every one of them left the queue, with the decision taken.
  await expect
    .poll(async () => {
      const left = (await get<Queue>(page, path)).items.map((i) => i.id);
      return waiting.filter((i) => i.kind !== "autopilot" && left.includes(i.id));
    })
    .toEqual([]);
  const board = await get<{ items: { id: string; status: string; is_anchor: boolean }[] }>(
    page,
    `/entities/${zoe}/capsule?limit=50&status=approved&status=retired&status=candidate`,
  );
  const state = (id: string) => {
    const item = board.items.find((i) => i.id === id)!;
    return `${item.status}${item.is_anchor ? ", officielle" : ""}`;
  };
  expect(refs.map(state)).toEqual(["approved", "retired", "approved, officielle", "approved"]);
  const status = async (id: string) =>
    (await get<{ status: string }>(page, `/change-sets/${id}`)).status;
  expect([await status(quay.change), await status(cave.change)]).toEqual(["applied", "rejected"]);
  const take = await get<{ status: string }>(page, `/takes/${takes[0]!.id}`);
  expect(take.status).toBe("rejected");
});
