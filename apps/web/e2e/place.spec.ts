import { expect, test, type Locator, type Page } from "@playwright/test";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
import { chooseUniverse, login } from "./helpers";
import { type RGB, closeTo, fetchBytes, fingerprintColour, fingerprintText, pixels } from "./media";

// The guided journey "Nouveau lieu" (ST-20), from its description to the canon and a scene: in
// a universe made for the run, with the real API, the Lab worker and storage
// (scripts/e2e_api.py). Claude answers from the FakeLLM (a laundromat's profile, four
// directions); fake.image paints a fingerprint of its prompt and first reference, so each
// picture shown is checked to be the one its request made.

const THUMB_TOLERANCE = 8;

interface Detail {
  id: string;
  request: {
    prompt: string;
    instruction?: string;
    references: { sha256: string; role: string }[];
  };
  outputs: { id: string; asset: { id: string; sha256: string } }[];
  sheet: { set: string; cells: { key: string; label: string }[] } | null;
}

async function api<T>(page: Page, path: string): Promise<T> {
  const response = await page.request.get(path);
  expect(response.ok(), path).toBe(true);
  return (await response.json()) as T;
}

/** The exploration's generations with their exact request, newest first. */
async function generations(page: Page, explorationId: string): Promise<Detail[]> {
  const { items } = await api<{ items: { id: string }[] }>(
    page,
    `/api/v1/generations?exploration_id=${explorationId}&limit=50`,
  );
  return Promise.all(items.map((g) => api<Detail>(page, `/api/v1/generations/${g.id}`)));
}

async function shownColour(page: Page, img: Locator): Promise<RGB> {
  const { colours } = await pixels(
    page,
    await fetchBytes(page, (await img.getAttribute("src"))!),
    "centre",
  );
  return colours[0]!;
}

const step = (page: Page, key: string) =>
  expect(page.getByTestId("journey-rail").locator('[aria-current="step"]')).toHaveAttribute(
    "data-key",
    key,
  );

