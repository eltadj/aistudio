import { expect, test, type Page } from "@playwright/test";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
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

async function get<T>(page: Page, path: string): Promise<T> {
  const r = await page.request.get(`/api/v1${path}`);
  expect(r.ok(), `${path}: ${await r.text()}`).toBe(true);
  return (await r.json()) as T;
}
async function post<T>(page: Page, path: string, data: object = {}): Promise<T> {
  const r = await page.request.post(`/api/v1${path}`, {
    data,
    headers: { "Idempotency-Key": crypto.randomUUID() },
  });
  expect(r.ok(), `${path}: ${await r.text()}`).toBe(true);
  return (await r.json()) as T;
}

/** The approved images of the demo universe: as many different pictures. */
async function pictures(page: Page): Promise<string[]> {
  const { items: universes } = await get<{ items: { id: string; slug: string }[] }>(
    page,
    "/universes?limit=200",
  );
  const demo = universes.find((u) => u.slug === "moon-laundromat")!.id;
  const { items } = await get<{ items: { id: string; name: string }[] }>(
    page,
    `/universes/${demo}/entities?limit=50`,
  );
  const mira = items.find((e) => e.name === "Mira")!;
  const board = await get<{ items: { asset: { id: string }; status: string }[] }>(
    page,
    `/entities/${mira.id}/capsule?limit=50`,
  );
  return board.items.filter((i) => i.status === "approved").map((i) => i.asset.id);
}

const AT = { ir_version: "1", episode: 0, scene: 0, beat: 0, shot: 0 };

/** A character or a place with one official image, proposed for the canon. */
async function proposed(
  page: Page,
  universe: string,
  who: { kind: string; name: string; slug: string; image: string },
) {
  const { entity } = await post<{ entity: { id: string } }>(page, `/universes/${universe}/drafts`, {
    kind: who.kind,
    name: who.name,
  });
  const named = await page.request.patch(`/api/v1/entities/${entity.id}`, {
    data: { slug: who.slug },
  });
  expect(named.ok(), await named.text()).toBe(true);
  await post(page, `/entities/${entity.id}/capsule`, {
    asset_id: who.image,
    role: who.kind === "location" ? "plate" : "anchor",
    approve: true,
  });
  const made = await post<{ change_set: { id: string } }>(page, `/entities/${entity.id}/canonize`, {
    branch: "main",
    at: AT,
  });
  return { entity: entity.id, change: made.change_set.id };
}

/** An episode taken by the studio to where it waits for this. */
async function episodeAt(page: Page, universe: string, intent: string, stop: string) {
  const { id } = await post<{ id: string }>(page, `/universes/${universe}/episodes`, { intent });
  const until = (waits: string) =>
    expect
      .poll(
        async () => {
          const now = await get<{ waits: string; doing: string | null }>(page, `/episodes/${id}`);
          return now.doing ?? now.waits;
        },
        { timeout: 90_000 },
      )
      .toBe(waits);
  const launch = (step: string) => post(page, `/episodes/${id}/steps/${step}`, { confirm_usd: 50 });
  const approve = (gate: string) =>
    post(page, `/episodes/${id}/gates/${gate}`, { decision: "approve", confirm_usd: 50 });
  await launch("script");
  await until("script_gate");
  if (stop === "script_gate") return id;
  await approve("script");
  await until("storyboard");
  await launch("storyboard");
  await until("animatic_gate");
  if (stop === "animatic_gate") return id;
  await approve("animatic");
  await until("clips");
  await launch("clips");
  await until("takes");
  return id;
}

test("ten decisions of every kind, with the keyboard alone", async ({ page }, info) => {
  test.setTimeout(240_000);
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
  const suffix = Date.now().toString(36);
  const slug = `decisions-${suffix}`;
  const { id: universe } = await post<{ id: string }>(page, "/universes", {
    slug,
    name: `Décisions ${suffix}`,
  });
  const images = await pictures(page);
  expect(images.length).toBeGreaterThanOrEqual(3);

  // The canon an episode needs, approved; then two places that ask to enter it.
  const cast = [
    { kind: "character", name: "Zoé", slug: "zoe", image: images[0]! },
    { kind: "location", name: "Le phare", slug: "le-phare", image: images[1]! },
  ];
  const [zoe] = [
    await proposed(page, universe, cast[0]!),
    await proposed(page, universe, cast[1]!).then(async (made) => {
      await post(page, `/change-sets/${made.change}/approve`);
      return made;
    }),
  ];
  await post(page, `/change-sets/${zoe!.change}/approve`);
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
    await post(page, `/entities/${zoe!.entity}/capsule`, {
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
  await expect(page.getByTestId("canon-proposal").locator("img")).toHaveCount(1);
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
    `/entities/${zoe!.entity}/capsule?limit=50&status=approved&status=retired&status=candidate`,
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
