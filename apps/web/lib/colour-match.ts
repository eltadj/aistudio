/**
 * The colours of a shot brought to those of another (TM-06): what their images are like on
 * average, then the settings of `grade.ts` that take one there. A place to start from, that a
 * person softens or takes away: two shots do not show the same things.
 */
import type { EditSettings, FilmEdit, FilmTable, Grade, Piece } from "./film";
import { BALANCE, LUMA, PLAIN, gradeMatrix, isPlain } from "./grade";

type Match = EditSettings["match"];

export interface Colours {
  /** Red, green and blue, from 0 to 1. */
  mean: [number, number, number];
  /** How far from their average the lights and the darks go. */
  contrast: number;
  /** How far from grey the colours go. */
  colour: number;
}

const luma = (c: readonly number[]) => LUMA.reduce((sum, l, n) => sum + l * c[n]!, 0);
const within = (v: number, most: number) => Math.min(Math.max(v, -most), most);

/** `images`: red, green, blue and alpha, from 0 to 255; `grade`: seen through these settings. */
export function coloursOf(
  images: readonly Uint8ClampedArray[],
  grade: Grade = PLAIN,
): Colours | null {
  const rows = isPlain(grade) ? null : gradeMatrix(grade);
  const sum = [0, 0, 0];
  let count = 0;
  let light = 0;
  let light2 = 0;
  let away = 0;
  for (const data of images) {
    for (let i = 0; i + 3 < data.length; i += 4) {
      let c = [data[i]! / 255, data[i + 1]! / 255, data[i + 2]! / 255];
      if (rows) {
        c = rows.map((r) =>
          Math.min(Math.max(r[0]! * c[0]! + r[1]! * c[1]! + r[2]! * c[2]! + r[3]!, 0), 1),
        );
      }
      const l = luma(c);
      for (let n = 0; n < 3; n++) {
        sum[n]! += c[n]!;
        away += (c[n]! - l) ** 2 / 3;
      }
      light += l;
      light2 += l * l;
      count++;
    }
  }
  if (count === 0) return null;
  return {
    mean: [sum[0]! / count, sum[1]! / count, sum[2]! / count],
    contrast: Math.sqrt(Math.max(light2 / count - (light / count) ** 2, 0)),
    colour: Math.sqrt(away / count),
  };
}

/** The settings that give `from` the colours of `to`, as far as they may go (`most`). */
export function matching(from: Colours, to: Colours, most: Match): Grade {
  const ratio = (a: number, b: number) => (a > 0.01 && b > 0.01 ? a / b : 1);
  const target = luma(to.mean);
  let g = { exposure: 0, contrast: 0, saturation: 0, warmth: 0, tint: 0 };
  // Each setting changes what the others have to do: a few rounds settle them.
  for (let round = 0; round < 12; round++) {
    const light = 2 ** g.exposure;
    const contrast = within(Math.log2(ratio(to.contrast, from.contrast * light)), most.contrast);
    const steep = 2 ** contrast;
    const saturation = within(ratio(to.colour, from.colour * light * steep) - 1, most.saturation);
    const [r, green, b] = to.mean.map((c, n) => {
      const before = target + (c - target) / (1 + saturation);
      return Math.max((before - 0.5 * (1 - steep)) / (steep * Math.max(from.mean[n]!, 0.02)), 0.1);
    }) as [number, number, number];
    const exposure = within(Math.log2((r + b) / 2), most.exposure);
    g = {
      exposure,
      contrast,
      saturation,
      warmth: within((r - b) / (r + b) / BALANCE, most.warmth),
      tint: within((1 - (2 * green) / (r + b)) / BALANCE, most.tint),
    };
  }
  return mixed({ ir_version: "1", ...g }, 1);
}

/** The same settings, less of them; to the hundredth, as the sliders write them. */
export function mixed(grade: Grade, strength: number): Grade {
  const part = (v: number) => Math.round(v * strength * 100) / 100 || 0;
  return {
    ir_version: "1",
    exposure: part(grade.exposure),
    contrast: part(grade.contrast),
    saturation: part(grade.saturation),
    warmth: part(grade.warmth),
    tint: part(grade.tint),
  };
}

export const sameGrade = (a: Grade, b: Grade) =>
  a.exposure === b.exposure &&
  a.contrast === b.contrast &&
  a.saturation === b.saturation &&
  a.warmth === b.warmth &&
  a.tint === b.tint;

// ------------------------------------------------------------------ on the montage
const pictured = (p: Piece) => p.kind !== "colour" && !!p.asset_id;

/** What a piece is brought to: the image before it, or after it for the first one. */
export function neighbourOf(edit: FilmEdit, id: string): Piece | null {
  const index = edit.pieces.findIndex((p) => p.id === id);
  if (index < 0) return null;
  return (
    edit.pieces.slice(0, index).findLast(pictured) ??
    edit.pieces.slice(index + 1).find(pictured) ??
    null
  );
}

/** The other pieces in the same place: the shots around it, until the film goes elsewhere. */
export function besideIn(edit: FilmEdit, table: Pick<FilmTable, "shots">, id: string): Piece[] {
  const places = new Map(table.shots.map((s) => [s.id, s.place_id]));
  const place = (p: Piece) => (p.shot_id ? places.get(p.shot_id) : undefined);
  const index = edit.pieces.findIndex((p) => p.id === id);
  const here = index < 0 ? undefined : place(edit.pieces[index]!);
  if (here === undefined) return [];
  // An image or a colour a person put there says nothing of the place: it is passed over.
  const around = (side: Piece[]) => {
    const end = side.findIndex((p) => (place(p) ?? here) !== here);
    return side.slice(0, end < 0 ? undefined : end).filter((p) => place(p) === here && pictured(p));
  };
  return [
    ...around(edit.pieces.slice(0, index).reverse()).reverse(),
    ...around(edit.pieces.slice(index + 1)),
  ];
}

/** Pieces brought to the colours of another: all the way, and how much of it is kept. */
export interface Matched {
  anchor: string;
  full: ReadonlyMap<string, Grade>;
  strength: number;
}

export const matched = (edit: FilmEdit, m: Matched): FilmEdit => ({
  ...edit,
  pieces: edit.pieces.map((p) => {
    const full = m.full.get(p.id);
    return full ? { ...p, grade: mixed(full, m.strength) } : p;
  }),
});

/** Nobody changed these colours since: how much of it can still be chosen. */
export function stillMatched(edit: FilmEdit, m: Matched): boolean {
  const there = edit.pieces.filter((p) => m.full.has(p.id));
  return (
    there.length > 0 && there.every((p) => sameGrade(p.grade, mixed(m.full.get(p.id)!, m.strength)))
  );
}
