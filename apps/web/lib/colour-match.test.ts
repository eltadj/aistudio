import { describe, expect, it } from "vitest";
import {
  coloursOf,
  matched,
  matching,
  mixed,
  neighbourOf,
  sameGrade,
  besideIn,
  stillMatched,
} from "./colour-match";
import type { FilmEdit, FilmTable, Grade, Piece } from "./film";
import { stillsOf } from "./film-drawings";
import { PLAIN, gradeMatrix } from "./grade";

const MOST = {
  ...{ strength: 0.6, exposure: 0.6, contrast: 0.4, saturation: 0.5, warmth: 0.8, tint: 0.6 },
};

/** A picture with lights, darks and colours, always the same. */
function picture(tone: (c: [number, number, number]) => number[] = (c) => c): Uint8ClampedArray {
  const data: number[] = [];
  for (let n = 0; n < 600; n++) {
    const wave = (k: number) => 0.5 + 0.22 * Math.sin(n * k) + 0.05 * Math.cos(n * 7 * k);
    data.push(...tone([wave(0.31), wave(0.33), wave(0.37)]).map((v) => v * 255), 255);
  }
  return new Uint8ClampedArray(data);
}
const through = (grade: Grade) => {
  const rows = gradeMatrix(grade);
  return (c: [number, number, number]) =>
    rows.map((r) => r[0]! * c[0] + r[1]! * c[1] + r[2]! * c[2] + r[3]!);
};
const gap = (a: number[], b: number[]) => Math.max(...a.map((v, n) => Math.abs(v - b[n]!)));

describe("coloursOf", () => {
  it("reads a plain colour", () => {
    const found = coloursOf([new Uint8ClampedArray([255, 0, 0, 255, 255, 0, 0, 255])])!;
    expect(found.mean).toEqual([1, 0, 0]);
    expect(found.contrast).toBeCloseTo(0, 5);
    expect(found.colour).toBeGreaterThan(0.4);
    expect(coloursOf([])).toBeNull();
  });

  it("sees a piece through its own settings", () => {
    const warm: Grade = { ...PLAIN, exposure: 0.2, warmth: 0.5 };
    const seen = coloursOf([picture()], warm)!;
    const made = coloursOf([picture(through(warm))])!;
    expect(gap(seen.mean, made.mean)).toBeLessThan(0.01);
    expect(seen.contrast).toBeCloseTo(made.contrast, 2);
  });
});

describe("matching", () => {
  it.each<Partial<Grade>>([
    { warmth: 0.5 },
    { exposure: -0.35, tint: 0.3 },
    { exposure: 0.15, contrast: -0.3, saturation: 0.3, warmth: -0.4 },
  ])("finds the settings that made the other shot: %o", (settings) => {
    const other = coloursOf([picture(through({ ...PLAIN, ...settings }))])!;
    const mine = coloursOf([picture()])!;
    const found = matching(mine, other, MOST);
    const after = coloursOf([picture()], found)!;
    expect(gap(after.mean, other.mean)).toBeLessThan(0.012);
    expect(after.contrast).toBeCloseTo(other.contrast, 1);
    expect(after.colour).toBeCloseTo(other.colour, 1);
  });

  it("changes nothing between two shots alike", () => {
    const mine = coloursOf([picture()])!;
    expect(sameGrade(matching(mine, mine, MOST), PLAIN)).toBe(true);
  });

  it("stops before a night becomes a day", () => {
    const night = coloursOf([picture((c) => c.map((v) => v * 0.1))])!;
    const day = coloursOf([picture()])!;
    const found = matching(night, day, MOST);
    expect(found.exposure).toBe(0.6);
    for (const key of ["contrast", "saturation", "warmth", "tint"] as const) {
      expect(Math.abs(found[key])).toBeLessThanOrEqual(0.8);
    }
  });

  it("does not break on a black picture", () => {
    const black = coloursOf([new Uint8ClampedArray([0, 0, 0, 255])])!;
    for (const found of [
      matching(black, coloursOf([picture()])!, MOST),
      matching(coloursOf([picture()])!, black, MOST),
    ]) {
      for (const key of ["exposure", "contrast", "saturation", "warmth", "tint"] as const) {
        expect(Number.isFinite(found[key])).toBe(true);
      }
    }
  });
});

