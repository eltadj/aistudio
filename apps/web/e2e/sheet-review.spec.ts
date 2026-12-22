import { type Locator, type Page, expect, test } from "@playwright/test";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
import { login } from "./helpers";
import { closeTo, fetchBytes, pixels } from "./media";

// ST-25, from the creator's real test (« on ne peut pas en valider plus de trois », « je ne
// comprends pas comment valider », « refaire ne marche pas »): a sheet of twelve images is
// validated and made again, by clicks only. The exploration goes past one page of the gallery's
// feed, which is where the validated images used to disappear.

const IMAGES = 12; // six views, six expressions
const TOLERANCE = 16;

interface Generation {
  id: string;
  sheet: { set: string; cells: { key: string }[] } | null;
  outputs: { id: string; asset: { id: string } }[];
}

async function call<T>(page: Page, method: "post" | "get", path: string, data?: unknown) {
  const r = await page.request[method](`/api/v1${path}`, {
    ...(data === undefined ? {} : { data }),
    headers: { "Idempotency-Key": crypto.randomUUID() },
  });
  expect(r.ok(), `${path}: ${await r.text()}`).toBe(true);
  return (await r.json()) as T;
}

/** A character with its concept chosen and its sheet made, through the API; the sheet open. */
async function sheetReady(
  page: Page,
): Promise<{ id: string; entity: string; otherConcept: string }> {
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
  const slug = `planche-${Date.now().toString(36)}${Math.floor(Math.random() * 1296).toString(36)}`;
  const universe = await call<{ id: string }>(page, "post", "/universes", { slug, name: slug });
  const x = await call<{ id: string; entity_id: string }>(
    page,
    "post",
    `/universes/${universe.id}/explorations`,
    { kind: "character", title: "Arthur" },
  );
  const concept = await call<Generation>(page, "post", "/generations", {
    exploration_id: x.id,
    spec_draft: {
      ir_version: "1",
      media: "image",
      operator: "generate",
      backend_id: "fake.image",
      prompt: "Un gardien de nuit au manteau jaune",
      params: { size: "1024x1536" },
      n_outputs: 2,
    },
  });
  const made = async () =>
    (await call<Generation>(page, "get", `/generations/${concept.id}`)).outputs;
  await expect.poll(async () => (await made()).length, { timeout: 30_000 }).toBe(2);
  await call(page, "post", `/explorations/${x.id}/concept`, { output_id: (await made())[0]!.id });
  await call(page, "post", `/explorations/${x.id}/character-sheet`, {
    backend_id: "fake.image",
    sets: [{ set: "views" }, { set: "expressions" }],
    confirm_usd: 5,
  });
  await page.goto(`/u/${slug}/lab/${x.id}?step=7`);
  await expect(page.locator('[data-testid="sheet-cell"][data-state="done"]')).toHaveCount(IMAGES, {
    timeout: 90_000,
  });
  return { id: x.id, entity: x.entity_id, otherConcept: (await made())[1]!.id };
}

/** The colour on screen: each fake image has its own. */
async function colour(page: Page, img: Locator) {
  const src = (await img.getAttribute("src"))!;
  return (await pixels(page, await fetchBytes(page, src), "centre")).colours[0]!;
}

/** The images of the character's validated references, from the server. */
async function references(page: Page, entity: string): Promise<string[]> {
  const { items } = await call<{ items: { status: string; source_output_id: string }[] }>(
    page,
    "get",
    `/entities/${entity}/capsule`,
  );
  return items
    .filter((i) => i.status === "approved")
    .map((i) => i.source_output_id)
    .sort();
}

const approved = (page: Page) =>
  page.locator('[data-testid="sheet-cell"][data-reference="approved"]');

