import { expect, test, type Page, type TestInfo } from "@playwright/test";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
import { chooseUniverse, login } from "./helpers";
import {
  closeTo,
  fetchBytes,
  fingerprintColour,
  fingerprintText,
  pixels,
  sha256Hex,
  videoFrame,
} from "./media";

// The guided journeys as the creator lives them (ST-23, L2-01): from an idea to the canon and to a first
// use, by clicks only, with no address typed after the login. At every step the bar at the foot
// says what is done, what remains and what Claude offers; the screen has one main button, with
// its price. Each picture on screen is the one its request made (fingerprint of the fakes), at
// its real frame. A capture of every step is kept with the run (`journey-*.png`).

test.describe.configure({ mode: "parallel" });

const THUMB_TOLERANCE = 8;
/** H.264 and its 4:2:0 chroma, as in the vertical slice. */
const LOSSY = 10;
const PRICE = /\d+,\d{2}\s?\$/;

interface Detail {
  id: string;
  request: {
    prompt: string;
    instruction?: string;
    duration?: number;
    references: { sha256: string }[];
  };
  outputs: { id: string; asset: { id: string; sha256: string; duration_ms: number | null } }[];
  sheet: { set: string; cells: { key: string; label: string }[] } | null;
}

async function api<T>(page: Page, path: string): Promise<T> {
  const response = await page.request.get(path);
  expect(response.ok(), path).toBe(true);
  return (await response.json()) as T;
}

async function generations(page: Page, explorationId: string): Promise<Detail[]> {
  const { items } = await api<{ items: { id: string }[] }>(
    page,
    `/api/v1/generations?exploration_id=${explorationId}&limit=50`,
  );
  return Promise.all(items.map((g) => api<Detail>(page, `/api/v1/generations/${g.id}`)));
}

const expectedColour = (g: Detail, index: number) =>
  fingerprintColour(
    fingerprintText(g.request.prompt, g.request.instruction ?? ""),
    g.request.references[0]?.sha256 ?? null,
    index,
  );

/** The picture shown in `where` is the output `index` of `g`; returns width / height. */
async function shows(page: Page, where: string, g: Detail, index = 0): Promise<number> {
  const src = (await page.locator(`${where} img`).first().getAttribute("src"))!;
  const { width, height, colours } = await pixels(page, await fetchBytes(page, src), "centre");
  expect(closeTo(colours[0]!, expectedColour(g, index), THUMB_TOLERANCE), where).toBe(true);
  return width / height;
}

interface Step {
  done: string | RegExp;
  left: string | RegExp;
  /** The one main button of the screen, by test id. */
  main: string;
  /** Where its price is: beside it, « Gratuit » in the bar, or nothing to pay nor to say. */
  cost: "price" | "free" | "none";
}

/** What the creator can read at any step, and the one thing to do. */
async function guided(page: Page, info: TestInfo, name: string, step: Step) {
  await expect(page.getByTestId("next-done")).toHaveText(step.done);
  await expect(page.getByTestId("next-left")).toHaveText(step.left);
  await expect(page.getByTestId("next-claude")).toHaveText(/Claude/);
  const main = page.locator('#main [data-slot="button"][data-variant="default"]:visible');
  await expect(main, `${name}: one main button`).toHaveCount(1);
  if (step.main === "make-official") await expect(main).toHaveText("Oui, c’est lui");
  else await expect(main).toHaveAttribute("data-testid", step.main);
  await expect(main).toBeEnabled();
  if (step.cost === "price") await expect(page.getByTestId(`${step.main}-cost`)).toHaveText(PRICE);
  if (step.cost === "free") await expect(page.locator("#main").getByText(/^Gratuit/)).toBeVisible();
  const path = info.outputPath(`journey-${name}.png`);
  await page.screenshot({ path });
  await info.attach(name, { path, contentType: "image/png" });
}

