import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { centreColour } from "./fixtures";

// S21 (docs/plan.md 17.5): /dev/ui shows every component in every state. It needs no login:
// it holds frozen data only, and answers 404 when STUDIO_ENV=prod (app/dev/layout.test.ts).
// Its captures are compared in e2e/visual, inside the Playwright Docker image.

async function openGallery(page: Page) {
  const response = await page.goto("/dev/ui");
  expect(response?.status()).toBe(200);
  await expect(page.getByRole("heading", { name: "Galerie de composants" })).toBeVisible();
  await page.evaluate(() => document.fonts.ready);
}

/** Serious and critical axe violations, with the offending nodes, for a readable failure. */
async function seriousViolations(page: Page) {
  const results = await new AxeBuilder({ page }).analyze();
  return results.violations
    .filter((v) => v.impact === "serious" || v.impact === "critical")
    .map((v) => ({ id: v.id, nodes: v.nodes.map((n) => n.target.join(" ")) }));
}

test.describe("component gallery", () => {
  test.beforeEach(async ({ page }) => {
    await openGallery(page);
  });

  test("has no serious accessibility violation", async ({ page }) => {
    test.slow(); // The whole gallery is read twice, and it grows with every component.
    expect(await seriousViolations(page)).toEqual([]);
    // Identity card open (portal content).
    await page.getByTestId("section-mention-pill").getByText("Mira").first().hover();
    await expect(page.locator('[data-slot="mention-card"]')).toBeVisible();
    expect(await seriousViolations(page)).toEqual([]);
  });

  test("lifecycle badges: one label per state, version only on canonical", async ({ page }) => {
    const section = page.getByTestId("section-lifecycle-badge");
    const badges = section.locator('[data-slot="lifecycle-badge"]');
    await expect(badges).toHaveCount(12);
    const states: [string, string][] = [
      ["draft", "Brouillon"],
      ["candidate", "Candidat"],
      ["approved", "Approuvé"],
      ["canonical", "Canon"],
      ["archived", "Archivé"],
    ];
    for (const [state, label] of states) {
      await expect(badges.filter({ hasText: label }).first()).toHaveAttribute(
        "data-lifecycle",
        state,
      );
      await expect(section.getByRole("img", { name: label, exact: true })).toBeVisible();
    }
    await expect(section.getByText("Canon v2")).toBeVisible();
    await expect(section.getByRole("img", { name: "Canon v2" })).toBeVisible();
    await expect(section.getByText(/v\d/)).toHaveCount(1);
  });

  test("cost chips: amber estimate before, neutral amount after", async ({ page }) => {
    const chips = page.getByTestId("section-cost-chip").locator('[data-slot="cost-chip"]');
    await expect(chips).toHaveText([
      "environ 0,16 $",
      "environ 12,40 $",
      "environ < 0,01 $",
      "environ estimation en cours",
      "0,16 $",
      "0,00 $",
    ]);
    await expect(chips.nth(0)).toHaveAttribute("data-state", "estimate");
    await expect(chips.nth(3)).toHaveAttribute("aria-busy", "true");
    await expect(chips.nth(4)).toHaveAttribute("data-state", "settled");
    const amber = await chips.nth(0).evaluate((el) => getComputedStyle(el).color);
    const neutral = await chips.nth(4).evaluate((el) => getComputedStyle(el).color);
    expect(amber).toBe("rgb(251, 191, 36)");
    expect(neutral).toBe("rgb(232, 234, 240)");
  });

  test("a suggested tag is accepted or refused in one click", async ({ page }) => {
    const section = page.getByTestId("section-tag-chip");
    const tags = section.locator('[data-slot="tag-chip"]');
    const suggested = section.locator('[data-slot="suggested-tag-chip"]');
    await expect(tags).toHaveText(["laverie", /écharpe rouge/, /cheveux courts/]);
    await expect(suggested).toHaveCount(2);

    await section.getByRole("button", { name: "Accepter le tag sourire en coin" }).click();
    await expect(tags.last()).toContainText("sourire en coin");
    await section.getByRole("button", { name: "Refuser le tag tablier bleu" }).click();
    await expect(suggested).toHaveCount(0);
    await expect(tags).toHaveCount(4);

    await section.getByRole("button", { name: "Retirer le tag écharpe rouge" }).click();
    await expect(tags).toHaveCount(3);
  });

  test("a mention is bound to its entity and shows its identity card", async ({ page }) => {
    const pill = page
      .getByTestId("section-mention-pill")
      .locator('[data-slot="mention-pill"]')
      .first();
    await expect(pill).toHaveAttribute("data-entity-id", "0b6f3c1e-1d2a-4c55-9a39-5f1d2a6b7c01");
    await expect(pill.getByRole("img", { name: "Canon v2" })).toBeVisible();

    // Keyboard first: focus opens the card as hovering does.
    const card = page.locator('[data-slot="mention-card"]');
    await expect(async () => {
      await pill.blur(); // focused before the page listens, it would stay without its card
      await pill.focus();
      await expect(card).toBeVisible({ timeout: 1_000 });
    }).toPass({ timeout: 15_000 });
    await expect(card).toHaveAttribute("data-entity-id", "0b6f3c1e-1d2a-4c55-9a39-5f1d2a6b7c01");
    await expect(card).toContainText("Personnage");
    await expect(card).toContainText("Gérante de la laverie");
  });

  test("the angle compass turns with the arrow keys", async ({ page }) => {
    const section = page.getByTestId("section-meta-row");
    const compass = section.getByRole("slider", { name: "Angle de vue", exact: true });
    await expect(compass).toHaveAttribute("aria-valuetext", "Trois-quarts, 45°");
    await compass.focus();
    await page.keyboard.press("ArrowRight");
    await expect(compass).toHaveAttribute("aria-valuenow", "90");
    await expect(compass).toHaveAttribute("aria-valuetext", "Profil, 90°");
    await page.keyboard.press("ArrowLeft");
    await page.keyboard.press("ArrowLeft");
    await expect(compass).toHaveAttribute("aria-valuenow", "0");
    await expect(section.getByText("Face · 0°")).toBeVisible();
    await expect(
      section.getByRole("slider", { name: "Angle de vue en lecture seule" }),
    ).toHaveAttribute("aria-valuetext", "Profil, \u221290°");

    const auto = section.locator('[data-slot="meta-row"][data-origin="auto"]');
    await expect(auto).toHaveCount(2);
    await expect(auto.first().getByText("auto", { exact: true })).toBeVisible();

    const expression = section.getByRole("combobox", { name: "Expression" });
    await expression.selectOption("fear");
    await expect(expression).toHaveValue("fear");
    // A free value stays visible as itself.
    await expect(section.getByRole("combobox", { name: "Pose" })).toHaveValue("danse");
  });

  test("reference chips show who chose them and how long they last", async ({ page }) => {
    const chips = page.getByTestId("section-ref-chip").locator('[data-slot="ref-chip"]');
    await expect(chips).toHaveCount(5);
    const looks = await chips.evaluateAll((els) =>
      els.map((el) => [el.dataset.origin, el.dataset.temporary ?? null]),
    );
    expect(looks).toEqual([
      ["auto", null],
      ["manual", null],
      ["manual", "this_generation"],
      ["manual", "pinned"],
      ["auto", "this_generation"],
    ]);
    await expect(chips.nth(0)).toContainText("auto");
    await expect(chips.nth(1)).toContainText("manuel");
    await expect(chips.nth(2)).toContainText("cette génération");
    await expect(chips.nth(3)).toContainText("épinglée");
    await expect(chips.nth(0)).toHaveAttribute("title", /Référence officielle/);
  });

  test("selection: the context chip follows the demo grid", async ({ page }) => {
    const section = page.getByTestId("section-selection");
    const grid = section.getByRole("listbox", { name: "Grille de démonstration" });
    const live = section.getByTestId("claude-context").first();
    await expect(grid.locator('[aria-selected="true"]')).toHaveCount(2);
    await expect(live).toContainText("1 image, 1 référence");
    await grid
      .getByRole("option")
      .nth(3)
      .click({ modifiers: ["Shift"] });
    await expect(grid.locator('[aria-selected="true"]')).toHaveCount(2);
    await expect(live.getByTestId("context-thumb")).toHaveCount(2);
    await live.getByRole("button", { name: "Vider la sélection" }).click();
    await expect(live).toHaveText("Contexte : aucune sélection");
    // Static states: empty, one image of a known subject, and six items shown as four thumbnails and "+2".
    const mixed = section.getByTestId("claude-context").last();
    await expect(mixed.getByTestId("context-thumb")).toHaveCount(4);
    await expect(mixed).toContainText("+2");
    await expect(mixed).toContainText("1 entité, 3 images, 2 références");
  });

  test("jobs: one look per status, pause and cancel only while active", async ({ page }) => {
    const jobs = page.getByTestId("section-job-progress").locator('[data-slot="job-progress"]');
    await expect(jobs).toHaveCount(8);
    const statuses = await jobs.evaluateAll((els) => els.map((el) => el.dataset.status));
    expect(statuses).toEqual([
      "queued",
      "submitted",
      "running",
      "running",
      "completed",
      "failed",
      "budget_blocked",
      "cancelled",
    ]);
    const running = jobs.nth(2);
    await expect(running).toContainText("7/10");
    await expect(running).toContainText("70 %");
    await expect(running.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "70");
    await expect(jobs.nth(3).getByRole("progressbar")).not.toHaveAttribute("aria-valuenow");
    await expect(
      jobs.nth(4).getByRole("img", { name: "Résultat de Concepts de Mira" }),
    ).toBeVisible();
    await expect(jobs.nth(4).locator('[data-slot="cost-chip"]')).toHaveAttribute(
      "data-state",
      "settled",
    );
    await expect(jobs.nth(5)).toContainText("refusé la consigne");
    // An old failure says so, and none looks paid (ST-26).
    await expect(jobs.nth(5).getByTestId("job-when")).toContainText("il y a 23 h");
    for (const i of [5, 6, 7]) {
      await expect(jobs.nth(i).getByTestId("job-unpaid")).toHaveText("Rien de réglé");
      await expect(jobs.nth(i).locator('[data-slot="cost-chip"]')).toHaveCount(0);
    }
    await expect(jobs.nth(5).getByRole("button", { name: "Changer de modèle" })).toBeVisible();
    await expect(jobs.nth(6)).toContainText("Plafond du Lab atteint");

    for (const i of [0, 1, 2, 3]) {
      await expect(jobs.nth(i).getByRole("button", { name: /^Annuler / })).toBeVisible();
    }
    for (const i of [4, 5, 6, 7]) {
      await expect(
        jobs.nth(i).getByRole("button", { name: /^(Annuler|Mettre en pause) / }),
      ).toHaveCount(0);
    }
  });

  test("stream status: connecting, live, cut", async ({ page }) => {
    const states = page.getByTestId("section-stream-status").getByTestId("stream-status");
    await expect(states).toHaveText(["Connexion…", "En direct", "Hors ligne"]);
    expect(await states.evaluateAll((els) => els.map((el) => el.dataset.state))).toEqual([
      "connecting",
      "open",
      "closed",
    ]);
  });

  test("prompt editor: pills bound to ids, a read-only view, the @ picker's states", async ({
    page,
  }) => {
    const section = page.getByTestId("section-prompt-editor");
    const filled = section.getByRole("textbox", { name: "Prompt avec mentions" });
    await expect(filled.locator('[data-slot="mention-pill"]')).toHaveText([/Mira/, /Gus/]);
    await expect(filled.locator("[data-prompt-ref]")).toHaveText("image");
    const view = section.locator('[data-slot="prompt-view"]');
    await expect(view).toContainText("plie le linge pendant que");
    await expect(view.locator('[data-slot="mention-pill"]')).toHaveCount(2);
    const menus = section.getByTestId("mention-menu");
    await expect(menus.nth(0).getByRole("option")).toHaveCount(4);
    await expect(menus.nth(0).getByRole("option", { selected: true })).toHaveText(/Gus/);
    await expect(menus.nth(1)).toHaveText("Recherche…");
    await expect(menus.nth(2)).toHaveText("Aucune entité pour « zz ».");
    await expect(menus.nth(3)).toHaveText("Ouvrez un univers pour mentionner ses entités.");

    // The empty box mentions from the fixed list.
    const empty = section.getByRole("textbox", { name: "Prompt vide" });
    await empty.click();
    await page.keyboard.type("@gu");
    const picker = page.locator('body > [data-testid="mention-menu"]');
    await expect(picker.getByRole("option")).toHaveText([/Gus/]);
    await page.keyboard.press("Enter");
    await expect(empty.locator('[data-slot="mention-pill"]')).toHaveText(/Gus/);
  });

  test("library cards in every lifecycle, images at their ratio; filters keep their state", async ({
    page,
  }) => {
    const section = page.getByTestId("section-library");
    const cards = section.getByTestId("entity-card");
    // Mira's capsule entered the canon at version 2: the seal carries it.
    await expect(cards.locator('[data-slot="lifecycle-badge"]')).toHaveText([
      "Canon v2",
      "Approuvé",
      "Candidat",
      "Brouillon",
      "Archivé",
    ]);
    // Card images load lazily: bring them on screen first.
    await section.scrollIntoViewIfNeeded();
    const mira = cards.filter({ hasText: "Mira" }).getByTestId("entity-card-image");
    expect(await centreColour(mira)).toBe("#e0a020");
    const portrait = (await mira.boundingBox())!;
    expect(portrait.width / portrait.height).toBeCloseTo(3 / 4, 2);
    const laverie = cards.filter({ hasText: "La laverie" }).getByTestId("entity-card-image");
    expect(await centreColour(laverie)).toBe("#2f6f8f");
    const landscape = (await laverie.boundingBox())!;
    expect(landscape.width / landscape.height).toBeCloseTo(16 / 9, 1);
    await expect(cards.filter({ hasText: "Mira" })).toContainText("14 réf. · 2 officielles");
    await expect(cards.filter({ hasText: "Zoé" })).toContainText("2 réf. · 4 à valider");
    await expect(cards.filter({ hasText: "Nouveau personnage" })).toHaveClass(/border-dashed/);

    const kind = (value: string) =>
      section.locator(`[data-testid="kind-filter"][data-value="${value}"]`);
    await expect(kind("character")).toHaveAttribute("aria-pressed", "true");
    await expect(kind("creature")).toHaveText(/Créatures\s*1/);
    await kind("location").click();
    await expect(kind("location")).toHaveAttribute("aria-pressed", "true");
    await expect(kind("character")).toHaveAttribute("aria-pressed", "false");
    const progress = section.locator('[data-testid="lifecycle-filter"][data-value="progress"]');
    await expect(progress).toHaveAttribute("aria-pressed", "false");
    await progress.click();
    await expect(progress).toHaveAttribute("aria-pressed", "true");
    await section.getByRole("button", { name: "Retirer le tag ciré jaune" }).click();
    await expect(
      section.locator('[data-slot="tag-chip"]').filter({ hasText: "ciré jaune" }),
    ).toHaveCount(
      1, // still on Mira's card
    );
  });
});

