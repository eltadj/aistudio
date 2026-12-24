import { describe, expect, it } from "vitest";
import type { Clip } from "./episode";
import type { Defect } from "./quality";
import {
  type LookedAt,
  adoptedStory,
  checkLines,
  curvePath,
  defectMarks,
  level,
  lookedAtText,
  misfitText,
  nearest,
  takeNumber,
} from "./reading";

const GUS = { id: "gus", name: "Gus" };
const looked = (over: Partial<LookedAt> = {}): LookedAt => ({
  kind: "judge",
  code: "MISSING_ENTITY",
  shot: "ep14.sh01",
  entity: GUS,
  right: true,
  question: "Is Gus visible?",
  seen: null,
  ...over,
});
const defect = (over: Partial<Defect>): Defect => ({
  id: "d",
  code: "ARTIFACT",
  severity: "high",
  confidence: 0.9,
  sure: true,
  start_s: 0,
  end_s: 1,
  description: "",
  shot: null,
  entity: null,
  origin: "perception",
  status: "open",
  ...over,
});

describe("what was looked at", () => {
  it("says what must be right, by who it is about", () => {
    expect(lookedAtText(looked())).toBe("Gus est à l’image");
    expect(lookedAtText(looked({ code: "STYLE_DRIFT", entity: null }))).toBe(
      "Le style de l’univers",
    );
    expect(lookedAtText(looked({ code: "COMPOSITE_LOOK", entity: null }))).toBe(
      "Personnages et décor vont ensemble",
    );
    expect(lookedAtText(looked({ kind: "extra_cut", code: null }))).toBe("Pas de coupe en trop");
  });

  it("makes one line of the same thing seen in several shots, what is wrong first", () => {
    const lines = checkLines([
      looked({ kind: "duration", code: "DURATION_MISMATCH", entity: null, shot: null }),
      looked(),
      looked({ code: "ARTIFACT", entity: null, right: null, shot: "ep14.sh03" }),
      looked({ shot: "ep14.sh02", right: false, seen: "Il n’y a personne." }),
      looked({ shot: "ep14.sh03", right: null }),
    ]);
    expect(lines).toEqual([
      {
        text: "Gus manque à l’image",
        right: false,
        shots: ["ep14.sh02"],
        seen: ["Il n’y a personne."],
      },
      { text: "Aucun défaut visible", right: null, shots: ["ep14.sh03"], seen: [] },
      { text: "La durée demandée", right: true, shots: [], seen: [] },
    ]);
  });
});

describe("on the time of the clip", () => {
  it("draws two defects at the same time one under the other, and none that is not one", () => {
    const marks = defectMarks(
      [
        defect({ id: "late", start_s: 9.9, end_s: 10 }),
        defect({ id: "long", start_s: 2, end_s: 6 }),
        defect({ id: "over", start_s: 5, end_s: 7 }),
        defect({ id: "aside", start_s: 0, end_s: 10, status: "wontfix" }),
      ],
      10,
    );
    expect(marks.map((m) => [m.defect.id, m.left, m.width, m.row])).toEqual([
      ["long", 20, 40, 0],
      ["over", 50, 20, 1],
      ["late", 97, 3, 0], // one image is still a bar, and stays inside
    ]);
  });

  it("draws the likeness from 0 at the bottom to 1 at the top", () => {
    const curve = [
      { at_s: 0, value: 1 },
      { at_s: 5, value: 0.25 },
      { at_s: 10, value: 0 },
    ];
    expect(curvePath(curve, 10)).toBe("M 0.00 0 L 50.00 75 L 100.00 100");
    expect(level(1.4)).toBe(0);
    expect(nearest(curve, 6)).toEqual(curve[1]);
    expect(nearest([], 6)).toBeNull();
  });
});

describe("the takes of a shot", () => {
  it("counts them from the first one made", () => {
    const clip = { takes: [{ id: "new" }, { id: "old" }] } as unknown as Clip;
    expect([takeNumber(clip, "old"), takeNumber(clip, "new")]).toEqual([1, 2]);
  });

  it("says where an adopted one comes from, and why a video cannot be", () => {
    expect(adoptedStory({ adopted_from: { id: "x", title: "Le saut" } })).toBe(
      "Vient du Lab : Le saut",
    );
    expect(adoptedStory({ adopted_from: null })).toBeNull();
    const clip = { aspect: "9:16", duration_s: 4 } as const;
    const video = { asset: { duration_ms: 6000 } as never };
    expect(misfitText({ ...video, misfit: null }, clip)).toBeNull();
    expect(misfitText({ ...video, misfit: "shape" }, clip)).toBe("Pas au format 9:16");
    expect(misfitText({ ...video, misfit: "length" }, clip)).toBe("Dure 6 s, le clip 4 s");
  });
});