/** A new universe of its own, chosen from the top bar. */
async function newUniverse(page: Page): Promise<{ id: string; slug: string }> {
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
  const suffix = `${Date.now().toString(36)}${Math.floor(Math.random() * 1296).toString(36)}`;
  const universe = { slug: `createur-${suffix}`, name: `Créateur ${suffix}` };
  const created = await page.request.post("/api/v1/universes", {
    data: universe,
    headers: { "Idempotency-Key": crypto.randomUUID() },
  });
  expect(created.status(), await created.text()).toBe(201);
  await page.reload();
  await chooseUniverse(page, universe.name);
  return (await created.json()) as { id: string; slug: string };
}

/** A new universe, then « Nouveau … » from the home screen. */
async function begin(
  page: Page,
  kind: "character" | "location" | "prop",
  idea: string,
): Promise<string> {
  await newUniverse(page);
  await page.getByTestId(`home-new-${kind}`).click();
  return describe(page, idea);
}

/** Step 2: the idea typed, saved by itself. Returns the exploration's id. */
async function describe(page: Page, idea: string): Promise<string> {
  await expect(page).toHaveURL(/\/lab\/[0-9a-f-]{36}\?step=2$/);
  await expect(page.getByTestId("next-done")).toHaveText("Commencez par une phrase ou un croquis");
  await page.getByRole("textbox", { name: "Description" }).click();
  await page.keyboard.type(idea);
  await expect(page.getByTestId("brief-saved")).toHaveText("Enregistré", { timeout: 10_000 });
  return page.url().match(/lab\/([0-9a-f-]{36})/)![1]!;
}

/** Description and profile: Claude proposes, the creator applies. */
async function profile(page: Page, info: TestInfo, prefix: string) {
  await guided(page, info, `${prefix}-01-idee`, {
    done: "Votre idée est enregistrée",
    left: "Claude en fait une fiche, que vous corrigez.",
    main: "journey-next",
    cost: "free",
  });
  await page.getByTestId("journey-next").click();
  const step = { done: "Pas encore de fiche", left: /corrigez-la, puis appliquez-la/ };
  await guided(page, info, `${prefix}-02-fiche`, { ...step, main: "structure", cost: "price" });
  await expect(page.getByTestId("journey-next")).toHaveText("Passer sans fiche");
  await page.getByTestId("structure").click();
  await expect(page.getByTestId("profile-card")).toHaveAttribute("data-origin", "claude");
  // The proposal was paid: applying it is the main button, leaving it is not.
  await guided(page, info, `${prefix}-03-proposition`, {
    ...step,
    main: "profile-apply",
    cost: "none",
  });
  await page.getByTestId("profile-apply").click();
}

