/**
 * What a person can do to the film on the editing table (ADR 0026, TM-03): each function takes a
 * montage and gives another one. The images follow each other without a hole, so whatever comes
 * after a change moves with it: titles, noises and voices go with the image they lie on, a music
 * and an ambience keep their time.
 */
import type { Asset } from "./lab";
import {
  type EditShot,
  type EditTake,
  type FilmEdit,
  type FilmTable,
  type Lengths,
  type Piece,
  type Sound,
  type Title,
  clipFrames,
  filmFrames,
  material,
  startsOf,
} from "./film";
import { shotNumber } from "./episode";
import { PLAIN } from "./grade";

/** Shorter, nobody sees it. */
/** The same film: what its parts are called does not count (`without_ids` of the server). */
export function sameFilm(a: FilmEdit, b: FilmEdit): boolean {
  const names = new Set(["id", "ir_version", "follow", "label", "shots"]);
  const written = (edit: FilmEdit) =>
    JSON.stringify(edit, (key, value: unknown) =>
      value !== null && typeof value === "object" && !Array.isArray(value)
        ? Object.fromEntries(
            Object.entries(value)
              .filter(([k]) => !names.has(k))
              .sort(([x], [y]) => (x < y ? -1 : 1)),
          )
        : value,
    );
  return a === b || written(a) === written(b);
}

export const SHORTEST = 3;
export const newId = (kind: "p" | "s" | "t") =>
  `${kind}${Math.random().toString(36).slice(2, 10).padEnd(8, "0")}`;

const clamp = (value: number, low: number, high: number) =>
  Math.min(Math.max(value, low), Math.max(low, high));

// ---------------------------------------------------------------- the images
/** Where what lies on the images goes when they change. */
function ripple(before: FilmEdit, pieces: Piece[]): Pick<FilmEdit, "sounds" | "titles"> {
  const old = startsOf(before.pieces);
  const now = new Map(startsOf(pieces).map((start, n) => [pieces[n]!.id, start]));
  const kept = new Map(pieces.map((p) => [p.id, p]));
  const last = Math.max(filmFrames({ pieces }) - 1, 0);
  const moved = (at: number): number => {
    let n = old.length - 1;
    while (n > 0 && old[n]! > at) n--;
    const piece = before.pieces[n];
    if (!piece) return at;
    const same = kept.get(piece.id);
    if (same) {
      // The same instant of its clip, whatever was cut off its beginning.
      const cut = same.speed === piece.speed ? (same.start - piece.start) / piece.speed : 0;
      const start = now.get(same.id)!;
      return clamp(start + Math.max(at - old[n]! - Math.round(cut), 0), 0, last);
    }
    // Its image is gone: where the next one now is.
    const next = before.pieces.slice(n + 1).find((p) => now.has(p.id));
    return clamp(next ? now.get(next.id)! : at, 0, last);
  };
  return {
    sounds: before.sounds.map((s) =>
      s.kind === "effect" || s.kind === "voice" ? { ...s, at: moved(s.at) } : s,
    ),
    titles: before.titles.map((t) => ({ ...t, at: moved(t.at) })),
  };
}

function withPieces(edit: FilmEdit, pieces: Piece[]): FilmEdit {
  return { ...edit, pieces, ...ripple(edit, pieces) };
}

function change(edit: FilmEdit, id: string, make: (piece: Piece) => Piece): FilmEdit {
  return withPieces(
    edit,
    edit.pieces.map((p) => (p.id === id ? make(p) : p)),
  );
}

/** Anything about a piece that does not move the others. */
export function setPiece(edit: FilmEdit, id: string, patch: Partial<Piece>): FilmEdit {
  return { ...edit, pieces: edit.pieces.map((p) => (p.id === id ? { ...p, ...patch } : p)) };
}

/** Where the piece on screen would be cut; null: too close to an edge of it. */
export function splitAt(edit: FilmEdit, frame: number): { index: number; into: number } | null {
  const starts = startsOf(edit.pieces);
  const index = edit.pieces.findIndex(
    (p, n) => frame > starts[n]! && frame < starts[n]! + p.frames,
  );
  if (index < 0) return null;
  const into = frame - starts[index]!;
  const { frames } = edit.pieces[index]!;
  return into < SHORTEST || frames - into < SHORTEST ? null : { index, into };
}

