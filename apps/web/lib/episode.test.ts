import { describe, expect, it } from "vitest";
import {
  type Beat,
  type Clip,
  type Episode,
  type Story,
  addBeat,
  addLine,
  type Montage,
  type OpeningKey,
  clipName,
  cutAt,
  filmOffset,
  draftOf,
  dropReference,
  editBeat,
  editScene,
  enoughBudget,
  entityRef,
  episodeHref,
  episodeNext,
  checks,
  makes,
  readyTakes,
  removeBeat,
  replaceReference,
  shotsLabel,
  shownTake,
  storyEntities,
  storyProblem,
  summaryDoc,
  tabOf,
  tabOpen,
  waitLabel,
  withSummary,
  workTab,
  remadeBy,
  startsFrom,
} from "./episode";
import type { ReferenceOverride } from "./lab";

const MIRA = entityRef("id-mira", "mira");
const GUS = entityRef("id-gus", "gus");
const LAUNDRY = entityRef("id-laundry", "laverie");
const ROOF = entityRef("id-roof", "toit");
const NAMES = new Map([
  ["id-mira", "Mira"],
  ["id-gus", "Gus"],
  ["id-laundry", "La laverie"],
]);

const beat = (id: string, summary: string, over: Partial<Beat> = {}): Beat => ({
  ir_version: "1",
  beat_id: id,
  purpose: "hook",
  summary,
  location: LAUNDRY,
  cast: [MIRA],
  dialogue: [],
  proposed_events: [],
  ...over,
});
const line = (id: string, text: string) => ({
  ir_version: "1" as const,
  line_id: id,
  speaker: MIRA,
  text,
  delivery: "",
});
const STORY: Story = {
  ir_version: "1",
  episode_number: 14,
  title: "La lettre tiède",
  logline: "",
  target_seconds: 30,
  aspect: "9:16",
  threads_opened: [],
  threads_paid_off: [],
  scenes: [
    {
      ir_version: "1",
      scene_id: "ep14.s1",
      location: LAUNDRY,
      time_of_day: "night",
      weather: "",
      beats: [
        beat("ep14.s1.b1", "Mira ouvre le hublot."),
        beat("ep14.s1.b3", "Gus roule vers Mira.", {
          cast: [MIRA, GUS],
          dialogue: [line("ep14.s1.l1", "Tu as vu ?")],
        }),
      ],
    },
  ],
};
const EPISODE = {
  status: "draft",
  paused: false,
  doing: null,
  waits: "script",
  problem: null,
  story: null,
  done: 0,
  total: 0,
  drawn: false,
} as unknown as Episode;
const at = (over: Partial<Episode>): Episode => ({ ...EPISODE, ...over });

