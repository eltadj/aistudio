/**
 * The zone of an edit (docs/plan.md 17.5, S6; L2-03): a rectangle or a lasso drawn on an image
 * or a video, in fractions of the picture. It goes to the API as a `Region`: a black-and-white
 * PNG at the size of the source (white: what changes), its bounding box, which words the zone
 * for a model without masks, and for a video the time range. The drawing is pure and
 * unit-tested; the two files are made in the page.
 */
import type { GenerationSpec } from "./lab";

export type ZoneShape = "rect" | "lasso";
export type Point = readonly [number, number];
export type Box = readonly [number, number, number, number];
export interface TimeRange {
  startMs: number;
  endMs: number;
}
/** What is being drawn in the viewer. `atMs`: the frame on screen when the outline ended. */
export interface Zone {
  shape: ZoneShape;
  points: Point[];
  range: TimeRange | null;
  atMs: number;
}
export const NO_ZONE: Zone = { shape: "rect", points: [], range: null, atMs: 0 };
export type Region = NonNullable<GenerationSpec["region"]>;

/** Smaller than this on a side, it is a slip of the hand. */
export const MIN_SIDE = 0.02;
/** Two points of a lasso closer than this are one. */
const MIN_STEP = 0.004;

const clamp = (v: number) => Math.min(1, Math.max(0, v));

/** A pointer position over the picture, in fractions of it. */
export function pointAt(
  clientX: number,
  clientY: number,
  rect: { left: number; top: number; width: number; height: number },
): Point {
  return [
    clamp((clientX - rect.left) / Math.max(1, rect.width)),
    clamp((clientY - rect.top) / Math.max(1, rect.height)),
  ];
}

/** The outline while drawing: the rectangle between two corners, or the lasso so far. */
export function extend(shape: ZoneShape, points: readonly Point[], to: Point): Point[] {
  const first = points[0];
  if (!first) return [to];
  if (shape === "rect") {
    return [first, [to[0], first[1]], to, [first[0], to[1]]];
  }
  const last = points[points.length - 1]!;
  if (Math.hypot(to[0] - last[0], to[1] - last[1]) < MIN_STEP) return [...points];
  return [...points, to];
}

export function boxOf(points: readonly Point[]): Box | null {
  if (points.length < 3) return null;
  const xs = points.map((p) => p[0]);
  const ys = points.map((p) => p[1]);
  const [x, y] = [Math.min(...xs), Math.min(...ys)];
  return [x, y, Math.max(...xs) - x, Math.max(...ys) - y];
}

/** A finished outline, or none when it is too small to mean anything. */
export function settled(points: readonly Point[]): Point[] {
  const box = boxOf(points);
  return box && box[2] >= MIN_SIDE && box[3] >= MIN_SIDE ? [...points] : [];
}

export const svgPoints = (points: readonly Point[], width: number, height: number) =>
  points.map(([x, y]) => `${(x * width).toFixed(1)},${(y * height).toFixed(1)}`).join(" ");

/** The `Region` of a request; null when nothing is drawn nor timed. */
export function regionOf(
  points: readonly Point[],
  maskAssetId: string | null,
  range: TimeRange | null = null,
): Region | null {
  const box = boxOf(points);
  if (!box && !range) return null;
  const round = (v: number) => Math.round(v * 1e4) / 1e4;
  const [x, y] = box ? [round(box[0]), round(box[1])] : [0, 0];
  return {
    ir_version: "1",
    box: box
      ? [x, y, Math.min(round(box[2]), round(1 - x)), Math.min(round(box[3]), round(1 - y))]
      : null,
    mask_asset_id: box ? maskAssetId : null,
    t_start_ms: range ? Math.round(range.startMs) : null,
    t_end_ms: range ? Math.round(range.endMs) : null,
  } as Region;
}

/** The `Region` of a note (M7-02): the range set, else the image on screen, and the zone when one
 * is drawn (its box: nothing is cut out). */
export function momentOf(zone: Zone): Region {
  const range = zone.range ?? { startMs: zone.atMs, endMs: zone.atMs + 1 };
  return regionOf(zone.points, null, range)!;
}

/** The bounds of a time range as they are set one after the other; the later one wins. */
export function withBound(
  range: TimeRange | null,
  bound: "start" | "end",
  ms: number,
  durationMs: number,
): TimeRange {
  const now = range ?? { startMs: 0, endMs: durationMs };
  if (bound === "start") {
    return { startMs: ms, endMs: now.endMs > ms ? now.endMs : durationMs };
  }
  return { startMs: now.startMs < ms ? now.startMs : 0, endMs: ms };
}

// ------------------------------------------------------------------ files (in the page)
function canvasOf(width: number, height: number) {
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  return { canvas, context: canvas.getContext("2d")! };
}

async function png(canvas: HTMLCanvasElement, name: string): Promise<File> {
  const blob = await new Promise<Blob | null>((done) => canvas.toBlob(done, "image/png"));
  if (!blob) throw new Error("le navigateur n’a pas pu préparer la zone");
  return new File([blob], name, { type: "image/png" });
}

/** The mask of the zone, white on black, at the size of the source. */
export async function maskFile(
  points: readonly Point[],
  width: number,
  height: number,
): Promise<File> {
  const { canvas, context } = canvasOf(width, height);
  context.fillStyle = "#000";
  context.fillRect(0, 0, width, height);
  context.fillStyle = "#fff";
  context.beginPath();
  points.forEach(([x, y], i) =>
    i ? context.lineTo(x * width, y * height) : context.moveTo(x * width, y * height),
  );
  context.closePath();
  context.fill();
  return png(canvas, "zone.png");
}

async function readBlob(src: string): Promise<Blob> {
  const response = await fetch(src);
  if (!response.ok) throw new Error(`le média source n’a pas pu être lu (${response.status})`);
  return response.blob();
}

async function cut(
  source: CanvasImageSource,
  width: number,
  height: number,
  box: Box,
): Promise<File> {
  const [x, y] = [Math.floor(box[0] * width), Math.floor(box[1] * height)];
  const w = Math.max(1, Math.min(width - x, Math.ceil(box[2] * width)));
  const h = Math.max(1, Math.min(height - y, Math.ceil(box[3] * height)));
  const { canvas, context } = canvasOf(w, h);
  context.drawImage(source, x, y, w, h, 0, 0, w, h);
  return png(canvas, "zone-recadree.png");
}

/** The zone cut out of the image, for a model that takes no mask: it sees what to change. */
export async function cropFile(src: string, box: Box): Promise<File> {
  const bitmap = await createImageBitmap(await readBlob(src));
  return cut(bitmap, bitmap.width, bitmap.height, box);
}

/** The same for a video, on the frame the zone was drawn on. */
export async function frameCropFile(src: string, atS: number, box: Box): Promise<File> {
  const url = URL.createObjectURL(await readBlob(src));
  const video = document.createElement("video");
  try {
    video.muted = true;
    video.preload = "auto";
    await new Promise<void>((done, fail) => {
      video.onloadeddata = () => done();
      video.onerror = () => fail(new Error("la vidéo source n’a pas pu être lue"));
      video.src = url;
    });
    if (atS > 0) {
      await new Promise<void>((done) => {
        video.onseeked = () => done();
        video.currentTime = Math.min(atS, Math.max(0, video.duration - 0.05));
      });
    }
    return await cut(video, video.videoWidth, video.videoHeight, box);
  } finally {
    URL.revokeObjectURL(url);
  }
}