/** « Couper ici »: two pieces instead of one. Nothing is lost, and nothing moves. */
export function split(edit: FilmEdit, frame: number, id: string): FilmEdit {
  const found = splitAt(edit, frame);
  if (!found) return edit;
  const { index, into } = found;
  const piece = edit.pieces[index]!;
  const first: Piece = {
    ...piece,
    frames: into,
    tail: 0,
    join: { ...piece.join, frames: Math.min(piece.join.frames, into) },
  };
  const second: Piece = {
    ...piece,
    id,
    start: piece.kind === "clip" ? piece.start + Math.round(into * piece.speed) : 0,
    frames: piece.frames - into,
    lead: 0,
    join: { ...piece.join, kind: "cut", frames: 0 },
  };
  return { ...edit, pieces: edit.pieces.toSpliced(index, 1, first, second) };
}

/** Its beginning: `delta` images less, or more when it is negative and its clip has some. */
export function trimStart(edit: FilmEdit, id: string, delta: number): FilmEdit {
  return change(edit, id, (p) => {
    const more = p.kind === "clip" ? Math.floor(p.start / p.speed) : Infinity;
    const by = clamp(Math.round(delta), -more, p.frames - SHORTEST);
    const start = p.kind === "clip" ? Math.max(p.start + Math.round(by * p.speed), 0) : 0;
    return { ...p, start, frames: p.frames - by };
  });
}

/** How long it is seen. Longer than its clip, its last image stays. */
export function setFrames(edit: FilmEdit, id: string, frames: number, most: number): FilmEdit {
  const others = filmFrames(edit) - (edit.pieces.find((p) => p.id === id)?.frames ?? 0);
  return change(edit, id, (p) => ({
    ...p,
    frames: clamp(Math.round(frames), SHORTEST, most - others),
  }));
}

/**
 * How long a piece lasts when it is cut as its gesture is over, as Claude saw it in its clip, and
 * a little after (TM-05). Nothing when the piece starts after it.
 */
export function untilGesture(
  piece: Piece,
  table: Pick<FilmTable, "takes" | "settings">,
  lengths: Lengths,
  fps: number,
): number | undefined {
  const over = table.takes.find((t) => t.take_id === piece.take_id)?.action_end_s;
  if (over == null || over * fps <= piece.start) return undefined;
  const last = Math.round((over + table.settings.hold_s) * fps);
  const frames = Math.min(
    Math.round((last - piece.start) / piece.speed),
    material(piece, lengths, fps),
  );
  return frames >= SHORTEST ? frames : undefined;
}

/** Another part of the same clip, for as long. */
export function slip(edit: FilmEdit, id: string, start: number, lengths: Lengths): FilmEdit {
  const p = edit.pieces.find((x) => x.id === id);
  if (!p) return edit;
  const last = Math.floor(clipFrames(p, lengths, edit.fps) - p.frames * p.speed);
  return setPiece(edit, id, {
    start: clamp(Math.round(start), 0, Number.isFinite(last) ? last : p.start),
  });
}

/** Faster or slower: the same images of the clip, in less or more time. */
export function setSpeed(edit: FilmEdit, id: string, speed: number, lengths: Lengths): FilmEdit {
  return change(edit, id, (p) => {
    const there = Math.min(p.frames * p.speed, clipFrames(p, lengths, edit.fps) - p.start);
    return { ...p, speed, frames: Math.max(Math.round(there / speed), SHORTEST) };
  });
}

export function removePiece(edit: FilmEdit, id: string): FilmEdit {
  if (edit.pieces.length < 2) return edit;
  return withPieces(
    edit,
    edit.pieces.filter((p) => p.id !== id),
  );
}

export function duplicatePiece(edit: FilmEdit, id: string, copy: string): FilmEdit {
  const n = edit.pieces.findIndex((p) => p.id === id);
  if (n < 0) return edit;
  return withPieces(edit, edit.pieces.toSpliced(n + 1, 0, { ...edit.pieces[n]!, id: copy }));
}

/** `index`: its place among the others. */
export function movePiece(edit: FilmEdit, id: string, index: number): FilmEdit {
  const piece = edit.pieces.find((p) => p.id === id);
  if (!piece || edit.pieces.indexOf(piece) === index) return edit;
  return withPieces(edit, edit.pieces.filter((p) => p.id !== id).toSpliced(index, 0, piece));
}

export function insertPiece(edit: FilmEdit, piece: Piece, index: number): FilmEdit {
  return withPieces(edit, edit.pieces.toSpliced(index, 0, piece));
}