/** The sheet: one image per cell, each from the concept, checked on screen, then approved. */
async function sheet(
  page: Page,
  info: TestInfo,
  prefix: string,
  {
    labels,
    explorationId,
    conceptSha,
  }: { labels: readonly string[]; explorationId: string; conceptSha: string },
  onward: string,
) {
  const total = labels.length;
  await guided(page, info, `${prefix}-06-planche`, {
    done: "Rien de lancé",
    left: "Cochez les images à faire, puis lancez-les.",
    main: "launch-sheet",
    cost: "price",
  });
  await page.getByTestId("launch-sheet").click();
  const cells = page.getByTestId("sheet-cell");
  await expect(page.locator('[data-testid="sheet-cell"][data-state="done"]')).toHaveCount(total, {
    timeout: 90_000,
  });
  await expect(cells).toHaveCount(total);
  const made = (await generations(page, explorationId)).filter((g) => g.sheet);
  expect(made).toHaveLength(total);
  // One generation of one image per cell, from the chosen concept: never a grid.
  expect(made.every((g) => g.sheet!.cells.length === 1 && g.outputs.length === 1)).toBe(true);
  expect(new Set(made.map((g) => g.outputs[0]!.asset.sha256)).size).toBe(total);
  const ratios: Record<string, number[]> = {};
  for (const g of made) {
    expect(g.request.references[0]!.sha256).toBe(conceptSha);
    const where = `[data-testid="sheet-cell"][data-output-id="${g.outputs[0]!.id}"]`;
    (ratios[g.sheet!.set] ??= []).push(await shows(page, where, g));
  }
  await expect(page.getByTestId("next-done")).toHaveText(`0 image validée sur ${total}`);
  await expect(page.getByTestId("journey-next")).toHaveText("Continuer ainsi");
  for (const [i, label] of labels.entries()) {
    const check = page.getByRole("button", { name: `Valider ${label}` });
    await check.click();
    await expect(check).toHaveCount(0);
    if (i === 0)
      await expect(page.getByTestId("next-done")).toHaveText(`1 image validée sur ${total}`);
  }
  await expect(page.locator('[data-testid="sheet-cell"][data-reference="approved"]')).toHaveCount(
    total,
  );
  await guided(page, info, `${prefix}-07-validee`, {
    done: `${total} images validées sur ${total}`,
    left: "Toutes les images sont validées.",
    main: "journey-next",
    cost: "free",
  });
  await expect(page.getByTestId("journey-next")).toHaveText(onward);
  await page.getByTestId("journey-next").click();
  return ratios;
}

/** The official reference, the check, then the canon: three decisions of a person. */
async function canon(
  page: Page,
  info: TestInfo,
  prefix: string,
  {
    name,
    references,
    use,
    pronoun = "Il",
    before,
  }: {
    name: string;
    references: number;
    use: string;
    pronoun?: "Il" | "Elle";
    /** What the person sets before proposing (an outfit: from when, worn or not). */
    before?: () => Promise<void>;
  },
) {
  await guided(page, info, `${prefix}-10-officielle`, {
    done: `${references - 1} références validées`,
    left: "Vérifiez que rien ne manque avant l’entrée au canon.",
    main: "make-official",
    cost: "none",
  });
  await page.getByTestId("make-official").getByRole("button").click();
  await guided(page, info, `${prefix}-11-verifier`, {
    done: `${references} références validées`,
    left: "Vérifiez que rien ne manque avant l’entrée au canon.",
    main: "check-capsule",
    cost: "price",
  });
  // Every reference is named and drawn at its own frame: none covers its neighbour.
  const items = page.getByTestId("capsule-approved-item");
  await expect(items).toHaveCount(references);
  const boxes = await items
    .locator("img")
    .evaluateAll((all) => all.map((i) => i.getBoundingClientRect().toJSON() as DOMRect));
  for (const [i, a] of boxes.entries())
    for (const b of boxes.slice(i + 1))
      expect(a.right <= b.left || b.right <= a.left || a.bottom <= b.top || b.bottom <= a.top).toBe(
        true,
      );
  await page.getByTestId("check-capsule").click();
  await expect(page.getByTestId("capsule-checklist")).toHaveAttribute("data-complete", "true");
  await guided(page, info, `${prefix}-12-complete`, {
    done: "Tout y est",
    left: `${name} sera reconnaissable dans chaque scène.`,
    main: "capsule-to-canon",
    cost: "free",
  });
  await page.getByTestId("capsule-to-canon").click();
  const last = { done: "Dernière étape", left: /toute modification passera par votre accord/ };
  await guided(page, info, `${prefix}-13-proposer`, {
    ...last,
    main: "propose-canon",
    cost: "free",
  });
  await before?.();
  await page.getByTestId("propose-canon").click();
  await guided(page, info, `${prefix}-14-approuver`, {
    ...last,
    main: "approve-canon",
    cost: "free",
  });
  await page.getByTestId("approve-canon").click();
  await expect(page.getByTestId("canon-done")).toContainText(`${name} est au canon`);
  await guided(page, info, `${prefix}-15-au-canon`, {
    done: `${name} est au canon`,
    left: `${pronoun} ne change plus sans votre accord.`,
    main: use,
    cost: "none",
  });
  await page.getByTestId(use).click();
}

