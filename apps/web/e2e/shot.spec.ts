import { expect, test, type Page } from "@playwright/test";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
import { castUniverse, episodeAt, get, pictures, post } from "./episodes";
import { login } from "./helpers";
import { fetchBytes, sha256Hex } from "./media";

// M7-03: the page of a shot. A take shows its exact request, its references and what was
// checked; a video made freely in the Lab is adopted, checked like the others, and keeps its story.

interface Clip {
  unit: { id: string; key: string; duration_s: number; aspect: string };
  takes: {
    id: string;
    status: string;
    generation_id: string;
    checked: boolean;
    clip: { sha256: string } | null;
    adopted_from: { id: string } | null;
  }[];
}
interface Generation {
  id: string;
  status: string;
  request_hash: string;
  spec: { references: { item: { asset_id: string } }[] };
  outputs: { asset: { sha256: string } }[];
}
const firstClip = async (page: Page, episode: string) =>
  (await get<{ clips: Clip[] }>(page, `/episodes/${episode}/clips`)).clips[0]!;

test("a shot shows how its takes were made, and adopts a video of the Lab", async ({
  page,
}, info) => {
  test.setTimeout(240_000);
  await page.setViewportSize({ width: 1440, height: 1500 }); // the whole page in the captures
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
  const { id: universe } = await castUniverse(page, "plan");
  const episode = await episodeAt(page, universe, "Zoé allume le phare", "takes");
  const shot = async (name: string) => {
    const file = info.outputPath(`${name}.png`);
    await page.screenshot({ path: file, fullPage: true });
    await info.attach(name, { path: file, contentType: "image/png" });
  };

  // ----- from the clip to its first shot
  await page.goto(`/e/${episode}?tab=clips`);
  const clip = await firstClip(page, episode);
  await page
    .locator(`[data-testid="clip"][data-unit="${clip.unit.key}"]`)
    .getByTestId("open-shot")
    .first()
    .click();
  await expect(page.getByTestId("shot-title")).toHaveText("Plan 1");
  const takes = page.getByTestId("shot-take");
  await expect(takes).toHaveCount(1);
  await expect(takes.getByTestId("shot-window").first()).toHaveText("1");
  await expect(takes.getByTestId("take-verdict")).toBeVisible();

  // its references and its exact request, as they were sent
  const made = await get<Generation>(page, `/generations/${clip.takes[0]!.generation_id}`);
  const origin = page.getByTestId("take-origin");
  expect(made.spec.references.length).toBeGreaterThan(0);
  await expect(origin.getByTestId("take-reference")).toHaveCount(made.spec.references.length);
  const picture = origin.getByTestId("take-reference").first().locator("img");
  await expect
    .poll(() => picture.evaluate((i: HTMLImageElement) => i.naturalWidth))
    .toBeGreaterThan(0);
  await origin.getByText("Requête exacte").click();
  await expect(origin.getByTestId("inspector-request-body")).toContainText("{");
  await expect(origin.getByTestId("inspector-request-hash")).toHaveAttribute(
    "data-value",
    made.request_hash,
  );
  await expect(origin.getByTestId("looked-at").first()).toBeVisible();
  await shot("plan");

  // ----- in the Lab, from this shot, filmed freely
  await page.getByTestId("open-in-lab").click();
  await expect(page).toHaveURL(/\/lab\/[0-9a-f-]{36}/);
  const exploration = page.url().match(/\/lab\/([0-9a-f-]{36})/)![1]!;
  await expect(page.getByTestId("back-to-shot")).toHaveText("Revenir au plan 1");
  const film = async (duration: number) => {
    const { id } = await post<{ id: string }>(page, "/generations", {
      exploration_id: exploration,
      spec_draft: {
        media: "video",
        operator: "generate",
        backend_id: "fake.video",
        prompt: `Zoé danse devant le phare, ${duration} s`,
        params: { duration, ratio: clip.unit.aspect },
      },
      confirm_usd: 5,
    });
    await expect
      .poll(async () => (await get<Generation>(page, `/generations/${id}`)).status, {
        timeout: 60_000,
      })
      .toBe("completed");
    return id;
  };
  const free = await film(clip.unit.duration_s);
  const other = await film(clip.unit.duration_s === 5 ? 8 : 5);
  await page.getByTestId("back-to-shot").click();
  await expect(page.getByTestId("shot-title")).toHaveText("Plan 1");

  // ----- adopted: one that does not last as long is shown with why
  await page.getByTestId("adopt-open").click();
  const panel = page.getByTestId("adopt-panel");
  await expect(panel.locator(`[data-generation-id="${free}"]`)).toContainText(
    "Filmée à partir de ce plan",
  );
  await panel.getByText(/d’un autre format ou d’une autre durée/).click();
  await expect(panel.locator(`[data-generation-id="${other}"]`)).toBeDisabled();
  await shot("adopter");
  await panel.getByTestId("adopt-video").click();
  await expect(panel).toBeHidden();
  await expect(takes).toHaveCount(2);

  // checked like any clip, with its story, its own request and the very film of the Lab
  await expect(takes.first()).toHaveAttribute("data-status", "needs_review", { timeout: 60_000 });
  await expect(takes.first().getByTestId("adopted-story")).toContainText("Vient du Lab");
  await expect(takes.first().getByTestId("take-verdict")).toBeVisible();
  const lab = await get<Generation>(page, `/generations/${free}`);
  await expect(origin).toHaveAttribute(
    "data-take-id",
    (await takes.first().getAttribute("data-take-id"))!,
  );
  await expect(origin.getByTestId("inspector-request-hash")).toHaveAttribute(
    "data-value",
    lab.request_hash,
  );
  const src = (await takes.first().getByTestId("shot-take-film").getAttribute("src"))!;
  expect(sha256Hex(await fetchBytes(page, src))).toBe(lab.outputs[0]!.asset.sha256);
  await origin.getByText("Origine et suites").click();
  await expect(
    origin.getByTestId("lineage-graph").or(origin.getByTestId("lineage-alone")),
  ).toBeVisible();
  await shot("prises");

  // a click on a shot of the clip goes to its moment
  const windows = takes.first().getByTestId("shot-window");
  await windows.last().click();
  const wanted = await windows.last().getAttribute("title");
  expect(wanted).toMatch(/^Plan \d+, à 0:/);

  // ----- kept: it is the one of the episode
  await takes.first().getByTestId("keep-take").click();
  await expect(takes.first()).toHaveAttribute("data-status", "accepted");
  const after = await firstClip(page, episode);
  expect(after.takes.map((t) => t.status)).toEqual(["accepted", "superseded"]);
  expect(after.takes[0]).toMatchObject({
    generation_id: free,
    checked: true,
    adopted_from: { id: exploration },
  });

  // ----- the next take starts from the validated image, never from a character on white
  const next = page.getByTestId("next-take");
  await expect(next).toContainText("Le clip part de cette image");
  const sent = next.getByTestId("next-reference");
  await expect(sent).toHaveCount(1);
  await expect(sent).toHaveAttribute("data-role", "keyframe");
  await expect
    .poll(() => sent.locator("img").evaluate((i: HTMLImageElement) => i.naturalWidth))
    .toBeGreaterThan(0);
  // A picture added goes with it, and can be taken back.
  const [anyPicture] = await pictures(page);
  await next.getByTestId("next-reference-upload").setInputFiles({
    name: "ambiance.png",
    mimeType: "image/png",
    buffer: await (await page.request.get(`/api/v1/assets/${anyPicture}/content`)).body(),
  });
  await expect(sent).toHaveCount(2, { timeout: 30_000 });
  await expect(next).toContainText("Une image a été ajoutée");
  await shot("prochaine-prise");
  await next.getByRole("button", { name: "Retirer ambiance" }).click();
  await expect(sent).toHaveCount(1);
  // To change who is in it, the drawing is made again: the link shows that very shot.
  await next.getByRole("link", { name: /redessinez/ }).click();
  await expect(page.locator('[data-testid="shot-card"][aria-pressed="true"]')).toHaveCount(1);
  await page.goBack();
  await expect(page.getByTestId("shot-title")).toHaveText("Plan 1");

  // the next shot is one click away
  await page.getByRole("link", { name: "Plan suivant" }).click();
  await expect(page.getByTestId("shot-title")).toHaveText("Plan 2");
});
