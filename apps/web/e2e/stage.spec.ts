import { expect, test, type Page, type TestInfo } from "@playwright/test";
import { PerspectiveCamera, Vector3 } from "three";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
import { castUniverse, episodeAt, get } from "./episodes";
import { login } from "./helpers";

// M9-01 and M9-02 by clicks: the grey model of a place, somebody on a mark, the camera of a shot,
// and the image of that shot drawn on what this camera sees.

test.afterEach(({ page }) => page.unrouteAll({ behavior: "ignoreErrors" }));

async function shoot(page: Page, info: TestInfo, name: string) {
  const path = info.outputPath(`stage-${name}.png`);
  await page.screenshot({ path });
  await info.attach(name, { path, contentType: "image/png" });
}

/** Where a point of the room falls in the view from above, whose camera has not been turned. */
async function onScreen(page: Page, [x, y, z]: [number, number, number]) {
  const canvas = page.getByTestId("stage-overview").locator("canvas");
  await canvas.scrollIntoViewIfNeeded();
  const box = (await canvas.boundingBox())!;
  const far = 8 * 0.95 + 2;
  const eye = new PerspectiveCamera(42, box.width / box.height, 0.1, 300);
  eye.position.set(far * 0.55, far * 0.62, far * 0.95);
  eye.lookAt(0, 0.75, 0);
  eye.updateMatrixWorld();
  const at = new Vector3(x, y, z).project(eye);
  return {
    x: box.x + ((at.x + 1) / 2) * box.width,
    y: box.y + ((1 - at.y) / 2) * box.height,
  };
}

const saved = (page: Page) =>
  expect(page.getByTestId("stage-saved")).toHaveAttribute("data-state", "saved", {
    timeout: 10_000,
  });

interface Board {
  shots: {
    id: string;
    key: string;
    image: { id: string; sha256: string } | null;
    shot: { camera: { stage_camera_id: string | null; framing: string; lens_mm: number } };
    references: { asset: { id: string }; reference: { item: { label: string } } }[];
  }[];
}