describe("where an episode is", () => {
  it("opens on the tab where its work is, or the one the address asks for", () => {
    expect(workTab({ status: "script_review" })).toBe("script");
    expect(workTab({ status: "animatic_review" })).toBe("storyboard");
    expect(workTab({ status: "final_review" })).toBe("montage");
    expect(workTab({ status: "published" })).toBe("export");
    expect(tabOf("?tab=script", { status: "generating" })).toBe("script");
    expect(tabOf("?tab=nothing", { status: "generating" })).toBe("clips");
    expect(episodeHref("e")).toBe("/e/e");
    expect(episodeHref("e", "audio")).toBe("/e/e?tab=storyboard");
    expect(episodeHref("e", "video")).toBe("/e/e?tab=clips");
  });

  it("opens a tab once there is something in it", () => {
    expect(tabOpen("storyboard", { status: "script_review", drawn: false })).toBe(false);
    expect(tabOpen("storyboard", { status: "blocking", drawn: false })).toBe(true);
    expect(tabOpen("clips", { status: "blocking", drawn: true })).toBe(false);
    expect(tabOpen("clips", { status: "generating", drawn: true })).toBe(true);
    expect(tabOpen("montage", { status: "generating", drawn: true })).toBe(false);
    expect(tabOpen("montage", { status: "final_review", drawn: true })).toBe(true);
    expect(tabOpen("export", { status: "final_review", drawn: true })).toBe(false);
    expect(tabOpen("export", { status: "published", drawn: true })).toBe(true);
  });

  it("says the one next action at every stop", () => {
    expect(episodeNext(EPISODE).action).toEqual({
      kind: "launch",
      step: "script",
      label: "Écrire le script",
    });
    const written = episodeNext(
      at({ status: "script_review", waits: "script_gate", story: STORY }),
    );
    expect(written.done).toBe("Script prêt : 1 scène, 1 réplique");
    expect(written.action).toMatchObject({ kind: "approve", gate: "script" });
    const some = episodeNext(at({ status: "blocking", waits: "storyboard", done: 4, total: 9 }));
    expect(some.action).toMatchObject({ step: "storyboard", label: "Dessiner ce qui manque" });
    const review = at({ status: "animatic_review", waits: "animatic_gate" });
    expect(episodeNext(review).action).toMatchObject({ kind: "approve", gate: "animatic" });
    const clips = at({ status: "generating", waits: "clips", total: 3 });
    expect(episodeNext(clips).action).toMatchObject({ kind: "launch", step: "clips" });
    const film = at({ status: "final_review", waits: "final_gate" });
    expect(episodeNext(film).action).toMatchObject({ kind: "approve", gate: "final" });
    expect(episodeNext(at({ status: "published", waits: null })).action?.kind).toBe("distribute");
  });

  it("has the film watched before it is published", () => {
    const now = episodeNext(at({ status: "final_review", doing: "film_check", waits: null }));
    expect(now).toMatchObject({ working: true, tab: "montage" });
    const due = at({ status: "final_review", waits: "film_check" });
    expect(episodeNext(due).action).toMatchObject({ kind: "launch", step: "film_check" });
    const problem = { step: "film_check" } as Episode["problem"];
    expect(episodeNext({ ...due, problem }).done).toMatch(/n’a pas pu/);
    const wrong = episodeNext(at({ status: "final_review", waits: "film_notes" }));
    expect(wrong.action).toBeUndefined(); // the remarks are answered on the film
    expect(wrong.done).toBe("Le film se contredit");
    expect(waitLabel("film_notes")).toBe("Film qui se contredit");
    // Once published it may still be watched: that changes nothing in it.
    const later = episodeNext(at({ status: "published", doing: "film_check", waits: null }));
    expect(later).toMatchObject({ working: true, tab: "montage", done: "Épisode publié" });
  });

  it("writes the continuity before drawing, and leaves its remarks to the person", () => {
    const writing = episodeNext(at({ status: "blocking", doing: "continuity", waits: null }));
    expect(writing).toMatchObject({ working: true, tab: "storyboard" });
    expect(writing.left).toMatch(/fiche de continuité/);
    const asked = at({ status: "blocking", waits: "continuity" });
    expect(episodeNext(asked).action).toBeUndefined();
    const problem = { step: "continuity" } as Episode["problem"];
    expect(episodeNext({ ...asked, problem }).action).toMatchObject({ step: "continuity" });
  });

  it("compares the images before the clips, and leaves a contradiction to the person", () => {
    const looking = episodeNext(at({ status: "blocking", doing: "board_check", waits: null }));
    expect(looking).toMatchObject({ working: true, tab: "storyboard" });
    const fresh = at({ status: "animatic_review", waits: "board_check" });
    expect(episodeNext(fresh).action).toMatchObject({ kind: "launch", step: "board_check" });
    const wrong = at({ status: "animatic_review", waits: "contradictions" });
    expect(episodeNext(wrong).action).toBeUndefined(); // the board has its own button
  });

  it("says what the studio makes for free, and how far it is", () => {
    const film = at({ status: "final_review", doing: "assembly", waits: null, done: 1, total: 3 });
    expect(episodeNext(film)).toMatchObject({ working: true, tab: "montage" });
    expect(episodeNext(film).left).toContain("1 ouverture sur 3");
    const files = at({ status: "publishing", doing: "export", waits: null, done: 2, total: 6 });
    expect(episodeNext(files).left).toContain("2 sur 6");
  });

  it("offers nothing to press while it works, and to resume when it is paused", () => {
    const writing = episodeNext(at({ doing: "script", waits: null }));
    expect(writing.working).toBe(true);
    expect(writing.action).toBeUndefined();
    const paused = episodeNext(at({ doing: "clips", waits: null, paused: true }));
    expect(paused).toMatchObject({ working: false, action: { kind: "resume" } });
  });

  it("asks for the takes that came while the others are still made", () => {
    const e = at({ status: "generating", doing: "clips", waits: "takes", done: 1, total: 3 });
    expect(episodeNext(e, 0).action).toBeUndefined();
    expect(episodeNext(e, 1).action).toMatchObject({ label: "Garder la prise prête" });
    expect(episodeNext(e, 2).action).toMatchObject({ label: "Garder les 2 prises prêtes" });
  });

  it("tries a free step again, and leaves a contradiction to the person", () => {
    const problem = { step: "animatic" } as unknown as Episode["problem"];
    expect(episodeNext(at({ status: "blocking", waits: null, problem })).action).toMatchObject({
      kind: "retry",
    });
    expect(episodeNext(at({ waits: "answer" })).action).toBeUndefined();
    expect(waitLabel("answer")).toBe("Une question sur le canon");
    expect(waitLabel(null)).toBeNull();
  });
});