/** The cut closest to an instant: where something new goes. */
export function nearestCut(edit: FilmEdit, frame: number): number {
  const cuts = [...startsOf(edit.pieces), filmFrames(edit)];
  let best = 0;
  cuts.forEach((at, n) => {
    if (Math.abs(at - frame) < Math.abs(cuts[best]! - frame)) best = n;
  });
  return best;
}

const PIECE: Piece = {
  ir_version: "1",
  id: "",
  kind: "clip",
  asset_id: null,
  label: "",
  colour: "#000000",
  shot_id: null,
  take_id: null,
  follow: false,
  start: 0,
  frames: 48,
  speed: 1,
  volume: 1,
  lead: 0,
  tail: 0,
  view: { ir_version: "1", zoom: 1, x: 0, y: 0, fit: "whole" },
  grade: PLAIN,
  join: { ir_version: "1", kind: "cut", frames: 0 },
};

const IMAGE_S = 2;

/** A file as a piece of the film: a video whole, an image for two seconds. */
export function pieceOf(asset: Asset, fps: number, more: Partial<Piece> = {}): Piece {
  const video = asset.mime.startsWith("video/");
  const frames = video ? Math.floor(((asset.duration_ms ?? 0) / 1000) * fps + 1e-6) : IMAGE_S * fps;
  return {
    ...PIECE,
    id: newId("p"),
    kind: video ? "clip" : "image",
    asset_id: asset.id,
    frames: Math.max(frames, SHORTEST),
    // An image of another shape fills the frame: its bars would be a mistake more than a choice.
    view: { ...PIECE.view, fit: "fill" },
    ...more,
  };
}

export function colourPiece(colour: string, fps: number): Piece {
  return { ...PIECE, id: newId("p"), kind: "colour", colour, frames: fps };
}

/** A take, for the shot it films: the part the studio would have shown. */
export function takePiece(take: EditTake, shot: EditShot | undefined, fps: number): Piece {
  const whole = pieceOf(take.asset, fps, {
    shot_id: shot?.id ?? null,
    take_id: take.take_id,
    follow: take.kept,
    view: PIECE.view,
  });
  return shot && take.shot_ids.length === 1
    ? { ...whole, frames: Math.min(Math.round(shot.seconds * fps), whole.frames) }
    : whole;
}

// ---------------------------------------------------------------- sounds and titles
const SOUND: Sound = {
  ir_version: "1",
  id: "",
  kind: "music",
  asset_id: "",
  label: "",
  at: 0,
  start: 0,
  frames: 1,
  volume: 1,
  fade_in: 0,
  fade_out: 0,
  loop: false,
  duck: false,
};

/** An imported sound. A long one is a music: under the voices, from the start, to the end. */
export function soundOf(asset: Asset, label: string, edit: FilmEdit, at: number): Sound {
  const film = filmFrames(edit);
  const seconds = (asset.duration_ms ?? 0) / 1000;
  const frames = Math.max(Math.round(seconds * edit.fps), 1);
  const base = { ...SOUND, id: newId("s"), asset_id: asset.id, label: label.slice(0, 200) };
  if (seconds < 8) return { ...base, kind: "effect", at: clamp(at, 0, film - 1), frames };
  return {
    ...base,
    kind: "music",
    frames: Math.min(frames, film),
    volume: 0.6,
    fade_in: Math.round(edit.fps / 2),
    fade_out: edit.fps,
    duck: true,
  };
}

export function titleOf(text: string, at: number, fps: number): Title {
  return {
    ir_version: "1",
    id: newId("t"),
    text,
    at,
    frames: 2 * fps,
    x: 0.5,
    y: 0.3,
    size: 0.09,
    colour: "#ffffff",
    look: "plain",
    fade: 6,
  };
}

type Laid = "sounds" | "titles";

export function setLaid<K extends Laid>(
  edit: FilmEdit,
  list: K,
  id: string,
  patch: Partial<FilmEdit[K][number]>,
): FilmEdit {
  const items = edit[list] as { id: string }[];
  return { ...edit, [list]: items.map((x) => (x.id === id ? { ...x, ...patch } : x)) };
}

/** Its place in the film. */
export function moveLaid(edit: FilmEdit, list: Laid, id: string, at: number): FilmEdit {
  return setLaid(edit, list, id, { at: clamp(Math.round(at), 0, filmFrames(edit) - 1) });
}