test("validated images stay whatever is made again, and the whole sheet can be validated", async ({
  page,
}) => {
  test.setTimeout(240_000);
  const { entity } = await sheetReady(page);
  const stage = page.getByTestId("cell-stage");

  // « Valider » is in sight without scrolling, above the bar of the journey.
  const button = (await stage.getByTestId("stage-approve").boundingBox())!;
  const bar = (await page.getByTestId("next-done").boundingBox())!;
  expect(button.y + button.height).toBeLessThan(bar.y);
  // Each small image has its check, without hovering.
  await expect(page.getByTestId("cell-validate")).toHaveCount(IMAGES);
  expect(
    await page
      .getByTestId("cell-validate")
      .first()
      .evaluate((e) => getComputedStyle(e).opacity),
  ).toBe("1");

  // Three validated from the large image: it moves on to the next one each time.
  const shown: Record<string, [number, number, number]> = {};
  for (const key of ["front", "three_quarter_left", "three_quarter_right"]) {
    await expect(stage).toHaveAttribute("data-key", key);
    shown[key] = await colour(page, stage.getByTestId("cell-stage-image"));
    await stage.getByTestId("stage-approve").click();
    await expect(stage).not.toHaveAttribute("data-key", key);
  }
  await expect(approved(page)).toHaveCount(3);
  const three = await references(page, entity);
  expect(three).toHaveLength(3);

  // The nine others made again, twice: 1 + 12 + 9 + 9 generations.
  for (const versions of [2, 3]) {
    await expect(page.getByTestId("relaunch-unkept")).toContainText("9 non validées");
    await page.getByTestId("relaunch-unkept").click();
    await expect(
      page.locator(`[data-testid="sheet-cell"][data-versions="${versions}"][data-state="done"]`),
    ).toHaveCount(9, { timeout: 90_000 });
  }
  // The three validated are still there, with their image, now and after a reload.
  for (const reload of [false, true]) {
    if (reload) await page.reload();
    await expect(approved(page)).toHaveCount(3);
    await expect(page.getByTestId("sheet-kept")).toHaveText("3");
    await expect(page.getByTestId("next-done")).toHaveText("3 images validées sur 12");
    for (const [key, expected] of Object.entries(shown)) {
      const img = page.locator(`[data-testid="sheet-cell"][data-key="${key}"] img`);
      await expect(img).toBeVisible();
      expect(closeTo(await colour(page, img), expected, TOLERANCE), key).toBe(true);
    }
  }

  // One gesture for the rest.
  await expect(page.getByTestId("validate-all")).toHaveText("Tout valider (9)");
  await page.getByTestId("validate-all").click();
  // One request after the other: nine of them.
  await expect(approved(page)).toHaveCount(IMAGES, { timeout: 30_000 });
  await expect(page.getByTestId("sheet-kept")).toHaveText("12");
  await expect(page.getByTestId("next-done")).toHaveText("12 images validées sur 12");
  await expect(page.getByTestId("validate-all")).toHaveCount(0);
  await expect(page.getByTestId("relaunch-unkept")).toHaveCount(0);
  const ids = await page
    .getByTestId("sheet-cell")
    .evaluateAll((cells) => cells.map((c) => (c as HTMLElement).dataset.outputId!).sort());
  expect(await references(page, entity)).toEqual(ids);

  // « Ne plus valider » undoes it for good: neither kept nor a reference.
  const back = page.locator('[data-testid="sheet-cell"][data-key="back"]');
  await back.getByTestId("cell-select").click();
  await stage.getByTestId("stage-clear").click();
  await expect(approved(page)).toHaveCount(IMAGES - 1);
  await expect(back.getByTestId("cell-status")).toHaveText("à valider");
  expect(await references(page, entity)).toHaveLength(IMAGES - 1);
  await stage.getByTestId("stage-approve").click();
  await expect(approved(page)).toHaveCount(IMAGES);
});