describe("the montage", () => {
  const cut = (shot_id: string, start_s: number, length: number) => ({
    shot_id,
    start_s,
    seconds: length,
  });
  const montage = {
    cuts: [cut("a", 0, 4), cut("b", 4, 3), cut("c", 7, 5)],
    opening_s: 2,
    moment_shot_id: "c",
  } as unknown as Montage;

  it("knows the shot on screen, whichever way the film starts", () => {
    const at = (key: OpeningKey, t: number) => cutAt(montage, key, t)?.shot_id;
    expect([0, 3.9, 4, 11.9, 30].map((t) => at("direct", t))).toEqual(["a", "a", "b", "c", "c"]);
    expect([0, 1.9, 2, 6.5].map((t) => at("moment", t))).toEqual(["c", "c", "a", "b"]);
    expect(filmOffset(montage, "close")).toBe(0);
  });

  it("shows nothing before there is a film", () => {
    expect(cutAt({ ...montage, cuts: [] }, "direct", 0)).toBeNull();
  });
});

describe("clips and their takes", () => {
  const take = (id: string, status: string, clip: unknown = {}, defects: unknown[] = []) => ({
    id,
    status,
    clip,
    defects,
  });
  const clip = (status: string, takes: unknown[]) => ({ unit: { status }, takes }) as Clip;

  it("shows the take kept, else the one to look at", () => {
    const kept = clip("approved", [take("b", "needs_review"), take("a", "accepted")]);
    expect(shownTake(kept)?.id).toBe("a");
    const waiting = clip("review", [take("c", "running", null), take("b", "needs_review")]);
    expect(shownTake(waiting)?.id).toBe("b");
    expect(shownTake(clip("planned", []))).toBeNull();
    const ready = readyTakes({ clips: [kept, waiting] } as Parameters<typeof readyTakes>[0]);
    expect(ready.map((t) => t.id)).toEqual(["b"]);
    // A clip with a sure defect is not kept with the others.
    const wrong = [{ sure: true, status: "open" }];
    const faulty = clip("review", [take("d", "needs_review", {}, wrong)]);
    expect(readyTakes({ clips: [faulty] } as Parameters<typeof readyTakes>[0])).toEqual([]);
  });

  it("names clips, shots and what a launch makes", () => {
    expect(clipName("ep14.uB")).toBe("Clip B");
    expect(shotsLabel(["ep14.sh01", "ep14.sh02", "ep14.sh03"])).toBe("Plans 1 à 3");
    expect(shotsLabel(["ep14.sh10"])).toBe("Plan 10");
    expect(makes({ images: 5, lines: 3, clips: 0 })).toBe("5 images et 3 voix");
    expect(makes({ images: 0, lines: 0, clips: 1 })).toBe("1 clip");
    expect(enoughBudget(8.6)).toBe(15);
    const price = { check_usd: 0.4, images: 0, clips: 2 };
    expect(checks(price, "clips")).toMatch(/film entier/);
    expect(checks({ ...price, check_usd: 0 }, "clips")).toBe("");
  });
});