/** Its beginning, on the film: a sound also starts later in its file. */
export function trimLaidStart(edit: FilmEdit, list: Laid, id: string, delta: number): FilmEdit {
  const item = (edit[list] as (Sound | Title)[]).find((x) => x.id === id);
  if (!item) return edit;
  const start = "start" in item ? item.start : Infinity;
  const loop = "loop" in item && item.loop;
  const by = clamp(Math.round(delta), -Math.min(item.at, start), item.frames - 1);
  const patch = { at: item.at + by, frames: item.frames - by };
  return setLaid(
    edit,
    list,
    id,
    "start" in item && !loop ? { ...patch, start: item.start + by } : patch,
  );
}

/** `most`: what is left of a sound that does not start again. */
export function setLaidFrames(
  edit: FilmEdit,
  list: Laid,
  id: string,
  frames: number,
  most = Infinity,
): FilmEdit {
  const item = (edit[list] as (Sound | Title)[]).find((x) => x.id === id);
  if (!item) return edit;
  const left = Math.min(most, filmFrames(edit) - item.at);
  return setLaid(edit, list, id, { frames: clamp(Math.round(frames), 1, left) });
}

export function removeLaid(edit: FilmEdit, list: Laid, id: string): FilmEdit {
  const items = edit[list] as { id: string }[];
  return { ...edit, [list]: items.filter((x) => x.id !== id) };
}

/** Rows where nothing hides anything else. */
export function rowsOf<T extends { at: number; frames: number }>(items: readonly T[]): T[][] {
  const rows: T[][] = [];
  for (const item of [...items].sort((a, b) => a.at - b.at)) {
    const row = rows.find((r) => r.at(-1)!.at + r.at(-1)!.frames <= item.at);
    if (row) row.push(item);
    else rows.push([item]);
  }
  return rows;
}

// ---------------------------------------------------------------- snapping
/** `at`, or the closest of the marks when it is near enough. */
export function snapped(at: number, marks: readonly number[], near: number): number {
  let best = at;
  let gap = near;
  for (const mark of marks) {
    const d = Math.abs(mark - at);
    if (d <= gap) [best, gap] = [mark, d];
  }
  return best;
}

// ---------------------------------------------------------------- going back
export interface History {
  past: FilmEdit[];
  now: FilmEdit;
  future: FilmEdit[];
  /** The gesture under way: what it changes is one step. */
  gesture: string | null;
}

export const PAST = 200;
export const opened = (now: FilmEdit): History => ({ past: [], now, future: [], gesture: null });

export function step(h: History, now: FilmEdit, gesture: string | null = null): History {
  if (now === h.now) return h;
  if (gesture !== null && gesture === h.gesture) return { ...h, now, future: [] };
  return { past: [...h.past, h.now].slice(-PAST), now, future: [], gesture };
}

export function undo(h: History): History {
  const now = h.past.at(-1);
  if (!now) return h;
  return { past: h.past.slice(0, -1), now, future: [h.now, ...h.future], gesture: null };
}

export function redo(h: History): History {
  const [now, ...future] = h.future;
  if (!now) return h;
  return { past: [...h.past, h.now], now, future, gesture: null };
}

// ---------------------------------------------------------------- words
/** "2,5 s", to the hundredth: what a cut is about. */
export function tight(frames: number, fps: number): string {
  return `${(frames / fps).toLocaleString("fr-FR", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}\u202fs`;
}

/** "0:07.12": seconds, then the image. */
export function timecode(frame: number, fps: number): string {
  const whole = Math.max(Math.floor(frame), 0);
  const s = Math.floor(whole / fps);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}.${String(whole % fps).padStart(2, "0")}`;
}

const LONGEST = 32;

/** What a piece is called: « Plan 3 », the name of its file, « Image ». */
export function pieceName(piece: Piece, table: Pick<FilmTable, "shots">): string {
  const shot = table.shots.find((s) => s.id === piece.shot_id);
  if (shot) return `Plan ${shotNumber(shot.key)}`;
  // An image of the gallery is called by what was asked of it: its first words are enough.
  if (piece.label.length > LONGEST) return `${piece.label.slice(0, LONGEST).trimEnd()}…`;
  if (piece.label) return piece.label;
  return { clip: "Vidéo ajoutée", image: "Image", colour: "Fond uni" }[piece.kind];
}

export const SOUND_NAMES: Record<Sound["kind"], string> = {
  music: "Musique",
  ambience: "Ambiance",
  effect: "Bruitage",
  voice: "Voix",
};