test("a validated image made again: the new one is shown, one says which stays, a refusal is said", async ({
  page,
}) => {
  test.setTimeout(240_000);
  const { id, entity, otherConcept } = await sheetReady(page);
  const stage = page.getByTestId("cell-stage");
  const large = stage.getByTestId("cell-stage-image");
  const joy = page.locator('[data-testid="sheet-cell"][data-key="joy"]');
  await joy.getByTestId("cell-validate").click();
  await expect(joy).toHaveAttribute("data-reference", "approved");
  await joy.getByTestId("cell-select").click();
  await expect(stage).toHaveAttribute("data-key", "joy");
  await expect(stage).toContainText("Validée");
  const first = (await stage.getAttribute("data-output-id"))!;
  const before = await colour(page, large);

  /** « Refaire », until the new image is the one in large. */
  const again = async () => {
    const old = (await stage.getAttribute("data-output-id"))!;
    await stage.getByTestId("stage-regenerate").click();
    await expect(stage).not.toHaveAttribute("data-output-id", old, { timeout: 60_000 });
    await expect(stage).toHaveAttribute("data-key", "joy");
    await expect(stage.getByTestId("cell-fresh")).toBeVisible();
    await expect(joy.getByTestId("cell-status")).toHaveText("nouvelle version à voir");
    return (await stage.getAttribute("data-output-id"))!;
  };

  // The new image comes in large by itself; the former one is still the validated one. (From
  // the other concept: a fake makes the same picture again from the same request.)
  await call(page, "post", `/explorations/${id}/concept`, { output_id: otherConcept });
  await page.reload();
  await joy.getByTestId("cell-select").click();
  await expect(stage).toHaveAttribute("data-output-id", first);
  await again();
  expect(closeTo(await colour(page, large), before, 4)).toBe(false);
  expect(await references(page, entity)).toEqual([first]);
  // The eleven others, and this one again.
  await expect(page.getByTestId("next-left")).toHaveText(/^Reste à valider : .* et 9 autres\.$/);
  // « Garder l’ancienne »: back to it, for good.
  await stage.getByTestId("stage-keep-former").click();
  await expect(joy.getByTestId("cell-status")).toHaveCount(0);
  await page.reload();
  await expect(joy).toHaveAttribute("data-output-id", first);
  await expect(joy.getByTestId("cell-status")).toHaveCount(0);
  await joy.getByTestId("cell-select").click();
  await expect(stage).toHaveAttribute("data-output-id", first);

  // Made again and validated: it takes the place of the former one among the references.
  const third = await again();
  await expect(stage.getByTestId("cell-version")).toHaveCount(3);
  await stage.getByTestId("stage-approve").click();
  await expect(joy).toHaveAttribute("data-output-id", third);
  await expect(joy).toHaveAttribute("data-reference", "approved");
  expect(await references(page, entity)).toEqual([third]);

  // An earlier version is looked at in large without changing anything, then taken.
  await joy.getByTestId("cell-select").click();
  await stage.locator(`[data-testid="cell-version"][data-output-id="${first}"]`).click();
  await expect(stage).toHaveAttribute("data-output-id", first);
  expect(await references(page, entity)).toEqual([third]);
  await stage.getByTestId("stage-approve").click();
  await expect(joy).toHaveAttribute("data-output-id", first);
  expect(await references(page, entity)).toEqual([first]);

  // Refused: said on the image itself, which stays; the buttons work again.
  await page.route("**/character-sheet", (route) =>
    route.fulfill({
      status: 402,
      contentType: "application/problem+json",
      body: JSON.stringify({
        type: "/problems/budget_exceeded",
        title: "Budget exceeded",
        status: 402,
        code: "budget_exceeded",
        detail: "Le plafond du jour est atteint",
      }),
    }),
  );
  await joy.getByTestId("cell-select").click();
  await stage.getByTestId("stage-regenerate").click();
  await expect(stage.getByTestId("cell-note")).toContainText("L’image n’est pas partie");
  await expect(stage.getByTestId("cell-note")).toContainText("Le plafond du jour est atteint");
  await expect(stage).toHaveAttribute("data-output-id", first);
  await expect(stage.getByTestId("stage-regenerate")).toBeEnabled();
});

test.describe("on a tablet", () => {
  test.use({ viewport: { width: 820, height: 1180 }, hasTouch: true });

  test("a tap on a small image brings the large one in sight, with its buttons", async ({
    page,
  }) => {
    test.setTimeout(120_000);
    await sheetReady(page);
    const fear = page.locator('[data-testid="sheet-cell"][data-key="fear"]');
    await fear.scrollIntoViewIfNeeded();
    await fear.getByTestId("cell-select").tap();
    const stage = page.getByTestId("cell-stage");
    await expect(stage).toHaveAttribute("data-key", "fear");
    await expect(stage.getByTestId("cell-stage-image")).toBeInViewport();
    await expect(stage.getByTestId("stage-approve")).toBeInViewport();
    await stage.getByTestId("stage-approve").tap();
    await expect(fear).toHaveAttribute("data-reference", "approved");
  });
});
