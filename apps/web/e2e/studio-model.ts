import { type Locator, type Page, type TestInfo, expect } from "@playwright/test";
import { get, post } from "./episodes";

// What the specs of the studio's two choices share (ST-35, ST-51): the picker, and what is made.

export interface Generation {
  id: string;
  status: string;
  backend_id: string;
  operator: string;
  spec: { params: Record<string, unknown> };
  outputs: { id: string; asset: { id: string; width: number; height: number } }[];
  sheet: { set: string; cells: { key: string }[] } | null;
}

/** The picker of one of the two models. */
export function picker(media: "image" | "video") {
  const bar = (page: Page) => page.getByRole("banner").getByTestId(`${media}-model`);
  const menu = (page: Page) => page.getByTestId(`${media}-model-menu`);
  /** Picks one line of the menu, and waits for the studio to have kept it: a page left before
   * that would lose it. */
  const pick = async (page: Page, radio: Locator) => {
    if (await radio.isChecked()) return;
    const kept = page.waitForResponse(
      (r) => r.request().method() === "PUT" && r.url().endsWith(`/${media}-model`),
    );
    await radio.click();
    expect((await kept).ok()).toBe(true);
  };
  /** Opens the choice from `control` and changes the model, one of its settings, or both; the
   * button says it at once. */
  const choose = async (
    page: Page,
    control: Locator,
    model: string | null,
    setting?: [name: string, value: string],
  ) => {
    await control.click();
    await expect(menu(page)).toBeVisible();
    if (model) {
      await pick(page, menu(page).locator(`[data-backend="${model}"]`).getByRole("radio"));
      await expect(control).toHaveAttribute("data-backend", model);
    }
    if (setting) {
      const [name, value] = setting;
      await pick(
        page,
        menu(page)
          .locator(`[data-manner="${name}"]`)
          .getByRole("radio", { name: new RegExp(`^${value}`) }),
      );
      await expect(control).toContainText(value);
    }
    await page.keyboard.press("Escape");
    await expect(menu(page)).toHaveCount(0);
  };
  return { bar, menu, choose };
}

export const detail = (page: Page, id: string) => get<Generation>(page, `/generations/${id}`);

/** Every generation of an exploration, the newest first. */
export async function made(page: Page, exploration: string): Promise<Generation[]> {
  const { items } = await get<{ items: { id: string }[] }>(
    page,
    `/generations?exploration_id=${exploration}&limit=50`,
  );
  return Promise.all(items.map((g) => detail(page, g.id)));
}

/** The newest generation once `count` exist and it is done. */
export async function newest(page: Page, exploration: string, count: number): Promise<Generation> {
  await expect
    .poll(
      async () => {
        const all = await made(page, exploration);
        return all.length === count && all[0]!.status === "completed" ? "done" : all.length;
      },
      { timeout: 60_000 },
    )
    .toBe("done");
  return (await made(page, exploration))[0]!;
}

export async function shot(page: Page, info: TestInfo, name: string) {
  const path = info.outputPath(`${name}.png`);
  await page.screenshot({ path });
  await info.attach(name, { path, contentType: "image/png" });
}

export async function universe(page: Page) {
  const slug = `modele-${Date.now().toString(36)}${Math.floor(Math.random() * 1296).toString(36)}`;
  const { id } = await post<{ id: string }>(page, "/universes", { slug, name: slug });
  return { id, slug };
}