test("A character, by clicks only: idea, profile, four concepts, the choice, twelve images one by one, a voice, the identity card, the canon, then a test video of them", async ({
  page,
}, info) => {
  test.setTimeout(240_000);
  const explorationId = await begin(
    page,
    "character",
    "Arthur, vieux veilleur de nuit de la laverie, voûté, pull moutarde",
  );
  await profile(page, info, "personnage");

  // Concepts: Claude's prompt is ready, the composer holds the only main button.
  await guided(page, info, "personnage-04-prompt", {
    done: "Aucune image pour l’instant",
    left: "Lancez les premières images depuis le prompt.",
    main: "launch",
    cost: "price",
  });
  await page.getByTestId("launch").click();
  const outputs = page.getByTestId("output-card");
  await expect(outputs).toHaveCount(4, { timeout: 60_000 });
  await guided(page, info, "personnage-05-concepts", {
    done: "4 images",
    left: "Le concept choisi sert de base à la planche : vues et expressions.",
    main: "choose-selected",
    cost: "free",
  });
  const [concepts] = await generations(page, explorationId);
  for (const [i, output] of concepts!.outputs.entries()) {
    const where = `[data-testid="output-card"][data-output-id="${output.id}"]`;
    expect(await shows(page, where, concepts!, i)).toBeLessThan(1); // a portrait
  }
  // The second one, seen large, becomes the concept.
  const chosen = concepts!.outputs[1]!;
  await page.locator(`[data-testid="output-card"][data-output-id="${chosen.id}"]`).click();
  await expect(page.getByTestId("inspector").locator("img").first()).toBeVisible();
  await page.getByTestId("choose-selected").click();

  await sheet(
    page,
    info,
    "personnage",
    {
      explorationId,
      conceptSha: chosen.asset.sha256,
      labels: [
        ...["Face", "Trois-quarts gauche", "Trois-quarts droit"],
        ...["Profil gauche", "Profil droit", "Dos"],
        ...["Neutre", "Joie", "Colère", "Tristesse", "Surprise", "Peur"],
      ],
    },
    "Passer à la voix",
  );

  // Voice: optional, so leaving is offered; once proposed, choosing comes first.
  await guided(page, info, "personnage-08-voix", {
    done: "La voix est facultative",
    left: "Vous pourrez la choisir plus tard.",
    main: "speak-line", // three ready voices that fit the description
    cost: "price",
  });
  await expect(page.getByTestId("journey-next")).toHaveText("Passer sans voix");
  await page.getByTestId("voice-tab-design").click();
  await guided(page, info, "personnage-08-voix-concue", {
    done: "La voix est facultative",
    left: "Vous pourrez la choisir plus tard.",
    main: "design-voices",
    cost: "price",
  });
  await page.getByTestId("design-voices").click();
  const voices = page.getByTestId("voice-preview");
  await expect(voices).toHaveCount(3, { timeout: 60_000 });
  await expect(page.getByTestId("next-done")).toHaveText("Des voix à écouter");
  await voices.nth(1).getByTestId("choose-voice").click();
  await guided(page, info, "personnage-09-voix-choisie", {
    done: "La voix est choisie",
    left: "Elle fait partie de son identité.",
    main: "journey-next",
    cost: "free",
  });
  await page.getByTestId("journey-next").click();

  // 12 images, the voice and the official concept.
  await canon(page, info, "personnage", {
    name: "Arthur Penn",
    references: 14,
    use: "test-video",
  });

  // The test video: a new exploration, on Video, with the character already mentioned.
  await expect(page.getByTestId("exploration-title")).toHaveText("Vidéo test · Arthur Penn");
  const prompt = page.getByRole("textbox", { name: "Prompt" });
  await expect(prompt.locator('[data-slot="mention-pill"]')).toContainText("Arthur Penn");
  await expect(page.getByTestId("launch")).toHaveText("Générer la vidéo");
  // Their whole identity card goes with it (12 images and the concept), on one line.
  await expect(page.getByTestId("planned-reference")).toHaveCount(13);
  await expect(page.locator('#main [data-slot="ref-chip"]')).toHaveCount(0);
  await prompt.click();
  await page.keyboard.press("End");
  await page.keyboard.type("salue la caméra, plan fixe");
  await expect(page.getByTestId("launch-cost")).toHaveText(PRICE);
  await expect(page.getByTestId("launch")).toBeEnabled();
  await page.getByTestId("launch").click();
  const group = page.getByTestId("generation-group").first();
  await expect(group).toHaveAttribute("data-status", "completed", { timeout: 90_000 });
  const video = await api<Detail>(
    page,
    `/api/v1/generations/${(await group.getAttribute("data-generation-id"))!}`,
  );
  // It is them: the official concept leads the references sent.
  expect(video.request.references[0]!.sha256).toBe(chosen.asset.sha256);
  const clip = video.outputs[0]!;
  const player = group.getByTestId("card-video");
  const bytes = await fetchBytes(page, (await player.getAttribute("src"))!);
  expect(sha256Hex(bytes)).toBe(clip.asset.sha256);
  const frame = await videoFrame(page, bytes, 1);
  expect(Math.abs(frame.durationS - video.request.duration!)).toBeLessThan(0.1);
  expect(closeTo(frame.centre, expectedColour(video, 0), LOSSY)).toBe(true);
  // It really plays on screen, large: the references do not push it out.
  expect((await page.getByTestId("inspector").boundingBox())!.height).toBeGreaterThan(250);
  await group.getByTestId("output-card").hover();
  await expect
    .poll(() => player.evaluate((v: HTMLVideoElement) => v.currentTime))
    .toBeGreaterThan(0);
  const path = info.outputPath("journey-personnage-16-video.png");
  await page.screenshot({ path });
  await info.attach("personnage-16-video", { path, contentType: "image/png" });
});