test("a place is built, a shot is framed on it, and its image follows", async ({ page }, info) => {
  test.setTimeout(170_000);
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
  const { id, slug } = await castUniverse(page, "plateau");
  const episode = await episodeAt(page, id, "Zoé rallume le phare", "animatic_gate");

  await page.goto(`/u/${slug}/library/le-phare`);
  await page.getByRole("tab", { name: "Plateau" }).click();
  await page.getByRole("button", { name: "Créer le plateau" }).click();
  await expect(page.getByTestId("stage-editor")).toBeVisible({ timeout: 20_000 });
  await expect(page.getByTestId("stage-overview").locator("canvas")).toBeVisible();

  // The room, a volume, two marks: by their names and their numbers.
  const panel = page.getByTestId("stage-panel");
  await panel.getByRole("button", { name: "Ajouter un volume" }).click();
  await page.getByRole("menuitem", { name: "Machine" }).click();
  const chosen = panel.getByRole("region", { name: "Volume choisi" });
  await chosen.getByLabel("Nom").fill("Lanterne");
  await chosen.getByLabel("Droite").fill("-1.5");
  await expect(panel.getByRole("button", { name: "Lanterne" })).toBeVisible();
  await panel.getByRole("button", { name: "Ajouter un repère" }).click();
  const mark = panel.getByRole("region", { name: "Repère choisi" });
  await mark.getByLabel("Nom").fill("Balcon");
  await mark.getByLabel("Droite").fill("0.8");
  await mark.getByLabel("Devant").fill("0.5");
  await expect(panel.getByRole("button", { name: "Balcon" })).toBeVisible();
  await saved(page);

  // A mark is taken with the mouse too: it follows the pointer over the floor.
  const grab = await onScreen(page, [0.8, 0.15, 0.5]);
  const there = await onScreen(page, [-1, 0, 1]);
  await page.mouse.move(grab.x, grab.y);
  await page.mouse.down();
  await page.mouse.move((grab.x + there.x) / 2, (grab.y + there.y) / 2, { steps: 4 });
  await page.mouse.move(there.x, there.y, { steps: 4 });
  await page.mouse.up();
  await expect(mark.getByLabel("Droite")).toHaveValue(/^-(1|0\.95|1\.05)$/);
  await expect(mark.getByLabel("Devant")).toHaveValue(/^(1|0\.95|1\.05)$/);
  await page.getByRole("button", { name: "Annuler" }).click(); // the whole gesture at once
  await expect(mark.getByLabel("Droite")).toHaveValue("0.8");
  await saved(page);

  // Zoé stands there: she appears in what the camera of the shot sees.
  const lens = page.getByTestId("stage-lens").locator("canvas");
  await expect(lens).toBeVisible();
  const empty = await lens.screenshot();
  await page.getByRole("combobox", { name: "Où se tient Zoé" }).selectOption("Balcon");
  await expect(page.getByRole("combobox", { name: "Où se tient Zoé" })).toHaveValue("Balcon");
  await expect.poll(async () => (await lens.screenshot()).equals(empty)).toBe(false);
  await expect(mark.getByLabel("Droite")).toHaveValue("0.8"); // typed right after its name
  await page.getByTestId("stage-shot").first().scrollIntoViewIfNeeded();
  await shoot(page, info, "editor");

  // The view is the shot's from now on.
  await page.getByTestId("use-view").click();
  await expect(page.getByTestId("view-used")).toBeVisible({ timeout: 20_000 });
  const board = await get<Board>(page, `/episodes/${episode}/storyboard`);
  const first = board.shots[0]!;
  expect(first.shot.camera.stage_camera_id).toBe(first.key);
  const plate = first.references.find((r) => r.reference.item.label.startsWith("stage view"))!;
  expect(plate).toBeTruthy();
  await shoot(page, info, "used");

  // It is still there after a reload, cameras and marks included.
  await page.reload();
  await expect(page.getByTestId("stage-editor")).toBeVisible({ timeout: 20_000 });
  await expect(page.getByRole("combobox", { name: "Où se tient Zoé" })).toHaveValue("Balcon");
  await expect(page.getByRole("button", { name: "Lanterne" })).toBeVisible();
  await expect(page.getByTestId("view-used")).toBeVisible();

  // Moving the lantern makes the view old, putting it back makes it current again.
  await page.getByRole("button", { name: "Lanterne" }).click();
  await page.getByRole("region", { name: "Volume choisi" }).getByLabel("Droite").fill("1.5");
  await expect(page.getByTestId("use-view")).toHaveText("Mettre à jour la vue du plan 1", {
    timeout: 10_000,
  });
  await page.getByRole("button", { name: "Annuler" }).click();
  await expect(page.getByTestId("view-used")).toBeVisible({ timeout: 10_000 });

  // The storyboard says that the image is older than its shot. Drawn again, it is on the view.
  await page.getByRole("link", { name: "Aller au storyboard" }).click();
  await expect(page.getByTestId("shot-inspector")).toHaveAttribute("data-shot", first.key);
  await expect(page.getByTestId("stale-image")).toBeVisible();
  await expect(page.getByTestId("place-camera")).toHaveText("Revoir la caméra sur le plateau");
  await page.getByTestId("redraw-shot-open").click();
  await page.getByTestId("redraw-shot").click();
  // The word goes as soon as the drawing starts; the new image comes later.
  await expect
    .poll(
      async () => (await get<Board>(page, `/episodes/${episode}/storyboard`)).shots[0]!.image!.id,
      { timeout: 60_000 },
    )
    .not.toBe(first.image!.id);
  await expect(page.getByTestId("stale-image")).toBeHidden();
  const after = (await get<Board>(page, `/episodes/${episode}/storyboard`)).shots[0]!;
  const { items } = await get<{
    items: { id: string; outputs: { asset: { id: string } }[] }[];
  }>(page, `/generations?universe_id=${id}&limit=50`);
  const made = items.find((g) => g.outputs.some((o) => o.asset.id === after.image!.id))!;
  const { request } = await get<{
    request: { prompt: string; references: { sha256: string }[] };
  }>(page, `/generations/${made.id}`);
  const shown = await get<{ sha256: string; width: number; height: number }>(
    page,
    `/assets/${plate.asset.id}`,
  );
  expect([shown.width, shown.height]).toEqual([720, 1280]);
  const at = request.references.findIndex((r) => r.sha256 === shown.sha256);
  expect(at).toBeGreaterThanOrEqual(0);
  expect(request.prompt).toContain(`@Image${at + 1} is a grey mock-up of this very frame`);
  await shoot(page, info, "storyboard");
});
