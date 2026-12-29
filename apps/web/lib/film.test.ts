import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import {
  type FilmEdit,
  type Grade,
  type Piece,
  type Said,
  type Strip,
  captionsOf,
  ducking,
  filmFrames,
  levelAt,
  lookAt,
  stripsOf,
  titlesAt,
  whole,
} from "./film";
import { gradeMatrix } from "./grade";

/** What the server makes of the same montages (`tests/unit/test_film_edit.py`). */
const SHARED = JSON.parse(
  readFileSync(join(__dirname, "../../../tests/fixtures/film-edit.json"), "utf8"),
) as {
  settings: {
    fade_s: number;
    overlap_s: number;
    duck_db: number;
    duck_ramp_s: number;
    duck_gap_s: number;
    min_s: number;
  };
  stock: Record<string, { kind: string; seconds: number }>;
  said: Record<string, { line_id: string; rows: [string, number, number][][] }[]>;
  cases: {
    name: string;
    edit: FilmEdit;
    seconds: number;
    strips: Strip[];
    captions: [number, number, string[], string][];
    quiet: [number, number][];
  }[];
  grades: { grade: Grade; matrix: number[][] }[];
};
const LENGTHS = new Map(Object.entries(SHARED.stock).map(([id, x]) => [id, x.seconds]));
const SAID: Said = new Map(
  Object.entries(SHARED.said).map(([id, chunks]) => [
    id,
    chunks.map((c) => ({
      line_id: c.line_id,
      rows: c.rows.map((row) => row.map(([text, start_s, end_s]) => ({ text, start_s, end_s }))),
    })),
  ]),
);

describe("the same film as the server's", () => {
  it.each(SHARED.cases.map((c) => [c.name, c] as const))("%s", (_, c) => {
    const edit = whole(c.edit);
    const film = filmFrames(edit) / edit.fps;
    expect(film).toBeCloseTo(c.seconds, 3);
    const strips = stripsOf(edit, LENGTHS, SHARED.settings);
    expect(strips).toHaveLength(c.strips.length);
    strips.forEach((strip, n) => {
      for (const [name, value] of Object.entries(c.strips[n]!)) {
        const have = strip[name as keyof Strip];
        if (typeof value === "number") expect(have, name).toBeCloseTo(value, 3);
        else expect(have, name).toBe(value);
      }
    });
    const captions = captionsOf(strips, SAID, SHARED.settings.min_s, film);
    expect(captions.map((x) => [x.lines, x.line_id])).toEqual(c.captions.map((x) => [x[2], x[3]]));
    captions.forEach((x, n) => {
      expect(x.start_s).toBeCloseTo(c.captions[n]![0], 2);
      expect(x.end_s).toBeCloseTo(c.captions[n]![1], 2);
    });
    const quiet = ducking(captions, SHARED.settings);
    expect(quiet).toHaveLength(c.quiet.length);
    quiet.forEach(([at, level], n) => {
      expect(at).toBeCloseTo(c.quiet[n]![0], 2);
      expect(level).toBeCloseTo(c.quiet[n]![1], 3);
    });
  });

  it.each(SHARED.grades.map((g) => [JSON.stringify(g.grade), g] as const))("colours %s", (_, g) => {
    gradeMatrix(g.grade).forEach((row, y) =>
      row.forEach((value, x) => expect(value).toBeCloseTo(g.matrix[y]![x]!, 4)),
    );
  });
});

const A = "00000000-0000-4000-8000-000000000001"; // four seconds
const plain = SHARED.cases[0]!.edit.pieces[0]!;
const piece = (id: string, frames: number, more: Partial<Piece> = {}): Piece => ({
  ...plain,
  id,
  frames,
  start: 0,
  ...more,
});
const film = (pieces: Piece[], more: Partial<FilmEdit> = {}): FilmEdit => ({
  ...whole(SHARED.cases[0]!.edit),
  pieces,
  ...more,
});
const into = (kind: Piece["join"]["kind"], frames: number) => ({ ...plain.join, kind, frames });

describe("what is on screen", () => {
  it("follows the clip at its speed, then holds its last image", () => {
    const edit = film([piece("a", 24, { start: 12 }), piece("b", 120, { start: 48, speed: 2 })]);
    expect(lookAt(edit, 0, LENGTHS)?.top).toMatchObject({ index: 0, clipS: 0.5, held: false });
    expect(lookAt(edit, 34, LENGTHS)?.top).toMatchObject({ index: 1, clipS: 68 / 24, held: false });
    expect(lookAt(edit, 100, LENGTHS)?.top).toMatchObject({ clipS: 95 / 24, held: true });
  });

  it("mixes two images, the one before going on under the new one", () => {
    const edit = film([
      piece("a", 48),
      piece("b", 48, { asset_id: A, join: into("dissolve", 12) }),
    ]);
    const look = lookAt(edit, 54, LENGTHS)!;
    expect(look).toMatchObject({ mix: 0.5, veil: null, top: { index: 1, clipS: 0.25 } });
    expect(look.under).toMatchObject({ index: 0, clipS: 54 / 24 });
    expect(lookAt(edit, 60, LENGTHS)).toMatchObject({ mix: 1, under: null });
  });

  it("goes through black or white, half before the cut and half after, and ends in the dark", () => {
    const edit = film([piece("a", 48), piece("b", 48, { join: into("white", 16) })], {
      ending: 12,
    });
    const veil = (frame: number) => lookAt(edit, frame, LENGTHS)!.veil;
    expect(veil(39)).toBeNull();
    expect(veil(44)).toEqual({ colour: "white", opacity: 0.5 });
    expect(veil(48)).toEqual({ colour: "white", opacity: 1 });
    expect(veil(52)).toEqual({ colour: "white", opacity: 0.5 });
    expect(veil(56)).toBeNull();
    expect(veil(90)).toEqual({ colour: "black", opacity: 0.5 });
  });

  it("shows a title while it lasts", () => {
    const title = {
      ...{ ir_version: "1" as const, id: "t", text: "Fin", at: 24, frames: 24, x: 0.5, y: 0.5 },
      ...{ size: 0.1, colour: "#ffffff", look: "plain" as const, fade: 6 },
    };
    const edit = film([piece("a", 72)], { titles: [title] });
    expect(titlesAt(edit, 23)).toEqual([]);
    expect(titlesAt(edit, 27)).toEqual([{ title, opacity: 0.5 }]);
    expect(titlesAt(edit, 36)[0]!.opacity).toBe(1);
    expect(titlesAt(edit, 48)).toEqual([]);
  });

  it("reads a level between two points", () => {
    const points = ducking([{ start_s: 2, end_s: 3, lines: [], line_id: "l" }], SHARED.settings);
    expect(levelAt(points, 0)).toBe(1);
    expect(levelAt(points, 2.5)).toBeCloseTo(0.2512, 3);
    expect(levelAt(points, 1.875)).toBeCloseTo((1 + 0.2512) / 2, 3);
    expect(levelAt(points, 9)).toBe(1);
    expect(levelAt([], 1)).toBe(1);
  });
});
