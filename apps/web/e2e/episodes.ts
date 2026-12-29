import { expect, type Page } from "@playwright/test";

// Episodes and canon made through the API, for the specs that start from there.

export async function get<T>(page: Page, path: string): Promise<T> {
  const r = await page.request.get(`/api/v1${path}`);
  expect(r.ok(), `${path}: ${await r.text()}`).toBe(true);
  return (await r.json()) as T;
}
export async function post<T>(page: Page, path: string, data: object = {}): Promise<T> {
  const r = await page.request.post(`/api/v1${path}`, {
    data,
    headers: { "Idempotency-Key": crypto.randomUUID() },
  });
  expect(r.ok(), `${path}: ${await r.text()}`).toBe(true);
  return (await r.json()) as T;
}

/** The approved images of the demo universe: as many different pictures. */
export async function pictures(page: Page): Promise<string[]> {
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

export const AT = { ir_version: "1", episode: 0, scene: 0, beat: 0, shot: 0 };

/** A character or a place with one official image, proposed for the canon. */
export async function proposed(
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
export async function episodeAt(page: Page, universe: string, intent: string, stop: string) {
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
  if (stop === "storyboard") return id;
  await launch("storyboard");
  await until("animatic_gate");
  if (stop === "animatic_gate") return id;
  await approve("animatic");
  await until("clips");
  if (stop === "clips") return id;
  await launch("clips");
  await until("takes");
  return id;
}

/** A universe with someone and somewhere in its canon: what an episode needs. */
export async function castUniverse(page: Page, name: string) {
  const suffix = Date.now().toString(36);
  const slug = `${name}-${suffix}`;
  const { id } = await post<{ id: string }>(page, "/universes", {
    slug,
    name: `${name} ${suffix}`,
  });
  const images = await pictures(page);
  const zoe = await proposed(page, id, {
    kind: "character",
    name: "Zoé",
    slug: "zoe",
    image: images[0]!,
  });
  const lighthouse = await proposed(page, id, {
    kind: "location",
    name: "Le phare",
    slug: "le-phare",
    image: images[1]!,
  });
  for (const made of [lighthouse, zoe]) await post(page, `/change-sets/${made.change}/approve`);
  return { id, slug, images, zoe: zoe.entity };
}

/** Every take to look at is kept as it arrives, until the film can be put together. */
export async function keep(page: Page, id: string) {
  type Clips = { clips: { takes: { id: string; status: string }[] }[] };
  await expect
    .poll(
      async () => {
        const { clips } = await get<Clips>(page, `/episodes/${id}/clips`);
        const ready = clips.flatMap((c) => c.takes).filter((t) => t.status === "needs_review");
        for (const take of ready) {
          await post(page, "/reviews", { item_type: "take", item_id: take.id, verdict: "accept" });
        }
        return (await get<{ status: string }>(page, `/episodes/${id}`)).status;
      },
      { timeout: 120_000 },
    )
    .toBe("final_review");
}

/** From the storyboard to a film whose every clip is kept. */
export async function filmed(page: Page, id: string) {
  const until = (waits: string) =>
    expect
      .poll(async () => (await get<{ waits: string }>(page, `/episodes/${id}`)).waits, {
        timeout: 120_000,
      })
      .toBe(waits);
  await post(page, `/episodes/${id}/steps/storyboard`, { confirm_usd: 50 });
  await until("animatic_gate");
  await post(page, `/episodes/${id}/gates/animatic`, { decision: "approve", confirm_usd: 50 });
  await until("clips");
  await post(page, `/episodes/${id}/steps/clips`, { confirm_usd: 50 });
  await keep(page, id);
}
