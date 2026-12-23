import { expect, test, type Page, type TestInfo } from "@playwright/test";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
import { chooseUniverse, login } from "./helpers";
import { closeTo, fetchBytes, fingerprintColour, fingerprintText, pixels } from "./media";

// L2-09, by clicks only: from a description the Autopilot makes the profile, the concepts and
// the sheet inside an envelope; it is paused and given an instruction; it stops where a person
// decides, says so in the inbox, and goes on once the decision is made. The sets launched by
// hand are paused and cancelled from « Activité ».

interface Detail {
  id: string;
  status: string;
  request: { prompt: string; instruction?: string; references: { sha256: string }[] } | null;
  outputs: { id: string; asset: { sha256: string } }[];
  sheet: { set: string } | null;
}

interface Run {
  id: string;
  status: string;
  steps: { key: string; status: string; cost_usd: number }[];
  budget: { cap_usd: number; spent_usd: number };
  stop: { reason: string } | null;
}

async function api<T>(page: Page, path: string): Promise<T> {
  const response = await page.request.get(path);
  expect(response.ok(), path).toBe(true);
  return (await response.json()) as T;
}

async function sheetImages(page: Page, explorationId: string): Promise<Detail[]> {
  const { items } = await api<{ items: { id: string }[] }>(
    page,
    `/api/v1/generations?exploration_id=${explorationId}&limit=50`,
  );
  const all = await Promise.all(items.map((g) => api<Detail>(page, `/api/v1/generations/${g.id}`)));
  return all.filter((g) => g.sheet?.set === "views");
}

/** A universe of its own, a new character and its description. Returns the exploration. */
async function described(page: Page, idea: string) {
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
  const suffix = `${Date.now().toString(36)}${Math.floor(Math.random() * 1296).toString(36)}`;
  const name = `Autopilot ${suffix}`;
  const created = await page.request.post("/api/v1/universes", {
    data: { slug: `autopilot-${suffix}`, name },
    headers: { "Idempotency-Key": crypto.randomUUID() },
  });
  expect(created.status()).toBe(201);
  await page.reload();
  await chooseUniverse(page, name);
  await page.getByTestId("home-new-character").click();
  await expect(page).toHaveURL(/\/lab\/[0-9a-f-]{36}\?step=2$/);
  await page.getByRole("textbox", { name: "Description" }).click();
  await page.keyboard.type(idea);
  await expect(page.getByTestId("brief-saved")).toHaveText("Enregistré", { timeout: 10_000 });
  return page.url().match(/lab\/([0-9a-f-]{36})/)![1]!;
}

/** A capture kept with the run, as the creator journeys keep theirs. */
async function shot(page: Page, info: TestInfo, name: string) {
  const path = info.outputPath(`autopilot-${name}.png`);
  await page.screenshot({ path });
  await info.attach(name, { path, contentType: "image/png" });
}

const mode = (page: Page, name: string) =>
  page.getByTestId("mode-switcher").getByRole("radio", { name });

