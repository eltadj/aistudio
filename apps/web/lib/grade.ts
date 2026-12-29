/**
 * The colours of a piece as one matrix (ADR 0026, TM-06), the mirror of
 * `studio_core/post/grade.py`: the browser gives it to its drawing (`film-screen.ts`), the server to FFmpeg.
 */
import type { Grade } from "./film";

export const BALANCE = 0.2;
export const LUMA = [0.2126, 0.7152, 0.0722] as const;

export const PLAIN: Grade = {
  ir_version: "1",
  exposure: 0,
  contrast: 0,
  saturation: 0,
  warmth: 0,
  tint: 0,
};

export const isPlain = (g: Grade) =>
  !g.exposure && !g.contrast && !g.saturation && !g.warmth && !g.tint;

/** Three rows (red, green, blue) of four: what each takes of the three, then what is added. */
export function gradeMatrix(g: Grade): number[][] {
  const exposure = 2 ** g.exposure;
  const gains = [
    exposure * (1 + BALANCE * g.warmth),
    exposure * (1 - BALANCE * g.tint),
    exposure * (1 - BALANCE * g.warmth),
  ];
  const contrast = 2 ** g.contrast;
  const kept = 1 + g.saturation;
  return [0, 1, 2].map((row) => [
    ...LUMA.map(
      (l, column) => (l * (1 - kept) + (row === column ? kept : 0)) * contrast * gains[column]!,
    ),
    0.5 * (1 - contrast),
  ]);
}