test.describe("component gallery: Creative Lab", () => {
  test.beforeEach(async ({ page }) => {
    await openGallery(page);
  });

  test("exploration cards: whole cover in a 4:3 frame, initials without one, archived said", async ({
    page,
  }) => {
    const section = page.getByTestId("section-lab-explorations");
    await section.scrollIntoViewIfNeeded();
    const cards = section.getByTestId("exploration-card");
    await expect(cards).toHaveCount(4);
    const cover = cards.first().getByTestId("exploration-cover");
    expect(await centreColour(cover)).toBe("#8a6fb0");
    const frame = (await cover.boundingBox())!;
    expect(frame.width / frame.height).toBeCloseTo(4 / 3, 1);
    await expect(cards.first()).toContainText("12 générations");
    await expect(cards.nth(2)).toContainText("Aucune génération");
    await expect(cards.nth(3)).toContainText("archivée");
  });

  test("references and the paid button in each state", async ({ page }) => {
    const section = page.getByTestId("section-lab-composer");
    // The medium: video chosen, then image; a medium without a model stays disabled.
    const [both, imageOnly] = await section.getByTestId("media-switch").all();
    await expect(both!.locator('[aria-pressed="true"]')).toHaveText("Vidéo");
    await both!.getByRole("button", { name: "Image" }).click();
    await expect(both!.locator('[aria-pressed="true"]')).toHaveText("Image");
    await expect(imageOnly!.getByRole("button", { name: "Vidéo" })).toBeDisabled();
    await expect(imageOnly!.getByRole("button", { name: "Vidéo" })).toHaveAttribute(
      "title",
      "Aucun modèle de vidéo n’est disponible ici.",
    );
    const tray = section.getByTestId("reference-tray").first();
    await expect(tray.getByTestId("planned-reference")).toHaveCount(3);
    await expect(tray.locator('[data-source="auto"]')).toHaveCount(2);
    await expect(tray.locator('[data-source="manual"][data-scope="temporary"]')).toHaveCount(1);
    await expect(section.getByTestId("reference-problems")).toContainText("Gus");
    // ST-16: where each reference goes; one that would not go is said.
    await expect(tray.getByTestId("reference-endpoint")).toHaveText("Le modèle les reçoit toutes.");
    await expect(tray.getByTestId("reference-endpoint")).toHaveAttribute(
      "title",
      /reference-to-video/,
    );
    expect(
      await tray
        .getByTestId("planned-reference")
        .evaluateAll((nodes) => nodes.map((n) => n.dataset.field)),
    ).toEqual(["reference_image_urls[0]", "reference_image_urls[1]", "reference_image_urls[2]"]);
    const lossy = section.getByTestId("reference-tray").nth(2);
    await expect(lossy.locator('[data-lost="true"]')).toHaveCount(1);
    await expect(lossy.locator('[data-lost="true"]')).toHaveAttribute("data-tag", "@Image3");
    await expect(lossy.locator('[data-lost="true"]')).toContainText("ne part pas");
    // ST-23: a whole identity card takes one line until it is unfolded.
    const many = section.getByTestId("reference-tray").nth(3);
    await expect(many.getByTestId("planned-reference")).toHaveCount(13);
    await expect(many.locator('[data-slot="ref-chip"]')).toHaveCount(0);
    await many.getByTestId("reference-fold").click();
    await expect(many.locator('[data-slot="ref-chip"]')).toHaveCount(13);
    await many.getByRole("button", { name: "Replier" }).click();
    await expect(many.locator('[data-slot="ref-chip"]')).toHaveCount(0);

    const launch = section.getByRole("button", { name: "Générer" });
    await expect(launch).toHaveCount(4);
    await expect(launch.first()).toBeEnabled();
    for (const i of [1, 2, 3]) await expect(launch.nth(i)).toBeDisabled();
    await expect(section.getByRole("button", { name: /Lancement/ })).toBeDisabled();
    const confirm = section.getByRole("alertdialog", { name: "Confirmer la dépense" });
    await expect(confirm).toContainText("2,40");
    await expect(section).toContainText("Plafond du Lab atteint");
  });

  test("generation groups: outputs at their ratio, skeletons while waiting, failures said", async ({
    page,
  }) => {
    const section = page.getByTestId("section-lab-gallery");
    await section.scrollIntoViewIfNeeded();
    const groups = section.getByTestId("generation-group");
    await expect(groups).toHaveCount(7);
    const statuses = await groups.evaluateAll((nodes) => nodes.map((n) => n.dataset.status));
    expect(statuses).toEqual([
      "completed",
      "running",
      "queued",
      "failed",
      "budget_blocked",
      "running",
      "completed",
    ]);

    const done = groups.nth(0).getByTestId("output-card");
    await expect(done).toHaveCount(4);
    const first = done.first().locator("img");
    expect(await centreColour(first)).toBe("#8a6fb0");
    const box = (await first.boundingBox())!;
    expect(box.width / box.height).toBeCloseTo(832 / 1216, 1);
    await expect(done.first().getByTestId("kept-mark")).toBeVisible();
    await expect(done.nth(1).locator("[data-output-button]")).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await done.nth(2).locator("[data-output-button]").click();
    await expect(done.nth(2).locator("[data-output-button]")).toHaveAttribute(
      "aria-pressed",
      "true",
    );

    await expect(groups.nth(1).getByTestId("output-card")).toHaveCount(1);
    await expect(groups.nth(1).getByTestId("output-skeleton")).toHaveCount(3);
    await expect(groups.nth(2).getByTestId("output-skeleton")).toHaveCount(4);
    // A provider refusal is explained, with the fix to try; the technical text stays folded.
    await expect(groups.nth(3)).toContainText("aucune image ni aucun son de référence");
    await expect(groups.nth(3).getByTestId("generation-failure-hint")).toContainText(
      "Mentionnez un personnage",
    );
    await expect(groups.nth(3).getByText("At least one reference image")).toBeHidden();
    await groups.nth(3).getByText("Détail technique").click();
    await expect(groups.nth(3).getByText(/At least one reference image/)).toBeVisible();
    await expect(groups.nth(4)).toContainText("plafond du Lab atteint");

    // A video shot (L1-11): awaited at its 16:9 ratio, then a card with its duration.
    const rendering = groups.nth(5);
    await expect(rendering.getByTestId("generation-video")).toHaveText("6 s · 16:9");
    const skeleton = (await rendering.getByTestId("output-skeleton").boundingBox())!;
    expect(skeleton.width / skeleton.height).toBeCloseTo(16 / 9, 1);
    const clip = groups.nth(6).getByTestId("media-card");
    await expect(clip).toHaveAttribute("data-kind", "video");
    await expect(clip).toContainText("0:06");
    const shown = (await clip.boundingBox())!;
    expect(shown.width / shown.height).toBeCloseTo(16 / 9, 1);
  });
});

