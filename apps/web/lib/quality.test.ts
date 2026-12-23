import { describe, expect, it } from "vitest";
import type { Line } from "./episode";
import {
  type Defect,
  type RepairOption,
  clipTime,
  defectTitle,
  defectWhere,
  isClean,
  isNotable,
  repairStory,
  repairWay,
  setAside,
  takeVerdict,
} from "./quality";

const defect = (over: Partial<Defect> = {}): Defect => ({
  id: "d",
  code: "MISSING_ENTITY",
  severity: "high",
  confidence: 0.95,
  sure: true,
  start_s: 5,
  end_s: 7.4,
  description: "On ne voit pas Gus.",
  shot: "ep14.sh02",
  entity: null,
  origin: "perception",
  status: "open",
  ...over,
});
const take = (defects: Defect[], confidence: number | null = 0.9, checked = true) => ({
  checked,
  defects,
  unseen: [],
  confidence,
});
const option = (over: Partial<RepairOption>): RepairOption => ({
  operator: "edit",
  shot: null,
  line: null,
  cut_s: null,
  defects: [],
  estimated_usd: 0.4,
  chance: 0.5,
  recommended: false,
  ...over,
});

describe("what the studio says of a clip", () => {
  it("places a defect", () => {
    expect(clipTime(5)).toBe("0:05");
    expect(clipTime(65.4)).toBe("1:05,5");
    expect(defectWhere(defect())).toBe("Plan 2 · 0:05 à 0:07,5");
    expect(defectWhere(defect({ shot: null, end_s: 5.1 }))).toBe("à 0:05");
  });

  it("says who a defect is about", () => {
    const gus = { id: "g", name: "Gus" };
    expect(defectTitle(defect({ entity: gus }))).toBe("Gus manque à l’image");
    expect(defectTitle(defect({ code: "OUTFIT_MISMATCH", entity: gus }))).toBe(
      "Mauvaise tenue : Gus",
    );
    expect(defectTitle(defect({ code: "ARTIFACT" }))).toBe("Défaut visible");
    expect(defectTitle(defect({ origin: "human", code: "INTENT_MISMATCH" }))).toBe("Votre note");
    expect(defectTitle(defect({ origin: "human", code: "DIALOGUE_MISMATCH" }))).toBe(
      "Votre note sur la voix",
    );
  });

  it("lets a person say that a defect is none", () => {
    const take_ = take([defect({ status: "wontfix" })]);
    expect(isClean(take_)).toBe(true);
    expect(setAside(take_)).toHaveLength(1);
    expect(isNotable({ status: "needs_review", clip: {} as never })).toBe(true);
    expect(isNotable({ status: "superseded", clip: {} as never })).toBe(false);
    expect(isNotable({ status: "accepted", clip: null })).toBe(false);
  });

  it("never says a clip is good when it could not look at it", () => {
    expect(takeVerdict(take([], 0.9, false))).toBeNull();
    expect(takeVerdict(take([]))).toEqual({ tone: "good", text: "Vérifié : rien à signaler" });
    expect(takeVerdict(take([], null))!.tone).toBe("unknown");
    expect(takeVerdict(take([defect()]))).toEqual({ tone: "bad", text: "Un défaut à réparer" });
    expect(takeVerdict(take([defect(), defect({ id: "e" })]))!.text).toBe("2 défauts à réparer");
    expect(takeVerdict(take([defect({ sure: false })]))!.text).toBe("Aucun défaut sûr, un doute");
  });

  it("forgets what was repaired", () => {
    expect(isClean(take([defect()]))).toBe(false);
    expect(isClean(take([defect({ status: "fixed" }), defect({ sure: false })]))).toBe(true);
  });
});

describe("the ways to repair", () => {
  it("are said in words, with what they leave alone", () => {
    const line = { line_id: "ep14.s1.l1", text: "Où est la chaussette ?" } as Line;
    const titles = [
      option({}),
      option({ operator: "trim_continue", cut_s: 6.5 }),
      option({ operator: "regenerate_shot", shot: "ep14.sh03" }),
      option({ operator: "redub", line: "ep14.s1.l1" }),
      option({ operator: "regenerate_unit" }),
    ].map((o) => repairWay(o, [line]).title);
    expect(titles).toEqual([
      "Corriger ce détail",
      "Refaire après 0:06,5",
      "Refaire le plan 3",
      "Redire « Où est la chaussette ? »",
      "Refaire tout le clip",
    ]);
  });

  it("tell what a take was made for, and what came of it", () => {
    const repairs = { operator: "edit" as const, defects: ["Trois mains."], succeeded: true };
    expect(repairStory({ repairs })).toBe("Faite pour corriger : Trois mains. C’est réglé.");
    expect(repairStory({ repairs: { ...repairs, succeeded: false } })).toMatch(/pas réglé/);
    expect(repairStory({ repairs: { ...repairs, succeeded: null } })).toMatch(/mains\.$/);
    expect(repairStory({ repairs: null })).toBeNull();
  });
});