test("A place, by clicks only: idea, profile, four directions, the choice, perspectives and fixed elements, the identity card, the canon, then a scene there", async ({
  page,
}, info) => {
  test.setTimeout(240_000);
  const explorationId = await begin(
    page,
    "location",
    "Une laverie automatique au bord du port, ouverte la nuit",
  );
  await profile(page, info, "lieu");

  const none = { done: "Aucune image pour l’instant", left: /Demandez des directions à Claude/ };
  await guided(page, info, "lieu-04-directions", {
    ...none,
    main: "propose-directions",
    cost: "price",
  });
  await page.getByTestId("propose-directions").click();
  await expect(page.getByTestId("direction")).toHaveCount(4);
  await guided(page, info, "lieu-05-proposees", {
    ...none,
    main: "generate-directions",
    cost: "price",
  });
  await page.getByTestId("generate-directions").click();
  const outputs = page.getByTestId("output-card");
  await expect(outputs).toHaveCount(4, { timeout: 60_000 });
  await guided(page, info, "lieu-05b-images", {
    done: "4 images",
    left: "Le concept choisi sert de base à toutes les perspectives.",
    main: "choose-selected",
    cost: "free",
  });
  // One wide image per direction, all visible: the directions folded behind them.
  await expect(page.getByTestId("direction").first()).toBeHidden();
  const directions = await generations(page, explorationId);
  expect(directions).toHaveLength(4);
  for (const g of directions) {
    const where = `[data-testid="output-card"][data-output-id="${g.outputs[0]!.id}"]`;
    expect(await shows(page, where, g)).toBeCloseTo(16 / 9, 1);
  }
  const chosen = directions[1]!.outputs[0]!;
  await page.locator(`[data-testid="output-card"][data-output-id="${chosen.id}"]`).click();
  await page.getByTestId("choose-selected").click();

  const ratios = await sheet(
    page,
    info,
    "lieu",
    {
      explorationId,
      conceptSha: chosen.asset.sha256,
      labels: [
        ...["Plan d’ensemble", "Contrechamp", "Plongée", "Contre-plongée", "Entrée"],
        ...["Jour", "Crépuscule", "Nuit"],
        ...["Porte", "Fenêtre", "Mobilier"],
      ],
    },
    "Passer au canon",
  );
  // The perspectives of a place are wide.
  for (const ratio of ratios.perspectives!) expect(ratio).toBeCloseTo(16 / 9, 1);

  await canon(page, info, "lieu", { name: "La Lavomatique", references: 12, use: "use-in-scene" });

  // A scene there: the place is mentioned and its official image leads the references.
  await expect(page.getByTestId("exploration-title")).toHaveText("Une scène à La Lavomatique");
  const prompt = page.getByRole("textbox", { name: "Prompt" });
  await expect(prompt.locator('[data-slot="mention-pill"]')).toContainText("La Lavomatique");
  await prompt.click();
  await page.keyboard.press("End");
  await page.keyboard.type("à l’aube, la première cliente entre");
  await expect(page.getByTestId("launch-cost")).toHaveText(PRICE);
  await expect(page.getByTestId("launch")).toBeEnabled();
  await page.getByTestId("launch").click();
  const group = page.getByTestId("generation-group").first();
  await expect(group).toHaveAttribute("data-status", "completed", { timeout: 60_000 });
  const scene = await api<Detail>(
    page,
    `/api/v1/generations/${(await group.getAttribute("data-generation-id"))!}`,
  );
  expect(scene.request.references[0]!.sha256).toBe(chosen.asset.sha256);
  await shows(page, `[data-testid="output-card"][data-output-id="${scene.outputs[0]!.id}"]`, scene);
  const path = info.outputPath("journey-lieu-16-scene.png");
  await page.screenshot({ path });
  await info.attach("lieu-16-scene", { path, contentType: "image/png" });
});

