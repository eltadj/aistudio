import { describe, expect, it } from "vitest";
import type { AutopilotRun } from "./autopilot";
import {
  REVIEW_TABS,
  type ReviewItem,
  TAKE_REASONS,
  currentItem,
  decisionKey,
  itemAfter,
  reviewHref,
  reviewTab,
  reviewTitle,
  stopAnswer,
  waitingCount,
  waitingLabel,
} from "./review";

const COUNTS = { gate: 1, autopilot: 0, publication: 0, take: 3, canon: 1, reference: 4 };
const item = (kind: ReviewItem["kind"], id: string, more: object = {}) =>
  ({ kind, id, universe_id: "u", since: "", thumbnail_asset_id: null, ...more }) as ReviewItem;
const press = (key: string, refusing = false, shiftKey = false) =>
  decisionKey({ key, shiftKey }, refusing, TAKE_REASONS);

const run = (reason: string, over: object = {}) =>
  ({
    id: "run",
    exploration_id: "x",
    exploration_title: "Arthur Penn",
    stop: { reason, step: "sheet", title: "", detail: "", output_ids: [], at: null },
    ready: false,
    actions: 20,
    envelope: { budget_usd: "2", max_steps: 20, steps: [], stop_on: [] },
    budget: { scope: "envelope", cap_usd: 2, spent_usd: 1.9, reserved_usd: 0, remaining_usd: 0.1 },
    steps: [],
    ...over,
  }) as unknown as AutopilotRun;

describe("the tabs of « À valider »", () => {
  it("shows everything unless one kind is asked, and an old link still lands", () => {
    expect(reviewTab(null).key).toBe("all");
    expect(reviewTab("takes").kind).toBe("take");
    expect(reviewTab("nothing").key).toBe("all");
  });

  it("counts one kind, or all of them", () => {
    expect(waitingCount(COUNTS)).toBe(9);
    expect(waitingCount(COUNTS, "take")).toBe(3);
    for (const { kind } of REVIEW_TABS) if (kind) expect(waitingLabel(kind, 1)).not.toMatch(/s à /);
  });
});

describe("one item at a time", () => {
  const items = [item("gate", "a"), item("take", "b"), item("canon", "c")];

  it("shows the one picked while it waits, else the first", () => {
    expect(currentItem(items, "b")?.id).toBe("b");
    expect(currentItem(items, "gone")?.id).toBe("a");
    expect(currentItem([], "a")).toBeNull();
  });

  it("goes to the next once one is decided, and back from the last", () => {
    expect(itemAfter(items, "a")).toBe("b");
    expect(itemAfter(items, "c")).toBe("b");
    expect(itemAfter([items[0]!], "a")).toBeNull();
  });

  it("names what is asked and leads to where it lives", () => {
    const episode = { id: "ep", number: 14, title: "" };
    const take = item("take", "t", { episode, unit_key: "ep14.uB" });
    expect(reviewTitle(take)).toBe("Épisode 14, clip B");
    expect(reviewHref(take, "u")).toBe("/e/ep?tab=clips");
    const gate = item("gate", "ep", { episode, gate: "animatic" });
    expect(reviewTitle(gate)).toBe("Épisode 14, animatique");
    const entry = item("canon", "c", {
      change_set: { ops: [{ subject_id: "e", event: { type: "EntityCreated", name: "Zoé" } }] },
    });
    expect(reviewTitle(entry)).toBe("Zoé veut entrer au canon");
    expect(reviewHref(entry, undefined)).toBeNull();
  });
});

describe("the keys (docs/plan.md 17.11)", () => {
  it("decides without the mouse", () => {
    expect(press("a")).toEqual({ kind: "approve" });
    expect(press("r")).toEqual({ kind: "refuse" });
    expect(press("f")).toEqual({ kind: "fix" });
    expect(press("E")).toEqual({ kind: "fix" });
    expect(press("j")).toEqual({ kind: "next" });
    expect(press("k")).toEqual({ kind: "previous" });
    expect(press(" ")).toEqual({ kind: "play" });
    expect(press("ArrowLeft")).toEqual({ kind: "step", frames: -1 });
    expect(press("Escape")).toEqual({ kind: "cancel" });
  });

  it("reads 1 to 9 as a reason only once the refusal is open", () => {
    expect(TAKE_REASONS).toHaveLength(9);
    expect(press("1")).toBeNull();
    expect(press("1", true)).toEqual({ kind: "reason", reason: TAKE_REASONS[0] });
    expect(press("9", true)).toEqual({ kind: "reason", reason: TAKE_REASONS[8] });
    expect(decisionKey({ key: "9", shiftKey: false }, true, ["une seule"])).toBeNull();
    expect(press("n")).toEqual({ kind: "note" });
    expect(press("A", false, true)).toBeNull(); // ⇧A is the official reference's
  });
});

describe("the answer to a stop of the Autopilot", () => {
  it("continues with a larger limit, said on the button", () => {
    const budget = stopAnswer(run("envelope"));
    expect(budget.kind).toBe("continue");
    expect(budget.label).toMatch(/^Porter le budget à .+ et continuer$/);
    expect(stopAnswer(run("actions"))).toEqual({
      kind: "continue",
      label: "Autoriser 10 actions de plus et continuer",
      body: { max_steps: 30 },
    });
  });

  it("opens the journey when something is to be done there first", () => {
    expect(stopAnswer(run("references")).kind).toBe("open");
    expect(stopAnswer(run("references", { ready: true })).kind).toBe("continue");
    expect(stopAnswer(run("content_policy"))).toEqual({
      kind: "open",
      label: "Changer la consigne",
    });
    expect(stopAnswer(run("failed"))).toMatchObject({ kind: "continue", label: "Réessayer" });
    expect(stopAnswer(run("canon", { ready: true })).kind).toBe("open");
  });
});
