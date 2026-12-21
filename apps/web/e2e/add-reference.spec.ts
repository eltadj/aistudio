import { expect, test, type Page } from "@playwright/test";
import { E2E_ALLOWED_EMAIL } from "../playwright.config";
import { login } from "./helpers";
import { fetchBytes, sha256Hex } from "./media";

// « Ajouter aux références » (ST-19) on the seeded Moon Laundromat universe: an image made in
// the Lab opens in the viewer and becomes, in one gesture, an approved « Plan du lieu » of the
// laundromat (a place, so its roles are a place's). The reference the API holds is that
// image, approved; the form then counts it among the place's active references.

interface CapsulePage {
  items: { asset: { id: string }; role: string; status: string; source_output_id: string }[];
}

async function api<T>(page: Page, path: string): Promise<T> {
  const response = await page.request.get(path);
  expect(response.ok(), await response.text()).toBe(true);
  return (await response.json()) as T;
}

test.beforeEach(async ({ page }) => {
  await login(page, E2E_ALLOWED_EMAIL);
  await expect(page).toHaveURL(/\/$/);
});

test("an image of the Lab becomes an approved reference of a place, from the viewer, in one gesture", async ({
  page,
}) => {
  test.setTimeout(120_000);
  await page.goto("/u/moon-laundromat/lab");
  await page.getByTestId("lab-new").click();
  await page.getByRole("menuitem", { name: "Exploration libre" }).click();
  await expect(page).toHaveURL(/\/u\/moon-laundromat\/lab\/[0-9a-f-]{36}$/);
  // Unique per run: the fake makes the same image for the same prompt, and the database stays.
  const prompt = `la laverie vue de la rue, la nuit (${Date.now()})`;
  await page.getByRole("textbox", { name: "Prompt" }).click();
  await page.keyboard.type(prompt);
  await page.getByTestId("launch").click();
  const group = page.getByTestId("generation-group").first();
  await expect(group).toHaveAttribute("data-status", "completed", { timeout: 60_000 });
  const detail = await api<{ outputs: { id: string; asset: { id: string; sha256: string } }[] }>(
    page,
    `/api/v1/generations/${(await group.getAttribute("data-generation-id"))!}`,
  );
  const output = detail.outputs[0]!;

  // The viewer shows that image large: the bytes on screen are the stored ones.
  await group.getByTestId("output-card").first().locator("[data-output-button]").dblclick();
  const viewer = page.getByTestId("viewer");
  await expect(viewer).toHaveAttribute("data-item-id", output.id);
  const large = page.getByTestId("viewer-image");
  await expect(large).toHaveAttribute("src", `/api/v1/assets/${output.asset.id}/content`);
  const bytes = await fetchBytes(page, (await large.getAttribute("src"))!);
  expect(sha256Hex(bytes)).toBe(output.asset.sha256);

  await viewer.getByTestId("viewer-add-reference").click();
  const form = viewer.getByTestId("add-reference");
  await expect(form).toBeVisible();
  const entity = form.getByTestId("add-reference-entity");
  await entity.selectOption({ label: "Moon Laundromat · Lieu" });
  const placeId = await entity.inputValue();
  // A place's roles, the plan first.
  const roles = form.getByTestId("add-reference-role");
  await expect(roles.first()).toHaveText("Plan du lieu");
  await expect(roles.first()).toHaveAttribute("aria-pressed", "true");
  await expect(form.getByRole("button", { name: "Expression" })).toHaveCount(0);
  const before = await api<CapsulePage>(
    page,
    `/api/v1/entities/${placeId}/capsule?status=approved&limit=200`,
  );
  await expect(form.getByTestId("add-reference-active")).toContainText(
    `Références actives de Moon Laundromat (${before.items.length})`,
  );

  await form.getByTestId("add-reference-submit").click();
  await expect(form.getByTestId("add-reference-done")).toHaveText(
    "Approuvée comme plan du lieu de Moon Laundromat.",
  );
  const after = await api<CapsulePage>(
    page,
    `/api/v1/entities/${placeId}/capsule?status=approved&limit=200`,
  );
  const added = after.items.find((i) => i.asset.id === output.asset.id);
  expect(added).toMatchObject({ role: "plate", status: "approved", source_output_id: output.id });
  await expect(form.getByTestId("add-reference-active")).toContainText(
    `Références actives de Moon Laundromat (${before.items.length + 1})`,
  );
});