test("A prop, by clicks only: idea, profile, square concepts, the choice, its sides, a detail and its size, the identity card, the canon, then a scene with it", async ({
  page,
}, info) => {
  test.setTimeout(240_000);
  const explorationId = await begin(
    page,
    "prop",
    "La lanterne de laiton du veilleur, ternie, une vitre fêlée",
  );
  await expect(page.getByRole("heading", { name: "Décrivez l’accessoire" })).toBeVisible();
  await profile(page, info, "accessoire");
  await guided(page, info, "accessoire-04-prompt", {
    done: "Aucune image pour l’instant",
    left: "Lancez les premières images depuis le prompt.",
    main: "launch",
    cost: "price",
  });
  await page.getByTestId("launch").click();
  const outputs = page.getByTestId("output-card");
  await expect(outputs).toHaveCount(4, { timeout: 60_000 });
  await guided(page, info, "accessoire-05-concepts", {
    done: "4 images",
    left: /vues, détails et échelle/,
    main: "choose-selected",
    cost: "free",
  });
  const [concepts] = await generations(page, explorationId);
  for (const [i, output] of concepts!.outputs.entries()) {
    const where = `[data-testid="output-card"][data-output-id="${output.id}"]`;
    expect(await shows(page, where, concepts!, i)).toBeCloseTo(1, 1);
  }
  const chosen = concepts!.outputs[2]!;
  await page.locator(`[data-testid="output-card"][data-output-id="${chosen.id}"]`).click();
  await page.getByTestId("choose-selected").click();

  const ratios = await sheet(
    page,
    info,
    "accessoire",
    {
      explorationId,
      conceptSha: chosen.asset.sha256,
      labels: [
        ...["Face", "Trois-quarts droit", "Côté", "Arrière", "Dessus"],
        ...["Matière", "Signe distinctif", "Dans une main"],
      ],
    },
    "Passer au canon",
  );
  for (const ratio of Object.values(ratios).flat()) expect(ratio).toBeCloseTo(1, 1);

  await canon(page, info, "accessoire", {
    name: "La Lanterne de Penn",
    references: 9,
    use: "use-in-scene",
  });
  await expect(page.getByTestId("exploration-title")).toHaveText(
    "Une scène avec La Lanterne de Penn",
  );
  const prompt = page.getByRole("textbox", { name: "Prompt" });
  await expect(prompt.locator('[data-slot="mention-pill"]')).toContainText("La Lanterne de Penn");
  await prompt.click();
  await page.keyboard.press("End");
  await page.keyboard.type("posée sur une machine, seule lumière de la salle");
  await expect(page.getByTestId("launch")).toBeEnabled();
  await page.getByTestId("launch").click();
  const group = page.getByTestId("generation-group").first();
  await expect(group).toHaveAttribute("data-status", "completed", { timeout: 60_000 });
  const scene = await api<Detail>(
    page,
    `/api/v1/generations/${(await group.getAttribute("data-generation-id"))!}`,
  );
  expect(scene.request.references[0]!.sha256).toBe(chosen.asset.sha256);
  await shows(page, `[data-testid="output-card"][data-output-id="${scene.outputs[0]!.id}"]`, scene);
});