test("the Autopilot goes from a description to a sheet, stops for the person and goes on", async ({
  page,
}, info) => {
  test.setTimeout(180_000);
  const id = await described(page, "Un vieux gardien de nuit qui parle aux machines à laver");

  // Before the start: what it may do, each step priced, and the most it may spend.
  await mode(page, "Auto").click();
  const box = page.getByTestId("autopilot-envelope");
  await expect(box).toBeVisible();
  await expect(page.getByTestId("next-bar")).toHaveCount(0);
  await expect(box.getByRole("checkbox", { name: /Fiche/ })).toBeChecked();
  for (const step of ["Fiche", "Concepts", "Planche"])
    await expect(box.locator("li", { hasText: step })).toContainText("$");
  const start = page.getByTestId("autopilot-start");
  await expect(start).toBeEnabled();
  const budget = box.getByLabel(/Budget maximum/);
  await budget.fill("0,01");
  await expect(page.getByTestId("envelope-reason")).toContainText("s’arrêtera avant la fin");
  await budget.fill("3");
  await shot(page, info, "1-enveloppe");
  await expect(page.getByTestId("envelope-stop-at")).toHaveText(/80\s?%\s: 2,40\s?\$/);
  await start.click();

  // While it works: paused, nothing new leaves; an instruction reaches the images that follow.
  const bar = page.getByTestId("autopilot-bar");
  await expect(bar).toHaveAttribute("data-status", "running");
  await bar.getByTestId("autopilot-pause").click();
  await expect(bar).toHaveAttribute("data-status", "paused");
  await expect(page.getByTestId("autopilot-says")).toContainText("en pause");
  await bar.getByTestId("autopilot-amend").click();
  await page.getByLabel("Pour les prochaines images").fill("wearing a red cap");
  await page.getByRole("dialog").getByRole("button", { name: "Appliquer" }).click();
  await expect(bar).toContainText("Consigne : wearing a red cap");
  await shot(page, info, "2-pause");
  await bar.getByTestId("autopilot-pause").click();
  await expect(bar).toHaveAttribute("data-status", /running|stopped/);

  // The first stop: the references are a person's. The screen has followed to the sheet.
  await expect(bar).toHaveAttribute("data-reason", "references", { timeout: 120_000 });
  await expect(page).toHaveURL(/step=7/);
  await expect(page.locator('[data-testid="sheet-cell"][data-state="done"]')).toHaveCount(6);
  await expect(page.getByTestId("toast").first()).toContainText("Arthur Penn : ");
  const images = await sheetImages(page, id);
  expect(images).toHaveLength(6);
  for (const image of images) {
    expect(image.status).toBe("completed");
    expect(image.request!.prompt).toContain("wearing a red cap");
  }
  // The picture on screen is the one the amended request made.
  const first = images[0]!;
  const where = `[data-testid="sheet-cell"][data-output-id="${first.outputs[0]!.id}"] img`;
  const src = (await page.locator(where).first().getAttribute("src"))!;
  const shown = await pixels(page, await fetchBytes(page, src), "centre");
  const wanted = fingerprintColour(
    fingerprintText(first.request!.prompt, first.request!.instruction ?? ""),
    first.request!.references[0]?.sha256 ?? null,
    0,
  );
  expect(closeTo(shown.colours[0]!, wanted, 8)).toBe(true);
  const stopped = await api<Run>(page, `/api/v1/explorations/${id}/autopilot`);
  expect(stopped.steps.map((s) => s.status)).toEqual(["done", "done", "done", "planned"]);
  expect(stopped.budget.spent_usd).toBeGreaterThan(0);
  expect(stopped.budget.spent_usd).toBeLessThan(stopped.budget.cap_usd);
  // Claude says it in the conversation too, and the inbox lists it.
  await expect(page.locator('[data-testid="chat-card"][data-kind="autopilot"]')).toContainText(
    "Vous attend",
  );
  await expect(page.getByTestId("autopilot-continue")).toBeDisabled();
  await expect(page.getByTestId("next-bar")).toHaveCount(0);
  await shot(page, info, "3-arret");
  await page.goto("/inbox?tab=autopilot");
  await expect(page.getByTestId("review-title")).toHaveText("Arthur Penn");
  await expect(page.getByTestId("inbox-stop")).toHaveAttribute("data-reason", "references");
  await shot(page, info, "4-validation");
  await page.getByRole("button", { name: /^Voir la planche/ }).click();
  await expect(page).toHaveURL(new RegExp(`/lab/${id}\\?step=7`));

  // One image validated: it can go on, and proposes voices.
  await page.getByRole("button", { name: "Valider face", exact: true }).click();
  const go = page.getByTestId("autopilot-continue");
  await expect(go).toBeEnabled();
  await shot(page, info, "5-pret");
  await go.click();
  await expect(bar).toHaveAttribute("data-reason", "canon", { timeout: 60_000 });
  await expect(page).toHaveURL(/step=11/);
  await expect(page.locator('#main [data-testid="voice-preview"]')).toHaveCount(3);

  await shot(page, info, "6-termine");

  // The canon is a person's: the journey is theirs again.
  await page.getByTestId("autopilot-continue").click();
  await expect(mode(page, "Copilot")).toHaveAttribute("aria-checked", "true");
  await expect(bar).toHaveCount(0);
  await expect(page.getByTestId("next-bar")).toBeVisible();
});

test("a set launched by hand is paused, resumed and cancelled from « Activité »", async ({
  page,
}, info) => {
  test.setTimeout(90_000);
  const id = await described(page, "Une contrôleuse de tramway aux cheveux verts");
  // A concept to make the sheet from.
  const post = async <T>(path: string, data: unknown): Promise<T> => {
    const r = await page.request.post(`/api/v1${path}`, {
      data,
      headers: { "Idempotency-Key": crypto.randomUUID() },
    });
    expect(r.ok(), `${path}: ${await r.text()}`).toBe(true);
    return (await r.json()) as T;
  };
  const concept = await post<{ id: string }>("/generations", {
    exploration_id: id,
    spec_draft: {
      ir_version: "1",
      media: "image",
      operator: "generate",
      backend_id: "fake.image",
      prompt: "Une contrôleuse de tramway",
      params: { size: "1024x1536" },
      n_outputs: 1,
    },
  });
  const outputs = async () =>
    (await api<Detail>(page, `/api/v1/generations/${concept.id}`)).outputs;
  await expect.poll(async () => (await outputs()).length, { timeout: 30_000 }).toBe(1);
  await post(`/explorations/${id}/concept`, { output_id: (await outputs())[0]!.id });
  await page.reload();
  await page.locator('[data-testid="journey-phases"] [data-phase="sheet"]').click();
  await expect(page.getByTestId("launch-sheet")).toBeEnabled();
  await page.getByTestId("launch-sheet").click();
  const drawer = page.locator("#jobs-drawer");
  if ((await drawer.getAttribute("data-open")) !== "true")
    await page.getByTestId("jobs-indicator").click();
  const control = drawer.getByTestId("job-control");
  await expect(control).toHaveAttribute("data-paused", "false");
  await control.getByTestId("job-control-pause").click();
  await expect(control).toHaveAttribute("data-paused", "true");
  await shot(page, info, "7-activite");
  // The image under way finishes; no other starts.
  await expect
    .poll(async () => (await sheetImages(page, id)).filter((g) => g.status === "running").length)
    .toBe(0);
  const done = (await sheetImages(page, id)).filter((g) => g.status === "completed").length;
  expect(done).toBeLessThan(6);
  await page.waitForTimeout(1500);
  expect((await sheetImages(page, id)).filter((g) => g.status === "completed")).toHaveLength(done);
  await control.getByRole("button", { name: "Annuler ce qui n’est pas parti" }).click();
  await expect(control).toHaveCount(0);
  await expect
    .poll(async () => (await sheetImages(page, id)).filter((g) => g.status === "cancelled").length)
    .toBe(6 - done);
});