describe("the script on screen", () => {
  it("has nothing to save until a word changes", () => {
    expect(draftOf(STORY, structuredClone(STORY))).toBeNull();
    const edited = editBeat(0, 0, (b) => ({ ...b, summary: "Mira hésite." }))(STORY);
    expect(draftOf(STORY, edited)).toBe(edited);
  });

  it("shows names as mentions, and brings in whoever is mentioned", () => {
    const [first] = STORY.scenes[0]!.beats;
    const doc = summaryDoc({ ...first!, summary: "Mira et Miraculeux." }, NAMES);
    // A name inside a longer word is only text.
    const mentions = (doc.segments ?? []).filter((s) => s.kind === "mention");
    expect(mentions).toMatchObject([
      { kind: "mention", entity: { entity_id: "id-mira", slug: "mira" }, label: "Mira" },
    ]);
    expect(withSummary(first!, doc)).toMatchObject({
      summary: "Mira et Miraculeux.",
      cast: [MIRA],
    });
    const typed = withSummary(first!, {
      language: "fr",
      segments: [
        { kind: "mention", entity: GUS, label: "Gus" },
        { kind: "text", text: " entre dans " },
        { kind: "mention", entity: LAUNDRY, label: "La laverie" },
        { kind: "text", text: ". " },
      ],
    });
    expect(typed.summary).toBe("Gus entre dans La laverie.");
    expect(typed.cast.map((c) => c.slug)).toEqual(["mira", "gus"]);
  });

  it("never gives the number of something removed to something new next to it", () => {
    const more = addBeat(0, 0)(STORY);
    expect(more.scenes[0]!.beats.map((b) => b.beat_id)).toEqual([
      "ep14.s1.b1",
      "ep14.s1.b4",
      "ep14.s1.b3",
    ]);
    const spoken = addLine(0, 0, GUS)(STORY);
    expect(spoken.scenes[0]!.beats[0]!.dialogue[0]!.line_id).toBe("ep14.s1.l2");
  });

  it("moves a scene with its beats, and keeps one moment at least", () => {
    const moved = editScene(0, { location: ROOF })(STORY);
    expect(moved.scenes[0]!.beats.map((b) => b.location.slug)).toEqual(["toit", "toit"]);
    expect(storyEntities(moved).map((e) => e.slug)).toEqual(["toit", "mira", "gus"]);
    const one = removeBeat(0, 1)(STORY);
    expect(one.scenes[0]!.beats).toHaveLength(1);
    expect(removeBeat(0, 0)(one)).toBe(one);
  });

  it("says what keeps it from being saved", () => {
    expect(storyProblem(STORY)).toBeNull();
    expect(storyProblem({ ...STORY, title: " " })).toBe("Donnez un titre à l’épisode");
    expect(storyProblem(addBeat(0, 0)(STORY))).toMatch(/^Scène 1 : dites ce qui se passe/);
    expect(storyProblem(addLine(0, 0, MIRA)(STORY))).toMatch(/une réplique est vide/);
  });
});

describe("what the next take of a clip starts from", () => {
  const sent = (...roles: string[]) =>
    ({
      references: roles.map((role) => ({ reference: { item: { role } } })),
      problems: [],
    }) as unknown as Clip["next"];

  it("is its key images once they are validated, its references before", () => {
    expect(startsFrom(sent("identity", "location_plate", "voice"))).toBe(0);
    expect(startsFrom(sent("keyframe", "voice"))).toBe(1);
    expect(startsFrom(sent("continuity", "keyframe", "keyframe"))).toBe(2);
  });

  it("is said when another model films it", () => {
    const clip = (model: string) => ({
      model: "HeyGen Video 1 (fal)",
      next: { ...sent("keyframe"), model, duration_s: 4 },
    });
    expect(remadeBy(clip("HeyGen Video 1 (fal)"))).toBeUndefined();
    expect(remadeBy(clip("Muse Video 2 (fal)"))).toMatch(
      /^Cette fois, c’est Muse Video 2 qui filme, en 4\ss\. Les prises déjà faites restent\.$/,
    );
  });
});

describe("the references of a shot", () => {
  type Item = NonNullable<ReferenceOverride["item"]>;
  const item = (id: string) => ({ asset_id: id }) as Item;

  it("replaces and drops a reference without piling up corrections", () => {
    const once = replaceReference([], "a", item("b"));
    expect(once).toMatchObject([{ op: "replace", target_asset_id: "a", item: { asset_id: "b" } }]);
    const twice = replaceReference(once, "b", item("c"));
    expect(twice).toMatchObject([{ op: "replace", target_asset_id: "a", item: { asset_id: "c" } }]);
    expect(dropReference(twice, "c")).toMatchObject([
      { op: "remove", target_asset_id: "a", item: null },
    ]);
    const added = [
      { ir_version: "1", op: "add", target_asset_id: null, item: item("n"), note: "" },
    ] as ReferenceOverride[];
    expect(dropReference(added, "n")).toEqual([]);
    expect(dropReference([], "a")).toMatchObject([{ op: "remove", target_asset_id: "a" }]);
  });
});
