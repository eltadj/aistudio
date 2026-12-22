import { describe, expect, it } from "vitest";
import { runningSets } from "./jobs";

const sheet = "character-sheet-1";

describe("runningSets", () => {
  it("gathers the jobs launched together while one still runs", () => {
    const sets = runningSets([
      { status: "queued", workflowId: sheet, group: "Expressions" },
      { status: "running", workflowId: sheet, group: "Vues" },
      { status: "completed", workflowId: sheet, group: "Vues" },
      { status: "running", workflowId: "lab-generation-2" },
      { status: "running", workflowId: "lab-autopilot-3", group: "Vues" },
      { status: "running" },
    ]);
    expect(sets).toEqual([{ workflowId: sheet, label: "Vues, Expressions", done: 1, total: 3 }]);
  });

  it("leaves out a set that is over, and a single image made again", () => {
    expect(
      runningSets([
        { status: "completed", workflowId: sheet, group: "Vues" },
        { status: "failed", workflowId: sheet, group: "Vues" },
        { status: "queued", workflowId: "character-sheet-2", group: "Vues" },
      ]),
    ).toEqual([]);
  });
});