describe("mixed", () => {
  it("gives less of the same settings", () => {
    const full: Grade = { ...PLAIN, exposure: 0.5, warmth: -0.31 };
    expect(mixed(full, 0.5)).toEqual({ ...PLAIN, exposure: 0.25, warmth: -0.15 });
    expect(sameGrade(mixed(full, 0), PLAIN)).toBe(true);
  });
});

describe("on the montage", () => {
  const piece = (id: string, shot: string | null, more: Partial<Piece> = {}) =>
    ({ id, shot_id: shot, kind: "clip", asset_id: `clip-${id}`, grade: PLAIN, ...more }) as Piece;
  const edit = {
    pieces: [
      piece("a", "s1"),
      piece("black", null, { kind: "colour", asset_id: null }),
      piece("b", "s2"),
      piece("picture", null, { kind: "image" }),
      piece("b2", "s2"),
      piece("c", "s3"),
      piece("d", "s4"),
    ],
  } as FilmEdit;
  const table = {
    shots: ["home", "home", "street", "home"].map((place_id, n) => ({ id: `s${n + 1}`, place_id })),
  } as FilmTable;
  const ids = (pieces: Piece[]) => pieces.map((p) => p.id);

  it("goes to the image before, and to the one after for the first", () => {
    expect(neighbourOf(edit, "b")?.id).toBe("a"); // not to the black between them
    expect(neighbourOf(edit, "a")?.id).toBe("b");
    expect(neighbourOf({ ...edit, pieces: edit.pieces.slice(0, 2) }, "a")).toBeNull();
  });

  it("knows the shots of the same place, until the film goes elsewhere", () => {
    expect(ids(besideIn(edit, table, "b"))).toEqual(["a", "b2"]);
    expect(besideIn(edit, table, "c")).toEqual([]);
    expect(besideIn(edit, table, "d")).toEqual([]); // back there, after another place
    expect(besideIn(edit, table, "picture")).toEqual([]);
  });

  it("keeps as much of it as asked, until somebody changes the colours", () => {
    const m = {
      anchor: "a",
      full: new Map([
        ["b", { ...PLAIN, warmth: 0.5 }],
        ["b2", { ...PLAIN, exposure: 0.4 }],
      ]),
      strength: 0.5,
    };
    const after = matched(edit, m);
    expect(after.pieces.map((p) => [p.grade.warmth, p.grade.exposure])).toEqual([
      ...[[0, 0], [0, 0], [0.25, 0], [0, 0], [0, 0.2], [0, 0], [0, 0]], // prettier-ignore
    ]);
    expect(stillMatched(after, m)).toBe(true);
    expect(stillMatched(matched(after, { ...m, strength: 1 }), m)).toBe(false);
    expect(stillMatched({ ...edit, pieces: edit.pieces.slice(0, 2) }, m)).toBe(false);
  });
});

describe("stillsOf", () => {
  const seen = (start: number, frames: number, speed = 1) =>
    stillsOf({ start, frames, speed } as Piece, 24, 20);
  it("looks at the part of the clip that is shown", () => {
    expect(seen(0, 48)).toEqual([0, 1, 2, 3, 4]); // two a second
    expect(seen(48, 48)).toEqual([4, 5, 6, 7, 8]);
    expect(seen(48, 24, 2)).toEqual([4, 5, 6, 7, 8]);
    expect(seen(0, 5)).toEqual([0]);
    expect(seen(200, 240)).toEqual([17, 18, 19]); // its last image stays
  });
  it("takes a dozen of a long one, all along", () => {
    const some = stillsOf({ start: 0, frames: 720, speed: 1 } as Piece, 24, 61);
    expect(some).toHaveLength(12);
    expect(some[0]).toBe(0);
    expect(some.at(-1)).toBeGreaterThan(50);
  });
});