test("Nouveau lieu, from its description to a scene: permanent features, four directions that differ and one image each, the concept, its perspectives and a fixed element named, all approved into a complete capsule, the canon, then a scene that mentions it", async ({
  page,
}) => {
  test.setTimeout(240_000);
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
  const suffix = `${Date.now().toString(36)}${Math.floor(Math.random() * 1296).toString(36)}`;
  const universe = { slug: `quartier-${suffix}`, name: `Quartier ${suffix}` };
  const created = await page.request.post("/api/v1/universes", {
    data: universe,
    headers: { "Idempotency-Key": crypto.randomUUID() },
  });
  expect(created.status(), await created.text()).toBe(201);
  await page.reload();
  await chooseUniverse(page, universe.name);

  // Décrire: a place's own words, its own rail (no voice).
  await page.getByTestId("home-new-location").click();
  await expect(page).toHaveURL(new RegExp(`/u/${universe.slug}/lab/[0-9a-f-]{36}\\?step=2$`));
  const explorationId = page.url().match(/lab\/([0-9a-f-]{36})/)![1]!;
  await expect(page.getByRole("heading", { name: "Décrivez le lieu" })).toBeVisible();
  await expect(page.getByTestId("journey-phases").locator("[data-phase]")).toHaveText([
    /Idée/,
    /Directions/,
    /Perspectives/,
    /Canon/,
  ]);
  await page.getByRole("textbox", { name: "Description" }).click();
  await page.keyboard.type("Une laverie automatique au bord du port, ouverte la nuit");
  await expect(page.getByTestId("brief-saved")).toHaveText("Enregistré", { timeout: 10_000 });
  // Every step says what is done and gives the next action.
  await expect(page.getByTestId("next-done")).toHaveText("Votre idée est enregistrée");
  await expect(page.getByTestId("journey-next")).toHaveText("Passer à la fiche");
  await page.getByTestId("journey-next").click();
  await step(page, "structure");

  // Structurer: the permanent features, no face nor personality.
  await page.getByTestId("structure").click();
  const card = page.getByTestId("profile-card");
  await expect(card.getByRole("textbox", { name: "Nom", exact: true })).toHaveValue(
    "La Lavomatique",
  );
  await expect(card).toContainText("Caractéristiques permanentes");
  await expect(card).toContainText("Architecture");
  await expect(card).not.toContainText("Visage");
  await expect(card.getByRole("textbox", { name: "Personnalité" })).toHaveCount(0);
  await page.getByTestId("profile-apply").click();
  await step(page, "concepts");

  // Concepts: four directions, one put aside; one image for each of the three others.
  await expect(page.getByTestId("propose-directions-cost")).toContainText("$");
  await page.getByTestId("propose-directions").click();
  const directions = page.getByTestId("direction");
  await expect(directions).toHaveCount(4);
  const prompts = await directions.locator('[lang="en"]').allTextContents();
  await directions.nth(2).getByRole("checkbox").uncheck();
  await expect(page.getByTestId("generate-directions")).toHaveText("Générer 3 directions");
  await expect(page.getByTestId("generate-directions")).toBeEnabled();
  await page.getByTestId("generate-directions").click();
  const outputs = page.getByTestId("output-card");
  await expect(outputs).toHaveCount(3, { timeout: 60_000 });
  // Launched directions are no longer kept: nothing is paid twice by a second click.
  await expect(page.getByTestId("generate-directions")).toBeDisabled();
  const concepts = await generations(page, explorationId);
  expect(concepts.map((g) => g.request.prompt).sort()).toEqual(
    [prompts[0]!, prompts[1]!, prompts[3]!].sort(),
  );
  expect(concepts.every((g) => g.outputs.length === 1)).toBe(true);
  expect(new Set(concepts.map((g) => g.outputs[0]!.asset.sha256)).size).toBe(3);

  // Comparer: the brick one becomes the concept.
  for (let i = 0; i < 2; i++) {
    await outputs.nth(i).getByTestId("compare-toggle").click();
    await expect(outputs.nth(i).getByTestId("compare-toggle")).toBeChecked();
  }
  await page.getByTestId("open-compare").click();
  await step(page, "compare");
  const pane = page.getByTestId("compare-pane").first();
  const conceptSha = (await pane.getByTestId("compare-image").getAttribute("data-sha256"))!;
  await pane.getByTestId("choose-concept").click();
  await step(page, "sheet");

  // Perspectives, lights and fixed elements, one of them named by the creator.
  await expect(
    page.getByRole("heading", { name: /Perspectives, éclairages et éléments fixes/ }),
  ).toBeVisible();
  const added = page.getByRole("textbox", { name: "Ajouter une case libre à Éléments fixes" });
  await added.fill("comptoir en zinc");
  await added.press("Enter");
  await expect(page.getByTestId("launch-sheet")).toBeEnabled();
  await page.getByTestId("launch-sheet").click();
  const done = page.locator('[data-testid="sheet-cell"][data-state="done"]');
  await expect(done).toHaveCount(12, { timeout: 90_000 });
  const made = (await generations(page, explorationId)).filter((g) => g.sheet);
  expect(made).toHaveLength(12);
  for (const g of made) {
    expect(g.request.references[0]!.sha256).toBe(conceptSha);
    expect(g.request.prompt).toContain("without any character");
    const img = page.locator(
      `[data-testid="sheet-cell"][data-output-id="${g.outputs[0]!.id}"] img`,
    );
    const text = fingerprintText(g.request.prompt, g.request.instruction ?? "");
    expect(
      closeTo(
        await shownColour(page, img.first()),
        fingerprintColour(text, conceptSha, 0),
        THUMB_TOLERANCE,
      ),
    ).toBe(true);
  }
  const zinc = made.find((g) => g.sheet!.cells[0]!.label === "comptoir en zinc")!;
  expect(zinc.request.prompt).toContain("close-up of the comptoir en zinc");

  // Validated from the image itself: three perspectives, two lights, two fixed elements.
  for (const name of [
    ...["Plan d’ensemble", "Contrechamp", "Plongée"],
    ...["Jour", "Nuit"],
    ...["Porte", "Comptoir en zinc"],
  ]) {
    const check = page.getByRole("button", { name: `Valider ${name}` });
    await check.click();
    await expect(check).toHaveCount(0);
  }
  await expect(page.getByTestId("next-done")).toHaveText("7 images validées sur 12");
  await expect(page.locator('[data-testid="sheet-cell"][data-reference="approved"]')).toHaveCount(
    7,
  );
  const { entity_id: entityId } = await api<{ entity_id: string }>(
    page,
    `/api/v1/explorations/${explorationId}`,
  );
  const approved = await api<{ items: { role: string; tags: string[] }[] }>(
    page,
    `/api/v1/entities/${entityId}/capsule?status=approved&limit=100`,
  );
  expect(approved.items.filter((i) => i.role === "view")).toHaveLength(3);
  // Its lights are its plates (L2-01), each named by its time of day.
  const plates = approved.items.filter((i) => i.role === "plate");
  expect(plates.map((i) => i.tags).sort()).toEqual([["jour"], ["nuit"]]);
  expect(
    approved.items
      .filter((i) => i.role === "detail")
      .map((i) => i.tags)
      .sort(),
  ).toEqual([["comptoir en zinc"], ["porte"]]);

  // Canon: the concept becomes the official reference in one gesture, then the checklist.
  await expect(page.getByTestId("journey-next")).toHaveText("Continuer ainsi");
  await page.getByTestId("journey-next").click();
  await step(page, "capsule");
  // However long the decision takes to be kept, the check waits for it: it never says that the
  // reference just made official is missing.
  let keep = () => {};
  const kept = new Promise<void>((resolve) => (keep = resolve));
  await page.route("**/capsule-items/*/approve", async (route) => {
    await kept;
    await route.continue();
  });
  await expect(page.getByTestId("check-capsule")).toBeEnabled();
  await page.getByTestId("make-official").getByRole("button", { name: "Oui, c’est lui" }).click();
  await expect(page.getByTestId("check-capsule")).toBeDisabled();
  keep();
  await expect(page.getByTestId("make-official")).toHaveCount(0);
  await expect(page.getByTestId("capsule-approved")).toHaveAttribute("data-count", "8");
  await page.getByTestId("check-capsule").click();
  await expect(page.getByTestId("capsule-checklist")).toHaveAttribute("data-complete", "true");
  const check = (key: string) => page.locator(`[data-testid="capsule-check"][data-key="${key}"]`);
  for (const key of ["anchor", "perspectives", "elements", "lights"])
    await expect(check(key)).toHaveAttribute("data-ok", "true");
  await expect(check("voice")).toHaveCount(0);
  await expect(page.getByTestId("next-done")).toHaveText("Tout y est");

  // Canon, then a scene there: the prompt opens with the place mentioned.
  await page.getByTestId("capsule-to-canon").click();
  await page.getByTestId("propose-canon").click();
  await page.getByTestId("approve-canon").click();
  await expect(page.getByTestId("canon-done")).toContainText("La Lavomatique est au canon");
  await expect(page.getByTestId("next-done")).toHaveText("La Lavomatique est au canon");
  await page.getByTestId("use-in-scene").click();
  await expect(page.getByTestId("exploration-title")).toHaveText("Une scène à La Lavomatique");
  const prompt = page.getByRole("textbox", { name: "Prompt" });
  await expect(prompt.locator('[data-slot="mention-pill"]')).toContainText("La Lavomatique");

  // The scene's request carries the place's approved references.
  await prompt.click();
  await page.keyboard.press("End");
  await page.keyboard.type("at dawn, the first customer comes in");
  await expect(page.getByTestId("launch")).toBeEnabled();
  await page.getByTestId("launch").click();
  const scene = page.getByTestId("generation-group").first();
  await expect(scene).toHaveAttribute("data-status", "completed", { timeout: 60_000 });
  const request = (
    await api<Detail>(
      page,
      `/api/v1/generations/${(await scene.getAttribute("data-generation-id"))!}`,
    )
  ).request;
  expect(request.references.map((r) => r.sha256)).toContain(conceptSha);
  expect(request.references.map((r) => r.role)).toContain("location_plate");
});