test.describe("component gallery: guided journey", () => {
  test.beforeEach(async ({ page }) => {
    await openGallery(page);
  });

  test("phases done, current and to come, the views of each; resume cards", async ({ page }) => {
    const section = page.getByTestId("section-journey-rail");
    const phases = section.getByTestId("journey-phases");
    await expect(phases).toHaveCount(3);
    expect(
      await phases
        .nth(1)
        .locator("[data-phase]")
        .evaluateAll((all) => all.map((p) => (p as HTMLElement).dataset.state)),
    ).toEqual(["done", "done", "current", "todo", "todo"]);
    // The journey is not linear: every phase opens.
    for (const phase of await phases.nth(1).locator("[data-phase]").all())
      await expect(phase).toBeEnabled();
    const rails = section.getByTestId("journey-rail");
    await expect(rails).toHaveCount(3);
    await expect(rails.nth(0).locator('[aria-current="step"]')).toHaveAttribute(
      "data-key",
      "describe",
    );
    await expect(rails.nth(1).locator('[aria-current="step"]')).toHaveAttribute(
      "data-key",
      "sheet",
    );
    for (const key of ["tags", "references"])
      await expect(rails.nth(1).locator(`[data-key="${key}"]`)).toBeEnabled();

    const cards = section.getByTestId("resume-card");
    await expect(cards).toHaveCount(2);
    await expect(cards.first()).toHaveAttribute("data-step", "7");
    await expect(cards.first()).toContainText("Planche · étape 3 sur 5");
    const cover = cards.first().locator("img");
    await cover.scrollIntoViewIfNeeded();
    expect(await centreColour(cover)).toBe("#6f9a8a");
    await expect(cards.nth(1).locator("img")).toHaveCount(0);
  });

  test("profile card: Claude's proposal in violet, palette swatches, saved profile read-only", async ({
    page,
  }) => {
    const section = page.getByTestId("section-journey-profile");
    const cards = section.getByTestId("profile-card");
    await expect(cards).toHaveCount(2);
    await expect(cards.first()).toHaveAttribute("data-origin", "claude");
    await expect(
      cards
        .first()
        .getByTestId("profile-palette")
        .getByRole("button", { name: /^Retirer #/ }),
    ).toHaveCount(3);
    await expect(cards.first().getByTestId("profile-apply")).toBeEnabled();
    await expect(cards.first().getByRole("button", { name: "Régénérer" })).toBeEnabled();
    await expect(cards.nth(1)).toHaveAttribute("data-origin", "saved");
    await expect(cards.nth(1).getByTestId("profile-apply")).toBeDisabled();
  });

  test("comparison: ticks in the gallery, three panes side by side, zoom applied to each", async ({
    page,
  }) => {
    const section = page.getByTestId("section-journey-compare");
    const ticks = section.getByTestId("compare-toggle");
    await expect(ticks).toHaveCount(4);
    await expect(ticks.nth(0)).toBeChecked();
    await expect(ticks.nth(2)).not.toBeChecked();
    await ticks.nth(2).click();
    await expect(ticks.nth(2)).toBeChecked();

    const panes = section.getByTestId("compare-pane");
    await expect(panes).toHaveCount(3);
    const images = section.getByTestId("compare-image");
    await images.first().scrollIntoViewIfNeeded();
    const colours = [];
    for (const i of [0, 1, 2]) colours.push(await centreColour(images.nth(i)));
    expect(colours).toEqual(["#8a6fb0", "#6f9a8a", "#a8a49a"]);
    const boxes = await Promise.all(
      [0, 1, 2].map(async (i) => (await panes.nth(i).boundingBox())!),
    );
    expect(boxes[1]!.x).toBeGreaterThan(boxes[0]!.x);
    expect(boxes[2]!.x).toBeGreaterThan(boxes[1]!.x);
    await expect(panes.nth(1).getByTestId("choose-concept")).toContainText(/choisi/i);

    await section.getByTestId("compare-zoom-in").click();
    await expect(section.getByTestId("compare-zoom")).toContainText("125");
    for (const i of [0, 1, 2])
      await expect(images.nth(i)).toHaveCSS("transform", /matrix\(1\.25, 0, 0, 1\.25/);
  });

  test("sheet progress: done cells show their image, the rest wait; kept, suspicious, versions, paused, cancelled and old sheets said", async ({
    page,
  }) => {
    const section = page.getByTestId("section-journey-sheet");
    const progress = section.getByTestId("sheet-progress");
    await expect(progress).toHaveCount(6);
    const running = progress.first();
    await expect(running.getByTestId("sheet-count")).toHaveText("4/13");
    await expect(running.getByTestId("sheet-kept")).toHaveText("1");
    const states = await running
      .getByTestId("sheet-cell")
      .evaluateAll((cells) => cells.map((c) => (c as HTMLElement).dataset.state));
    expect(states).toEqual([
      ...Array(3).fill("done"),
      ...Array(2).fill("running"),
      ...Array(8).fill("waiting"),
    ]);
    const yaws = await running
      .locator('[data-testid="sheet-cell"][data-yaw]')
      .evaluateAll((cells) => cells.map((c) => Number((c as HTMLElement).dataset.yaw)));
    expect(yaws).toEqual([0, -45, 45, -90, 90, 180]);
    const cell = (key: string) => running.locator(`[data-testid="sheet-cell"][data-key="${key}"]`);
    await expect(cell("front")).toHaveAttribute("data-chosen", "true");
    await expect(cell("front")).toHaveAttribute("data-reference", "approved");
    await expect(cell("front").getByTestId("cell-reference")).toHaveText("Validée");
    await expect(cell("front").getByRole("button", { name: /^Valider/ })).toHaveCount(0);
    await expect(
      cell("three_quarter_left").getByRole("button", { name: "Valider Trois-quarts gauche" }),
    ).toBeEnabled();
    const stage = running.getByTestId("cell-stage");
    const show = async (key: string) => {
      await cell(key).getByTestId("cell-select").click();
      await expect(stage).toHaveAttribute("data-key", key);
    };
    await expect(cell("three_quarter_right")).toHaveAttribute("data-issues", "several");
    await expect(cell("three_quarter_right").getByTestId("cell-status")).toHaveText("à vérifier");
    await show("three_quarter_right");
    await expect(stage.getByTestId("cell-issues")).toContainText("plusieurs silhouettes");
    // The doubt is beside the button that answers it (ST-25); from the small image, it is read
    // first.
    await expect(stage.getByTestId("stage-approve")).toHaveText("Valider quand même");
    await show("front");
    await cell("three_quarter_right").getByTestId("cell-check").click();
    await expect(stage).toHaveAttribute("data-key", "three_quarter_right");
    await expect(cell("profile_left")).toHaveAttribute("data-issues", "duplicate");
    await expect(cell("profile_left")).toContainText("nouvelle version");
    await show("three_quarter_left");
    await expect(stage.getByTestId("cell-version")).toHaveCount(2);
    await expect(stage.getByTestId("stage-regenerate")).toHaveAttribute("title", /environ 0,04/);
    const firstImage = cell("front").locator("img");
    await firstImage.scrollIntoViewIfNeeded();
    expect(await centreColour(firstImage)).toBe("#8a6fb0");

    // ST-18 · A click opens the cell large, among the sheet's images, with the cell's actions;
    // C sets it beside another, G shows the whole sheet.
    const left = cell("three_quarter_left");
    const leftColour = await centreColour(left.locator("img").first());
    await show("three_quarter_left");
    await stage.getByTestId("media-open").click();
    const viewer = page.getByTestId("viewer");
    await expect(viewer).toHaveAttribute(
      "data-item-id",
      (await left.getAttribute("data-output-id"))!,
    );
    expect(await centreColour(page.getByTestId("viewer-image"))).toBe(leftColour);
    await expect(viewer.getByTestId("viewer-approve")).toBeVisible();
    await expect(viewer.getByTestId("viewer-regenerate")).toContainText("0,04");
    await page.keyboard.press("c");
    await page.keyboard.press("ArrowLeft");
    const panes = viewer.getByTestId("viewer-compare-pane");
    await expect(panes).toHaveCount(2);
    expect(await centreColour(panes.nth(0).locator("img"))).toBe(leftColour);
    expect(await centreColour(panes.nth(1).locator("img"))).toBe("#8a6fb0");
    await page.keyboard.press("c");
    await page.keyboard.press("g");
    const withImage = await running.locator('[data-testid="sheet-cell"][data-output-id]').count();
    await expect(viewer.getByTestId("viewer-grid-item")).toHaveCount(withImage);
    await page.keyboard.press("Escape");
    await expect(viewer).toBeHidden();
    await expect(progress.nth(1).getByTestId("relaunch-unkept")).toContainText(
      "Refaire les 11 non validées",
    );
    await expect(progress.nth(2).getByRole("button", { name: "Reprendre" })).toBeVisible();
    await expect(progress.nth(3).locator('[data-state="cancelled"]')).toHaveCount(4);
    await expect(progress.nth(3).getByRole("alert")).toContainText("orchestrateur");
    // ST-25 · After « Refaire »: the new version in large with the choice, a failure and a
    // refusal said on their image, which stays.
    const remade = progress.nth(4);
    const large = remade.getByTestId("cell-stage");
    const pick = async (key: string) => {
      await remade.locator(`[data-key="${key}"]`).getByTestId("cell-select").click();
      await expect(large).toHaveAttribute("data-key", key);
    };
    await expect(large).toHaveAttribute("data-key", "front");
    await expect(large).toHaveAttribute("data-output-id", "g-views-1-o1");
    await expect(large.getByTestId("stage-approve")).toHaveText("Valider la nouvelle");
    await expect(large.getByTestId("stage-keep-former")).toBeVisible();
    await large.getByTestId("cell-version").nth(1).click();
    await expect(large).toHaveAttribute("data-output-id", "g-views-0-o0");
    await expect(large).toContainText("Validée");
    await pick("three_quarter_left");
    await expect(large.getByTestId("cell-missed")).toContainText("Le service a refusé");
    await expect(large.getByTestId("cell-missed")).toContainText("n’a rien coûté");
    await pick("three_quarter_right");
    await expect(large.getByTestId("cell-note")).toContainText("n’est pas partie");
    await expect(remade.getByTestId("validate-all")).toHaveText("Valider les 2 sans remarque");
    const old = section.getByTestId("old-sheets");
    await expect(old.getByTestId("old-sheet-image")).toHaveCount(3);
    await expect(old).toContainText("une image peut contenir la planche entière");
    await expect(old.getByRole("button", { name: "Valider pour « Face »" })).toBeVisible();
  });
});

test.describe("component gallery: references and capsule", () => {
  const ARTHUR = "#8a6fb0";
  const STRANGER = "#4a8a3f";

  test.beforeEach(async ({ page }) => {
    await openGallery(page);
  });

  test("identity gauge and review panel: candidate, reasons 1 to 9, no score, Claude's analysis, anchor confirmation", async ({
    page,
  }) => {
    const section = page.getByTestId("section-capsule-review");
    const gauges = section.getByTestId("gauge-demo").getByTestId("identity-gauge");
    await expect(gauges).toHaveCount(4);
    // Without an embedder there is no score and the gauge says why (ST-17).
    await expect(gauges.nth(3)).toHaveAttribute("data-measured", "false");
    await expect(gauges.nth(3)).toContainText("pas de score");
    await expect(gauges.nth(3).getByRole("meter")).toHaveCount(0);
    await expect(gauges.nth(0)).toContainText("non mesurée");
    await expect(gauges.nth(1)).toHaveAttribute("data-below", "false");
    await expect(gauges.nth(2)).toHaveAttribute("data-below", "true");
    await expect(gauges.nth(2).getByTestId("identity-below")).toBeVisible();

    const panels = section.getByTestId("review-panel");
    await expect(panels).toHaveCount(5);
    await expect(panels.nth(0)).toHaveAttribute("data-status", "candidate");
    await expect(panels.nth(0).getByTestId("review-approve")).toBeEnabled();
    await expect(panels.nth(0).getByTestId("review-position")).toHaveText("1/5");
    const image = panels.nth(0).locator("img").nth(1);
    await image.scrollIntoViewIfNeeded();
    expect(await centreColour(image)).toBe(ARTHUR);
    await expect(panels.nth(0).getByTestId("review-anchor")).toHaveCount(1);

    await expect(panels.nth(1).getByTestId("reject-reason")).toHaveCount(9);
    await expect(panels.nth(1).getByTestId("reject-reason").first()).toContainText(
      "Identité différente",
    );
    const stranger = panels.nth(1).locator("img").nth(1);
    await stranger.scrollIntoViewIfNeeded();
    expect(await centreColour(stranger)).toBe(STRANGER);

    // No score: the image beside the anchor, and Claude's analysis priced before launch.
    const unmeasured = panels.nth(2);
    await expect(unmeasured.getByTestId("identity-unmeasured")).toBeVisible();
    await expect(unmeasured.getByRole("meter")).toHaveCount(0);
    const anchor = unmeasured.getByTestId("review-anchor").locator("img");
    await anchor.scrollIntoViewIfNeeded();
    expect(await centreColour(anchor)).toBe(ARTHUR);
    const ready = unmeasured.getByTestId("identity-analysis");
    await expect(ready).toHaveAttribute("data-state", "ready");
    await expect(ready.getByRole("button", { name: /Analyser avec Claude/ })).toBeEnabled();
    await expect(ready).toContainText("0,14 $");
    // Analysed: five aspects in order, one differs, a summary, and no score anywhere.
    const done = panels.nth(3).getByTestId("identity-analysis");
    await expect(done).toHaveAttribute("data-state", "done");
    await expect(done).toHaveAttribute("data-differs", "1");
    const aspects = done.getByTestId("identity-aspect");
    expect(
      await aspects.evaluateAll((all) =>
        all.map(
          (a) => `${(a as HTMLElement).dataset.aspect}:${(a as HTMLElement).dataset.verdict}`,
        ),
      ),
    ).toEqual(["face:same", "silhouette:unclear", "hair:differs", "clothes:same", "style:same"]);
    await expect(aspects.nth(2)).toContainText("Cheveux");
    await expect(aspects.nth(2)).toContainText("Diffère");
    await expect(done.getByTestId("identity-summary")).toContainText("mèche");
    await expect(done.getByTestId("identity-analysis-basis")).toContainText(
      "Comparée à 2 références approuvées",
    );
    await expect(done).toContainText("sans note ni score");
    await expect(done).not.toContainText(/\d+ ?%|score de/);

    await expect(panels.nth(4).getByTestId("anchor-confirm")).toBeVisible();
    await expect(panels.nth(4).getByRole("alert")).toContainText("seule une personne");
    await panels.nth(4).getByRole("button", { name: "Annuler" }).click();
    await expect(panels.nth(4).getByTestId("anchor-confirm")).toHaveCount(0);
  });

  test("board: proposals ticked, references by role, the flagged view outlined, a decision applied", async ({
    page,
  }) => {
    const section = page.getByTestId("section-capsule-board");
    const tray = section.getByTestId("proposal-tray");
    await expect(tray.getByTestId("proposal-item")).toHaveCount(4);
    await expect(tray.getByTestId("propose-references")).toHaveText(/Proposer 4 références/);
    await tray.getByRole("checkbox").first().uncheck();
    await expect(tray.getByTestId("propose-references")).toHaveText(/Proposer 3 références/);

    const board = section.getByTestId("reference-board");
    await expect(board.getByTestId("board-group")).toHaveCount(3);
    expect(
      await board
        .getByTestId("board-group")
        .evaluateAll((groups) => groups.map((g) => (g as HTMLElement).dataset.role)),
    ).toEqual(["anchor", "view", "expression"]);
    await expect(board).toHaveAttribute("data-candidates", "5");
    await expect(board).toHaveAttribute("data-approved", "4");
    const flagged = board.locator('[data-testid="board-item"][data-below="true"]');
    await expect(flagged).toHaveCount(1);
    await expect(flagged).toHaveAttribute("data-item-id", "profile-right");
    const flaggedImage = flagged.locator("img");
    await flaggedImage.scrollIntoViewIfNeeded();
    expect(await centreColour(flaggedImage)).toBe(STRANGER);

    // The first candidate is shown; approving it moves the count.
    await expect(board.getByTestId("review-panel")).toHaveAttribute("data-item-id", "right");
    await board.getByTestId("review-approve").click();
    await expect(board).toHaveAttribute("data-candidates", "4");
    await expect(board).toHaveAttribute("data-approved", "5");
  });

  test("capsule card: unchecked, incomplete with a flagged view and missing cells, complete, without score", async ({
    page,
  }) => {
    const section = page.getByTestId("section-capsule-card");
    const cards = section.getByTestId("capsule-card");
    await expect(cards).toHaveCount(4);
    await expect(cards.nth(0).getByTestId("capsule-unchecked")).toBeVisible();
    // Every approved reference shows, checked or not; one fills no checklist line (ST-15).
    await expect(cards.nth(0).getByTestId("capsule-approved")).toHaveAttribute("data-count", "5");
    await expect(
      cards.nth(0).locator('[data-testid="capsule-approved-item"][data-outside="true"]'),
    ).toHaveCount(0);
    const outside = cards
      .nth(1)
      .locator('[data-testid="capsule-approved-item"][data-outside="true"]');
    await expect(outside).toHaveCount(1);
    await expect(outside).toContainText("en plus");

    const incomplete = cards.nth(1);
    await expect(incomplete.getByTestId("capsule-checklist")).toHaveAttribute(
      "data-complete",
      "false",
    );
    await expect(incomplete.getByTestId("capsule-checklist")).toContainText("Il manque : Vues");
    await expect(incomplete.getByTestId("capsule-stale")).toBeVisible();
    const views = incomplete.locator('[data-testid="capsule-check"][data-key="views"]');
    await expect(views.getByTestId("capsule-check-count")).toHaveText("3/6");
    await expect(views.locator('[data-testid="capsule-slot"][data-covered="false"]')).toHaveCount(
      3,
    );
    const flagged = incomplete.getByTestId("flagged-item");
    await expect(flagged).toHaveCount(1);
    await flagged.locator("img").scrollIntoViewIfNeeded();
    expect(await centreColour(flagged.locator("img"))).toBe(STRANGER);

    const complete = cards.nth(2);
    await expect(complete.getByTestId("capsule-checklist")).toHaveAttribute(
      "data-complete",
      "true",
    );
    // Scores and the manifest are technical: folded until asked for (ST-21).
    await expect(complete.getByTestId("coherence-ok")).toBeHidden();
    await complete.getByTestId("capsule-details").locator("summary").click();
    await expect(complete.getByTestId("coherence-ok")).toBeVisible();
    await expect(complete.getByTestId("capsule-manifest")).toHaveAttribute(
      "data-sha",
      /^[0-9a-f]{64}$/,
    );
    await expect(complete.getByTestId("capsule-manifest")).toContainText("10 références");
    await expect(
      complete.locator('[data-testid="capsule-check"][data-key="voice"]'),
    ).toHaveAttribute("data-ok", "true");
    await expect(complete.getByTestId("capsule-voice").getByTestId("audio-toggle")).toBeEnabled();
    // What is measured, against which images, and its limits (ST-17).
    const explained = complete.getByTestId("coherence-explained");
    await expect(explained).toContainText("fake-fingerprint");
    await expect(explained).toContainText("Limites");
    await expect(complete.getByTestId("coherence-compared-item")).toHaveCount(1);

    // Without an embedder: no score, the images it would use, and where to compare by eye.
    const unmeasured = cards.nth(3);
    await unmeasured.getByTestId("capsule-details").locator("summary").click();
    await expect(unmeasured.getByTestId("capsule-coherence")).toHaveAttribute(
      "data-measured",
      "false",
    );
    await expect(unmeasured.getByTestId("coherence-unmeasured")).toContainText(
      "aucun score n’est calculé",
    );
    await expect(unmeasured.getByTestId("coherence-ok")).toHaveCount(0);
    await expect(unmeasured.getByTestId("flagged-item")).toHaveCount(0);
    const compared = unmeasured.getByTestId("coherence-compared-item");
    await expect(compared).toHaveCount(1);
    await compared.locator("img").scrollIntoViewIfNeeded();
    expect(await centreColour(compared.locator("img"))).toBe(ARTHUR);
    await expect(unmeasured.getByRole("button", { name: /sans score/ })).toBeVisible();
  });

  test("« À valider »: one decision of each kind, its reasons, the queue, and nothing left", async ({
    page,
  }) => {
    const section = page.getByTestId("section-review-queue");
    await expect(section.getByTestId("review-item")).toHaveCount(9);
    await expect(section.getByTestId("reject-reason")).toHaveCount(9);
    await expect(section.getByTestId("decision-confirm")).toContainText("Publier l’épisode 14 ?");
    const waiting = section.getByTestId("inbox-item");
    await waiting.nth(1).click();
    await expect(waiting.nth(1)).toHaveAttribute("aria-pressed", "true");
    const canon = section.locator('[data-testid="review-item"][data-kind="canon"]').first();
    await canon.getByTestId("refuse-proposal").click();
    await expect(canon.getByTestId("reject-reason").first()).toContainText("Contredit l’histoire");
    await expect(section.getByTestId("inbox-empty")).toBeVisible();
  });
});

test.describe("component gallery: journey of a place", () => {
  test("a place: its own steps, four directions each on another axis, the next step", async ({
    page,
  }) => {
    await page.goto("/dev/ui");
    const section = page.getByTestId("section-journey-place");
    const rail = section.getByTestId("journey-rail");
    await expect(rail.locator("[data-key]")).toHaveText(["Images", "Comparer"]);
    const phases = section.getByTestId("journey-phases");
    await expect(phases.first().locator("[data-phase]")).toHaveText([
      /Idée/,
      /Directions/,
      /Perspectives/,
      /Canon/,
    ]);
    // A prop has the same phases, in its own words (L2-01).
    await expect(phases.nth(1).locator("[data-phase]")).toHaveText([
      /Idée/,
      /Concepts/,
      /Planche/,
      /Canon/,
    ]);
    const directions = section.getByTestId("direction");
    await expect(directions).toHaveCount(4);
    expect(await directions.evaluateAll((all) => all.map((d) => d.dataset.axis))).toEqual([
      "architecture",
      "composition",
      "mood",
      "light",
    ]);
    await expect(directions.nth(2)).toHaveAttribute("data-picked", "false");
    await directions.nth(2).getByRole("checkbox").check();
    await expect(directions.nth(2)).toHaveAttribute("data-picked", "true");
    // The bar says where the work stands and gives the action, or nothing on the last step.
    await expect(section.getByTestId("next-bar")).toHaveCount(2);
    await expect(section.getByTestId("next-done")).toHaveText([
      "4 images, 1 gardée",
      "Dernière étape",
    ]);
    await expect(section.getByRole("button", { name: "Choisir ce concept" })).toHaveCount(1);
  });
});

test.describe("component gallery: add to references", () => {
  test.beforeEach(async ({ page }) => {
    await page.goto("/dev/ui");
  });

  test("add to references: the entity, its kind's roles, its active references, done, an error, nothing to add to", async ({
    page,
  }) => {
    const forms = page.getByTestId("section-add-reference").getByTestId("add-reference");
    await expect(forms).toHaveCount(5);
    const arthur = forms.nth(0);
    await expect(arthur.getByTestId("add-reference-entity")).toHaveValue("arthur");
    const roles = arthur.getByTestId("add-reference-role");
    await expect(roles.first()).toHaveAttribute("aria-pressed", "true");
    await expect(roles.first()).toHaveText("Vue");
    await expect(arthur.getByRole("slider", { name: "Angle de la vue" })).toBeVisible();
    await arthur.locator('[data-role="expression"]').click();
    await expect(arthur.getByRole("combobox", { name: "Expression" })).toBeVisible();
    await expect(arthur.getByTestId("add-reference-active")).toContainText(
      "Références actives de Arthur (3)",
    );
    const active = arthur.getByTestId("add-reference-active-item").locator("img");
    await expect(active).toHaveCount(3);
    expect(await centreColour(active.first())).toBe("#8a6fb0");
    await expect(arthur.getByTestId("add-reference-submit")).toHaveText("Ajouter et approuver");

    const place = forms.nth(1);
    await expect(place.getByTestId("add-reference-role")).toHaveText([
      "Plan du lieu",
      "Perspective",
      "Élément fixe",
      "Référence officielle",
      "Style",
    ]);
    await expect(place.getByTestId("add-reference-active")).toContainText("(0)");
    await expect(forms.nth(2)).toHaveAttribute("data-state", "done");
    await expect(forms.nth(2).getByTestId("add-reference-done")).toHaveText(
      "Approuvée comme expression de Arthur.",
    );
    await expect(forms.nth(2).getByTestId("add-reference-submit")).toHaveCount(0);
    await expect(forms.nth(3).getByRole("alert")).toHaveText(
      "Seule une personne approuve une référence.",
    );
    await expect(forms.nth(4).getByTestId("add-reference-empty")).toBeVisible();
  });
});

test.describe("component gallery: voice", () => {
  test.beforeEach(async ({ page }) => {
    await openGallery(page);
  });

  test("voice studio: a comparison, three playable previews with the second chosen, a failure said, a dialogue", async ({
    page,
  }) => {
    const steps = page.getByTestId("section-journey-voice").getByTestId("voice-step");
    await expect(steps).toHaveCount(5);
    // Without a voice service the step says so and asks for nothing (ST-24).
    const without = steps.nth(4);
    await expect(without.getByTestId("voice-unavailable")).toContainText("sans voix");
    await expect(without.getByRole("button")).toHaveCount(0);

    // Ready voices: filtered, picked, up to four; one heard, one awaited, one refused.
    const ready = steps.nth(0);
    await expect(ready.getByTestId("voice-line")).toHaveValue(/^Bonjour, je m’appelle Arthur\. /);
    await expect(ready.getByTestId("voice-line-count")).toHaveText(/^1\d\d caractères$/);
    const options = ready.getByTestId("voice-option");
    await expect(options).toHaveCount(6); // four men, two voices designed here
    await expect(ready.getByTestId("voice-take")).toHaveCount(1);
    await expect(ready.getByTestId("voice-waiting")).toContainText("Bill");
    await expect(ready.getByTestId("voice-comparison").getByRole("alert")).toContainText(
      "ne répond pas",
    );
    await options.filter({ hasText: "Brian" }).click();
    await options.filter({ hasText: "Voix 1" }).click();
    await expect(ready.getByTestId("voices-picked")).toHaveText("4 sur 4 voix");
    await expect(options.filter({ hasText: "Callum" })).toBeDisabled();
    await ready.getByRole("button", { name: "Femme", exact: true }).click();
    await expect(options.first()).toContainText("Aria");
    await expect(ready.getByTestId("give-voice").getByTestId("give-to")).toHaveCount(2);

    const done = steps.nth(1);
    const designs = done.getByTestId("voice-design");
    await expect(designs).toHaveCount(2);
    await expect(designs.nth(0)).toHaveAttribute("data-status", "running");
    await expect(designs.nth(0).getByTestId("voice-waiting")).toHaveCount(3);
    const previews = designs.nth(1).getByTestId("voice-preview");
    await expect(previews).toHaveCount(3);
    for (let i = 0; i < 3; i++) {
      await expect(previews.nth(i).getByTestId("audio-toggle")).toBeEnabled();
      await expect(previews.nth(i).getByTestId("audio-time")).toHaveText("0:00 / 0:02");
    }
    await expect(previews.nth(1)).toHaveAttribute("data-chosen", "true");
    await expect(done.getByTestId("voice-chosen")).toBeVisible();

    // Choosing another preview moves the mark.
    await previews.nth(2).getByTestId("choose-voice").click();
    await expect(previews.nth(2)).toHaveAttribute("data-chosen", "true");
    await expect(previews.nth(1)).toHaveAttribute("data-chosen", "false");

    const failed = steps.nth(2);
    await expect(failed.getByTestId("voice-design")).toHaveAttribute("data-status", "failed");
    await expect(failed.getByRole("alert").first()).toContainText("Plafond du Lab atteint.");
    await expect(failed.getByTestId("voice-design").getByRole("alert")).toContainText(
      "ne répond pas",
    );

    // A dialogue: the lines to say, then those said, read from the first to the last.
    const talk = steps.nth(3);
    await expect(talk.getByTestId("draft-line")).toHaveCount(2);
    await talk.getByTestId("add-line").click();
    await expect(talk.getByTestId("draft-line").nth(2).getByRole("button").first()).toHaveText(
      "George",
    );
    const lines = talk.getByTestId("dialogue-line");
    await expect(lines).toHaveCount(3);
    await talk.getByTestId("play-dialogue").click();
    await expect(lines.nth(0)).toHaveAttribute("data-reading", "true");
    await expect(lines.nth(1)).toHaveAttribute("data-reading", "true", { timeout: 5000 });
    await expect(lines.nth(0)).toHaveAttribute("data-reading", "false");
    await talk.getByTestId("play-dialogue").click();
    await expect(lines.nth(1)).toHaveAttribute("data-reading", "false");
  });
});

test.describe("component gallery: canon entry", () => {
  test.beforeEach(async ({ page }) => {
    await openGallery(page);
  });

  test("canon step: a provisional name blocks, a taken-back proposal, an agent's change set to approve, the seal", async ({
    page,
  }) => {
    const section = page.getByTestId("section-journey-canon");

    const blocked = section.getByTestId("canon-demo-blocked").getByTestId("canon-step");
    await expect(blocked).toHaveAttribute("data-phase", "propose");
    await expect(blocked.getByTestId("canon-blocked")).toContainText("provisoire");
    await expect(blocked.getByTestId("propose-canon")).toBeDisabled();
    await expect(blocked.getByTestId("canon-preview")).toContainText("0 référence approuvée");

    const again = section.getByTestId("canon-demo-again").getByTestId("canon-step");
    await expect(again.getByTestId("canon-rejected")).toBeVisible();
    await expect(again.getByTestId("propose-canon")).toBeEnabled();
    await expect(again.getByTestId("canon-preview")).toContainText("9 références approuvées");
    await again.getByTestId("canon-episode").fill("3");
    await expect(again).toContainText("épisode 3");

    const review = section.getByTestId("canon-demo-review").getByTestId("canon-step");
    await expect(review).toHaveAttribute("data-phase", "review");
    const diff = review.getByTestId("canon-diff");
    await expect(diff).toHaveAttribute("data-status", "awaiting_approval");
    await expect(diff).toContainText("agent:art-director");
    const ops = diff.getByTestId("canon-op");
    await expect(ops).toHaveCount(3);
    await expect(ops.nth(0)).toHaveAttribute("data-type", "EntityCreated");
    await expect(ops.nth(0)).toContainText("arthur-penn · « Arthur Penn »");
    await expect(ops.nth(1)).toContainText("Tenue : pull moutarde");
    await expect(ops.nth(2)).toContainText("v1 · 9 références");
    const lint = review.getByTestId("canon-lint");
    await expect(lint).toContainText("Manque accepté : Expressions");
    await expect(lint).toContainText("Archie");
    await expect(review.getByTestId("approve-canon")).toBeEnabled();
    // Rejecting asks for a reason first.
    await review.getByTestId("reject-canon").click();
    await expect(review.getByTestId("confirm-reject")).toBeDisabled();
    await review.getByTestId("reject-reason").fill("pas encore");
    await expect(review.getByTestId("confirm-reject")).toBeEnabled();

    const done = section.getByTestId("canon-demo-done").getByTestId("canon-step");
    await expect(done).toHaveAttribute("data-phase", "done");
    await expect(done.locator('[data-slot="lifecycle-badge"]')).toHaveText("Canon v1");
    await expect(done.getByTestId("canon-done")).toContainText("Arthur Penn est au canon");
    await expect(done.getByTestId("experiment-with")).toBeEnabled();
    await expect(done.getByTestId("open-sheet")).toBeVisible();
  });

  test("toasts: a success and an information, each with a close button", async ({ page }) => {
    const toasts = page.getByTestId("toast-demo").getByTestId("toast");
    await expect(toasts).toHaveCount(2);
    await expect(toasts.nth(0)).toHaveAttribute("data-tone", "success");
    await expect(toasts.nth(0)).toContainText("Arthur Penn est au canon");
    await expect(toasts.nth(1)).toHaveAttribute("data-tone", "info");
    await expect(
      toasts.nth(0).getByRole("button", { name: "Fermer la notification" }),
    ).toBeVisible();
  });
});

test.describe("component gallery: Claude's panel", () => {
  test.beforeEach(async ({ page }) => {
    await openGallery(page);
  });

  test("comparison: both selected images shown at their ratio, each judged, one preferred", async ({
    page,
  }) => {
    const pane = page.getByTestId("demo-chat-compare");
    const ask = pane.locator('[data-testid="claude-message"][data-role="user"]');
    await expect(ask).toContainText("Vous · 2 en contexte");
    await expect(ask).toContainText("Compare ces deux images");
    const items = pane.getByTestId("compared-image");
    await expect(items).toHaveCount(2);
    await expect(items.nth(0)).toHaveAttribute("data-preferred", "true");
    await expect(items.nth(0)).toContainText("Préférée");
    await expect(items.nth(1)).toHaveAttribute("data-preferred", "false");
    for (const [n, [colour, ratio]] of [
      ["#8a6fb0", 832 / 1216],
      ["#6f9a8a", 1216 / 832],
    ].entries()) {
      const thumb = items.nth(n).getByRole("img", { name: `Image ${n + 1}` });
      expect(await centreColour(thumb)).toBe(colour);
      const box = (await thumb.boundingBox())!;
      expect(box.width / box.height).toBeCloseTo(ratio as number, 1);
    }
    await expect(pane.getByTestId("comparison-verdict")).toContainText("Gardez l’image 1");
  });

  test("generation card: three priced variants, « Lancer » asks to confirm the total", async ({
    page,
  }) => {
    const proposal = page.getByTestId("demo-chat-propose").getByTestId("chat-card");
    await expect(proposal).toHaveAttribute("data-kind", "generation");
    await expect(proposal).toHaveAttribute("data-launched", "false");
    const variants = proposal.getByTestId("card-variant");
    await expect(variants).toHaveCount(3);
    await expect(variants.nth(0)).toContainText("Pluie");
    await expect(variants.nth(0).locator('[data-slot="mention-pill"]')).toHaveText(/Arthur/);
    await expect(variants.nth(0).locator('[data-slot="cost-chip"]')).toContainText("0,40");
    await expect(proposal.getByTestId("card-launch-cost")).toContainText("1,20");
    await proposal.getByTestId("card-launch").click();
    await expect(proposal.getByTestId("card-launch-confirm")).toContainText(
      "Dépenser jusqu’à 1,20",
    );
  });

  test("card states: launched with its results, an image modified, thinking, blocked, refused", async ({
    page,
  }) => {
    const launched = page.getByTestId("demo-chat-launched");
    await expect(launched.getByTestId("chat-card")).toHaveAttribute("data-launched", "true");
    await expect(launched.getByTestId("card-launched")).toHaveText("3 générations lancées");
    await expect(launched.getByTestId("card-launch")).toHaveCount(0);
    await expect(launched.getByTestId("claude-thinking")).toHaveText("Claude réfléchit…");
    // Each variant shows what it gave: two images at their ratio, then why there is none.
    const results = launched.getByTestId("variant-result");
    await expect(results).toHaveCount(3);
    expect(await centreColour(results.nth(0).getByRole("img"))).toBe("#8a6fb0");
    expect(await centreColour(results.nth(1).getByRole("img"))).toBe("#6f9a8a");
    await expect(results.nth(2)).toHaveText(/Pas de résultat : Le modèle est surchargé/);

    const edited = page.getByTestId("demo-chat-edit").getByTestId("chat-card");
    await expect(edited.getByTestId("card-title")).toHaveText("Modifier cette image, au choix");
    expect(await centreColour(edited.getByRole("img", { name: "Image modifiée" }))).toBe("#8a6fb0");
    await expect(edited.getByTestId("variant-result").nth(1)).toHaveText("Image en préparation…");

    const blocked = page.getByTestId("demo-chat-blocked");
    const cards = blocked.getByTestId("chat-card");
    const outside = cards.nth(0);
    await expect(outside.getByTestId("card-variant").nth(1)).toHaveAttribute(
      "data-launchable",
      "false",
    );
    await expect(outside).toContainText("Aucun modèle d’image disponible.");
    // One of the two can leave: the card opens an exploration for it.
    await expect(outside.getByTestId("card-launch")).toBeEnabled();
    await expect(cards.nth(1).getByRole("alert")).toContainText("Plafond Lab du jour atteint");
    await expect(blocked.getByTestId("claude-error")).toContainText("Message refusé");
  });
});

test.describe("component gallery: release", () => {
  test.beforeEach(async ({ page }) => {
    await openGallery(page);
  });

  test("release notice: console and server at different commits, a reload offered", async ({
    page,
  }) => {
    const notice = page.getByTestId("section-release-notice").getByTestId("release-notice");
    await expect(notice).toHaveAttribute("role", "status");
    await expect(notice).toContainText("l’interface (0c5f064)");
    await expect(notice).toContainText("le serveur (288cc35)");
    await expect(notice.getByRole("button", { name: "Recharger" })).toBeEnabled();
  });
});

test.describe("component gallery: Autopilot", () => {
  test("the envelope prices what is ticked, each stop names its next action", async ({ page }) => {
    await page.goto("/dev/ui");
    const section = page.getByTestId("section-autopilot");
    const envelope = section.getByTestId("autopilot-envelope");
    const start = envelope.getByRole("button", { name: "Démarrer l’Autopilot" });
    await expect(envelope.getByText("0,79")).toBeVisible();
    await envelope.getByRole("checkbox", { name: "Planche" }).uncheck();
    await expect(envelope.getByText("0,38")).toBeVisible();
    await expect(envelope.getByRole("checkbox", { name: "Fiche" })).toBeDisabled();
    // A small budget is allowed: it says that it will stop on the way. None is not.
    const reason = envelope.getByTestId("envelope-reason");
    await envelope.getByLabel("Budget maximum").fill("0,1");
    await expect(reason).toContainText("s’arrêtera avant la fin");
    await expect(start).toBeEnabled();
    await envelope.getByLabel("Budget maximum").fill("");
    await expect(reason).toHaveText("Indiquez un budget en dollars.");
    await expect(start).toBeDisabled();

    const bars = section.getByTestId("autopilot-bar");
    await expect(bars).toHaveCount(6);
    await expect(bars.nth(0).getByTestId("autopilot-pause")).toHaveText("Mettre en pause");
    await expect(bars.nth(1).getByTestId("autopilot-pause")).toHaveText("Reprendre");
    await expect(bars.nth(2).getByRole("button", { name: "Voir la planche" })).toBeVisible();
    await expect(bars.nth(3).getByRole("button", { name: "Augmenter et continuer" })).toBeEnabled();
    await expect(bars.nth(4).getByRole("button", { name: "Réessayer" })).toBeEnabled();
    await expect(
      bars.nth(5).getByRole("button", { name: "Vérifier les références" }),
    ).toBeVisible();
    await expect(bars.nth(0).getByRole("button", { name: /^Planche en cours/ })).toBeVisible();
  });
});
