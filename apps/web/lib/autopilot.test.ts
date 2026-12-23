import { describe, expect, it } from "vitest";
import {
  type AutopilotEstimate,
  type AutopilotRun,
  currentStep,
  envelopeBlocked,
  followedView,
  isConducting,
  isOpen,
  largerBudget,
  parseBudget,
  pickedCost,
  runHref,
  stopWay,
  usedShare,
  waitingFor,
} from "./autopilot";

type Step = AutopilotRun["steps"][number];

function step(key: Step["key"], status: Step["status"], estimated = 0.1, cost = 0): Step {
  return {
    key,
    status,
    estimated_usd: estimated,
    cost_usd: cost,
    actions: cost ? 1 : 0,
    note: "",
    generation_ids: [],
  };
}

function run(patch: Partial<AutopilotRun> = {}): AutopilotRun {
  return {
    id: "r1",
    workflow_id: "lab-autopilot-r1",
    universe_id: "u1",
    exploration_id: "e1",
    exploration_title: "Arthur Penn",
    status: "running",
    envelope: { budget_usd: "2", max_steps: 20, steps: ["profile"], stop_on: ["doubt"] },
    steps: [step("profile", "done", 0.1, 0.1), step("concepts", "running", 0.3, 0.2)],
    stop: null,
    ready: false,
    instruction: "",
    actions: 2,
    budget: {
      scope: "envelope",
      cap_usd: 2,
      spent_usd: 0.3,
      reserved_usd: 0.1,
      remaining_usd: 1.6,
    },
    created_at: "2026-12-22T10:00:00Z",
    updated_at: "2026-12-22T10:00:00Z",
    ended_at: null,
    ...patch,
  };
}

const ESTIMATE: AutopilotEstimate = {
  steps: [
    { key: "profile", needed: false, actions: 0, usd: 0 },
    { key: "concepts", needed: true, actions: 2, usd: 0.4 },
    { key: "sheet", needed: true, actions: 6, usd: 0.6 },
  ],
  usd: 1,
  suggested_budget_usd: 2,
  max_steps: 20,
  stop_at: 0.8,
};

describe("the envelope", () => {
  it("adds up what is picked and still to do", () => {
    expect(pickedCost(ESTIMATE, new Set(["profile", "concepts", "sheet"]))).toEqual({
      usd: 1,
      actions: 8,
    });
    expect(pickedCost(ESTIMATE, new Set(["profile", "concepts"])).actions).toBe(2);
  });

  it("reads a budget as people write it", () => {
    expect([parseBudget("2,5"), parseBudget(" 3 "), parseBudget("0"), parseBudget("deux")]).toEqual(
      [2.5, 3, null, null],
    );
  });

  it("says when the budget would stop before the end", () => {
    const ok = { budget: 2, needed: 1, stopAt: 0.8, picked: 3 };
    expect(envelopeBlocked(ok)).toBeNull();
    expect(envelopeBlocked({ ...ok, budget: 1 })).toMatch(/s’arrêtera avant la fin/);
    expect(envelopeBlocked({ ...ok, budget: null })).toMatch(/budget en dollars/);
    expect(envelopeBlocked({ ...ok, picked: 0 })).toMatch(/au moins une étape/);
  });
});

describe("a run", () => {
  it("is open until it ends, and conducts while it runs or is paused", () => {
    expect(
      (["running", "paused", "stopped"] as const).map((s) => isOpen(run({ status: s }))),
    ).toEqual([true, true, true]);
    expect(isOpen(run({ status: "completed" }))).toBe(false);
    expect(isConducting(run({ status: "stopped" }))).toBe(false);
    expect(isOpen(null)).toBe(false);
  });

  it("shows the step under way, then the next one planned", () => {
    expect(currentStep(run())).toBe("concepts");
    const between = run({ steps: [step("profile", "done"), step("sheet", "planned")] });
    expect(currentStep(between)).toBe("sheet");
    expect(currentStep(run({ steps: [step("profile", "done")] }))).toBeNull();
  });

  it("takes the screen along with the work, up to where it stops", () => {
    const at = (status: AutopilotRun["status"], where: string) =>
      run({
        status,
        stop: { reason: "references", step: where, title: "", detail: "", output_ids: [], at: "" },
      });
    // The next step begins while the person looks at the last one, or at its second screen.
    expect(followedView("profile", run(), 3)).toBe(4);
    expect(followedView("profile", run(), 4)).toBe(4);
    expect(followedView(null, run(), 2)).toBe(4);
    // They went elsewhere, or nothing changed.
    expect(followedView("profile", run(), 2)).toBeNull();
    expect(followedView("concepts", run(), 4)).toBeNull();
    // Steps over before the screen heard of them: it goes where the run stopped.
    expect(followedView("profile", at("stopped", "sheet"), 3)).toBe(7);
    expect(followedView("sheet", at("completed", "voices"), 7)).toBe(11);
    // Found already stopped: the person is where they chose to be.
    expect(followedView(null, at("stopped", "sheet"), 3)).toBeNull();
    expect(followedView("profile", null, 3)).toBeNull();
  });

  it("proposes an envelope that finishes what is planned", () => {
    const stopped = run({
      envelope: { budget_usd: "0.5", max_steps: 20, steps: ["sheet"], stop_on: [] },
      steps: [step("sheet", "running", 2, 0.4)],
      budget: { ...run().budget, cap_usd: 0.5, spent_usd: 0.4, reserved_usd: 0 },
    });
    expect(largerBudget(stopped)).toBe(3); // (0.4 + 1.6) / 0.8 × 1.1 = 2.75
    expect(largerBudget(run())).toBe(2.5); // always more than before
    expect(usedShare(run())).toBeCloseTo(0.2);
  });
});

describe("a stop", () => {
  const stop = (reason: NonNullable<AutopilotRun["stop"]>["reason"]) => ({
    reason,
    step: "sheet",
    title: "",
    detail: "",
    output_ids: [],
    at: "2026-12-22T10:00:00Z",
  });

  it("asks for what lifts it", () => {
    expect(stopWay("envelope", "sheet").asks).toBe("budget");
    expect(stopWay("content_policy", "sheet").asks).toBe("instruction");
    expect(stopWay("references", "sheet").look?.step).toBe(7);
    expect(stopWay("doubt", "sheet").go).toBe("Continuer ainsi");
  });

  it("opens the journey where it stopped, or where it works", () => {
    const at = (patch: Partial<AutopilotRun>) => runHref("lune", run(patch));
    expect(at({ status: "stopped", stop: stop("references") })).toBe("/u/lune/lab/e1?step=7");
    expect(at({ status: "completed", stop: stop("canon") })).toBe("/u/lune/lab/e1?step=12");
    expect(at({ status: "stopped", stop: stop("envelope") })).toBe("/u/lune/lab/e1?step=7");
    expect(at({})).toBe("/u/lune/lab/e1?step=4");
  });

  it("waits for a person's decision", () => {
    expect(waitingFor(run({ status: "stopped", stop: stop("references") }))).toMatch(/Validez/);
    expect(
      waitingFor(run({ status: "stopped", stop: stop("references"), ready: true })),
    ).toBeNull();
    expect(waitingFor(run({ status: "stopped", stop: stop("envelope") }))).toBeNull();
  });
});