/** A character already in the canon, with one official image (made through the API). */
async function canonicalCharacter(page: Page, universeId: string) {
  const call = async <T>(method: "post" | "patch", path: string, data: unknown): Promise<T> => {
    const response = await page.request[method](`/api/v1${path}`, {
      data,
      headers: { "Idempotency-Key": crypto.randomUUID() },
    });
    expect(response.ok(), `${path}: ${await response.text()}`).toBe(true);
    return (await response.json()) as T;
  };
  const text = { segments: [{ kind: "text", text: "An old man, full body" }], language: "en" };
  const x = await call<{ id: string; entity_id: string }>(
    "post",
    `/universes/${universeId}/explorations`,
    { kind: "character", title: "Arthur" },
  );
  const made = await call<{ id: string }>("post", "/generations", {
    exploration_id: x.id,
    prompt_doc: text,
    spec_draft: {
      media: "image",
      operator: "generate",
      backend_id: "fake.image",
      prompt: "An old man, full body",
      params: { size: "1024x1536", n_outputs: 1 },
    },
  });
  await expect
    .poll(
      async () => (await api<{ status: string }>(page, `/api/v1/generations/${made.id}`)).status,
    )
    .toBe("completed");
  const [output] = (await api<Detail>(page, `/api/v1/generations/${made.id}`)).outputs;
  await call("post", `/explorations/${x.id}/concept`, { output_id: output!.id });
  const items = await api<{ items: { id: string }[] }>(
    page,
    `/api/v1/entities/${x.entity_id}/capsule`,
  );
  await call("post", `/capsule-items/${items.items[0]!.id}/approve`, { anchor: true });
  await call("patch", `/entities/${x.entity_id}`, { name: "Arthur Penn", slug: "arthur-penn" });
  const entry = await call<{ change_set: { id: string } }>(
    "post",
    `/entities/${x.entity_id}/canonize`,
    {},
  );
  await call("post", `/change-sets/${entry.change_set.id}/approve`, {});
  return { id: x.entity_id, anchor: output!.asset.sha256 };
}

test("An outfit for a character of the canon, by clicks only: fittings drawn on him, its sides and details, the canon from episode 5, then a scene in that look; before, nothing changes", async ({
  page,
}, info) => {
  test.setTimeout(240_000);
  const universe = await newUniverse(page);
  const arthur = await canonicalCharacter(page, universe.id);
  await page.goto(`/u/${universe.slug}/library/arthur-penn`);
  await page.getByRole("tab", { name: "Tenues" }).click();
  await expect(page.getByTestId("wardrobe-empty")).toHaveText(
    "Arthur Penn n’a que sa tenue habituelle.",
  );
  await page.getByTestId("new-outfit").click();
  const explorationId = await describe(page, "Un ciré jaune trop grand pour les nuits de tempête");
  await expect(page.getByRole("heading", { name: "Décrivez la tenue" })).toBeVisible();
  await profile(page, info, "tenue");

  // The fitting starts with who wears it: his official image goes with the request.
  await guided(page, info, "tenue-04-prompt", {
    done: "Aucune image pour l’instant",
    left: "Lancez les premiers essayages depuis le prompt.",
    main: "launch",
    cost: "price",
  });
  const prompt = page.getByRole("textbox", { name: "Prompt" });
  await expect(prompt.locator('[data-slot="mention-pill"]')).toContainText("Arthur Penn");
  await page.getByTestId("launch").click();
  const outputs = page.getByTestId("output-card");
  await expect(outputs).toHaveCount(4, { timeout: 60_000 });
  const [fittings] = await generations(page, explorationId);
  expect(fittings!.request.references[0]!.sha256).toBe(arthur.anchor);
  const chosen = fittings!.outputs[1]!;
  await page.locator(`[data-testid="output-card"][data-output-id="${chosen.id}"]`).click();
  await page.getByTestId("choose-selected").click();

  await sheet(
    page,
    info,
    "tenue",
    {
      explorationId,
      conceptSha: chosen.asset.sha256,
      labels: [
        ...["Face", "Trois-quarts droit", "Côté", "Dos"],
        ...["Matière", "Signe distinctif", "Chaussures"],
      ],
    },
    "Passer au canon",
  );
  await canon(page, info, "tenue", {
    name: "Le Ciré jaune",
    references: 8,
    use: "use-in-scene",
    pronoun: "Elle",
    before: async () => {
      await page.getByTestId("canon-episode").fill("5");
      await page.getByTestId("canon-wear").check();
      await expect(page.getByTestId("canon-wearer")).toContainText("avant, rien ne change");
    },
  });

  // The scene is Arthur's, in that look; the usual one stays a choice away.
  await expect(page.getByTestId("exploration-title")).toHaveText("Arthur Penn · Le Ciré jaune");
  await expect(prompt.locator('[data-slot="mention-pill"]')).toContainText("Arthur Penn");
  const look = page.getByTestId("outfit-select");
  await expect(look.locator("option")).toHaveText([
    "Arthur Penn · Tenue habituelle",
    "Arthur Penn · Le Ciré jaune",
  ]);
  await expect(look).toHaveValue("le-cire-jaune");
  await prompt.click();
  await page.keyboard.press("End");
  await page.keyboard.type("affronte la tempête sur le quai");
  await expect(page.getByTestId("launch")).toBeEnabled();
  await page.getByTestId("launch").click();
  const group = page.getByTestId("generation-group").first();
  await expect(group).toHaveAttribute("data-status", "completed", { timeout: 60_000 });
  const scene = await api<Detail>(
    page,
    `/api/v1/generations/${(await group.getAttribute("data-generation-id"))!}`,
  );
  const sent = scene.request.references.map((r) => r.sha256);
  expect(sent[0]).toBe(arthur.anchor); // his face
  expect(sent).toContain(chosen.asset.sha256); // in the raincoat
  await look.selectOption({ label: "Arthur Penn · Tenue habituelle" });
  await expect(page.getByTestId("planned-reference")).toHaveCount(1);

  // The wardrobe says from when.
  await page.goto(`/u/${universe.slug}/library/arthur-penn?tab=outfits`);
  await expect(page.getByTestId("outfit-line")).toHaveText("À partir de l’épisode 5 · portée");
  const path = info.outputPath("journey-tenue-17-garde-robe.png");
  await page.screenshot({ path });
  await info.attach("tenue-17-garde-robe", { path, contentType: "image/png" });
});
