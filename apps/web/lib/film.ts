/**
 * The film a person makes on the editing table, worked out in the browser (ADR 0026, TM-03): what
 * is seen, heard and read at an instant, before anything is made. The server works out the same
 * things to make the files (`studio_core/post/cutting.py`, `mix.py`, `captions.py`): both read
 * `tests/fixtures/film-edit.json`. Every position is a number of images of the film.
 */
import type { components } from "@studio/ts-types/api";

type Schemas = components["schemas"];
export type FilmTable = Schemas["FilmEditOut"];
export type EditTake = Schemas["EditTakeOut"];
export type EditShot = Schemas["EditShotOut"];
export type EditSettings = Schemas["EditSettingsOut"];
export type Piece = Schemas["Piece"];
export type Sound = Schemas["Sound"];
export type Title = Schemas["Title"];
export type Grade = Schemas["Grade"];
export type Join = Schemas["Join"];
export type JoinKind = Join["kind"];
type Chunk = Schemas["ChunkOut"];

/** The document, all its lists there. */
export type FilmEdit = Omit<Schemas["FilmEdit"], "sounds" | "titles" | "shots"> & {
  sounds: Sound[];
  titles: Title[];
  shots: string[];
};

export function whole(edit: Schemas["FilmEdit"]): FilmEdit {
  return {
    ...edit,
    sounds: edit.sounds ?? [],
    titles: edit.titles ?? [],
    shots: edit.shots ?? [],
  };
}

export const filmFrames = (edit: Pick<FilmEdit, "pieces">) =>
  edit.pieces.reduce((sum, p) => sum + p.frames, 0);

/** The image of the film each piece starts on. */
export function startsOf(pieces: readonly Pick<Piece, "frames">[]): number[] {
  let at = 0;
  return pieces.map((p) => {
    const start = at;
    at += p.frames;
    return start;
  });
}

/** Which piece is on screen; -1 for a film without any. */
export function pieceAt(edit: Pick<FilmEdit, "pieces">, frame: number): number {
  const starts = startsOf(edit.pieces);
  for (let n = starts.length - 1; n >= 0; n--) if (frame >= starts[n]!) return n;
  return starts.length ? 0 : -1;
}

/** How long each file is, in seconds; a still image has none. */
export type Lengths = ReadonlyMap<string, number>;

/** The images of a clip, at the pace of the film; `Infinity` for what does not move. */
export function clipFrames(piece: Piece, lengths: Lengths, fps: number): number {
  if (piece.kind !== "clip" || !piece.asset_id) return Infinity;
  const seconds = lengths.get(piece.asset_id);
  return seconds ? Math.floor(seconds * fps + 1e-6) : Infinity;
}

/** How many images of the film a piece can last before it holds its last one. */
export function material(piece: Piece, lengths: Lengths, fps: number): number {
  return Math.max(Math.floor((clipFrames(piece, lengths, fps) - piece.start) / piece.speed), 0);
}

// ---------------------------------------------------------------- what is seen
export interface Shown {
  index: number;
  piece: Piece;
  /** Where it is in its clip, in seconds. */
  clipS: number;
  /** Its clip is over: the last image stays. */
  held: boolean;
}

export interface Look {
  top: Shown;
  /** The piece before, still there under a dissolve; `mix`: how much of the new one is seen. */
  under: Shown | null;
  mix: number;
  /** Black or white over the image. */
  veil: { colour: "black" | "white"; opacity: number } | null;
}

function shown(edit: FilmEdit, index: number, into: number, lengths: Lengths): Shown {
  const piece = edit.pieces[index]!;
  const last = clipFrames(piece, lengths, edit.fps) - 1;
  const at = piece.start + into * piece.speed;
  return {
    index,
    piece,
    clipS: Math.max(Math.min(at, last), 0) / edit.fps,
    held: piece.kind === "clip" && at > last,
  };
}

/** What the film shows at an image of it. */
export function lookAt(edit: FilmEdit, frame: number, lengths: Lengths): Look | null {
  const index = pieceAt(edit, frame);
  if (index < 0) return null;
  const starts = startsOf(edit.pieces);
  const piece = edit.pieces[index]!;
  const into = Math.max(frame - starts[index]!, 0);
  const { join } = piece;
  let under: Shown | null = null;
  let mix = 1;
  let veil: Look["veil"] = null;
  const mixed = Math.min(join.frames, piece.frames);
  if (join.kind === "dissolve" && index > 0 && into < mixed) {
    const before = edit.pieces[index - 1]!;
    under = shown(edit, index - 1, before.frames + into, lengths);
    mix = into / mixed;
  }
  if ((join.kind === "black" || join.kind === "white") && mixed) {
    const rise = index === 0 ? mixed : Math.floor((mixed + 1) / 2);
    if (into < rise) veil = { colour: join.kind, opacity: 1 - into / rise };
  }
  const after = edit.pieces[index + 1]?.join;
  if (after && (after.kind === "black" || after.kind === "white")) {
    const fall = Math.min(Math.floor(after.frames / 2), piece.frames);
    const left = piece.frames - into;
    if (fall && left <= fall) {
      const opacity = 1 - left / fall;
      if (!veil || opacity > veil.opacity) veil = { colour: after.kind, opacity };
    }
  }
  const ending = Math.min(edit.ending, piece.frames);
  if (index === edit.pieces.length - 1 && ending) {
    const left = piece.frames - into;
    if (left <= ending) veil = { colour: "black", opacity: 1 - left / ending };
  }
  return { top: shown(edit, index, into, lengths), under, mix, veil };
}

/** The titles there at an image of the film, with how much of each is seen. */
export function titlesAt(edit: FilmEdit, frame: number): { title: Title; opacity: number }[] {
  return edit.titles.flatMap((title) => {
    const into = frame - title.at;
    if (into < 0 || into >= title.frames) return [];
    const fade = Math.min(title.fade, Math.floor(title.frames / 2));
    const opacity = fade ? Math.min(1, into / fade, (title.frames - into) / fade) : 1;
    return [{ title, opacity }];
  });
}

// ---------------------------------------------------------------- what is heard
export interface Strip {
  /** Its file. */
  source: string;
  /** In the film, in seconds. */
  at: number;
  /** In its file. */
  start: number;
  /** In the film. */
  seconds: number;
  speed: number;
  volume: number;
  fade_in: number;
  fade_out: number;
  loop: boolean;
  duck: boolean;
  /** The sound of a clip. */
  voice: boolean;
  /** The first piece it is the sound of, or the sound laid on the film. */
  of: string;
}

type SoundSettings = Pick<
  EditSettings,
  "fade_s" | "overlap_s" | "duck_db" | "duck_ramp_s" | "duck_gap_s"
>;

const same = (a: object, b: object) => JSON.stringify(a) === JSON.stringify(b);

/** `after` is the rest of the same clip, shown and heard the same way: a clip cut in two and not
 * changed since is still one stretch. */
function goesOn(a: Piece, b: Piece): boolean {
  return (
    a.kind === "clip" &&
    b.kind === "clip" &&
    a.asset_id === b.asset_id &&
    Math.abs(a.start + a.frames * a.speed - b.start) < 1e-6 &&
    b.join.kind === "cut" &&
    a.speed === b.speed &&
    a.volume === b.volume &&
    same(a.view, b.view) &&
    same(a.grade, b.grade) &&
    a.tail === 0 &&
    b.lead === 0
  );
}

export interface Run {
  first: number;
  last: number;
  frames: number;
}

/** The pieces that follow each other in the same clip, as one. */
export function runsOf(pieces: readonly Piece[]): Run[] {
  const found: Run[] = [];
  pieces.forEach((piece, n) => {
    const before = found.at(-1);
    if (before && goesOn(pieces[n - 1]!, piece)) {
      before.last = n;
      before.frames += piece.frames;
    } else found.push({ first: n, last: n, frames: piece.frames });
  });
  return found;
}

const round = (value: number, digits: number) => {
  const by = 10 ** digits;
  return Math.round(value * by) / by;
};

/** Nothing before the film or its file, nothing after them. */
function within(strip: Strip, length: number | undefined, film: number): Strip | null {
  const late = Math.max(-strip.at, -strip.start / strip.speed, 0);
  const at = strip.at + late;
  const start = strip.start + late * strip.speed;
  let end = Math.min(strip.at + strip.seconds, film);
  if (length && !strip.loop) end = Math.min(end, at + (length - start) / strip.speed);
  const seconds = end - at;
  if (seconds < 0.01) return null;
  return {
    ...strip,
    at: round(at, 6),
    start: round(Math.max(start, 0), 6),
    seconds: round(seconds, 6),
    fade_in: round(Math.min(strip.fade_in, seconds / 2), 6),
    fade_out: round(Math.min(strip.fade_out, seconds / 2), 6),
  };
}

/** What is heard, the clips then the sounds laid on the film. */
export function stripsOf(edit: FilmEdit, lengths: Lengths, settings: SoundSettings): Strip[] {
  const { fps, pieces } = edit;
  const starts = startsOf(pieces);
  const film = filmFrames(edit) / fps;
  const found: Strip[] = [];
  const add = (strip: Strip, length: number | undefined) => {
    const kept = within(strip, length, film);
    if (kept && kept.volume > 0) found.push(kept);
  };
  for (const run of runsOf(pieces)) {
    const piece = pieces[run.first]!;
    if (piece.kind !== "clip" || !piece.asset_id || piece.volume <= 0) continue;
    const after = pieces[run.last + 1]?.join;
    const lead = piece.lead / fps;
    let tail = pieces[run.last]!.tail / fps;
    let fadeIn = lead > 0 ? settings.overlap_s : settings.fade_s;
    let fadeOut = tail > 0 ? settings.overlap_s : settings.fade_s;
    const { join } = piece;
    if (join.kind === "dissolve" && run.first > 0) fadeIn = Math.max(fadeIn, join.frames / fps);
    else if (join.kind === "black" || join.kind === "white")
      fadeIn = Math.max(fadeIn, join.frames / fps / (run.first === 0 ? 1 : 2));
    if (after?.kind === "dissolve") {
      tail = Math.max(tail, after.frames / fps);
      fadeOut = Math.max(fadeOut, after.frames / fps);
    } else if (after?.kind === "black" || after?.kind === "white")
      fadeOut = Math.max(fadeOut, after.frames / fps / 2);
    const length = lengths.get(piece.asset_id);
    const last = length ? Math.max(Math.floor(length * fps + 1e-6) - 1, 0) : Infinity;
    add(
      {
        source: piece.asset_id,
        at: starts[run.first]! / fps - lead,
        start: Math.min(piece.start, last) / fps - lead * piece.speed,
        seconds: run.frames / fps + lead + tail,
        speed: piece.speed,
        volume: piece.volume,
        fade_in: fadeIn,
        fade_out: fadeOut,
        loop: false,
        duck: false,
        voice: true,
        of: piece.id,
      },
      length,
    );
  }
  for (const sound of edit.sounds) {
    add(
      {
        source: sound.asset_id,
        at: sound.at / fps,
        start: sound.start / fps,
        seconds: sound.frames / fps,
        speed: 1,
        volume: sound.volume,
        fade_in: Math.max(sound.fade_in / fps, settings.fade_s),
        fade_out: Math.max(sound.fade_out / fps, settings.fade_s),
        loop: sound.loop,
        duck: sound.duck,
        voice: false,
        of: sound.id,
      },
      lengths.get(sound.asset_id),
    );
  }
  return found;
}

/** (when, how loud), a straight line between two of them. */
export type Points = [number, number][];

/** How loud what gives way to the voices is, all along the film. */
export function ducking(captions: readonly Caption[], settings: SoundSettings): Points {
  const low = 10 ** (settings.duck_db / 20);
  const ramp = settings.duck_ramp_s;
  const spans: [number, number][] = [];
  for (const c of [...captions].sort((a, b) => a.start_s - b.start_s)) {
    const last = spans.at(-1);
    if (last && c.start_s - last[1] < settings.duck_gap_s + 2 * ramp)
      last[1] = Math.max(last[1], c.end_s);
    else spans.push([c.start_s, c.end_s]);
  }
  return spans.flatMap(([start, end]): Points => [
    [start - ramp, 1],
    [start, low],
    [end, low],
    [end + ramp, 1],
  ]);
}

/** A level at an instant. */
export function levelAt(points: Points, at: number): number {
  const next = points.findIndex(([t]) => t > at);
  if (next === 0 || points.length === 0) return points[0]?.[1] ?? 1;
  if (next < 0) return points.at(-1)![1];
  const [[t0, v0], [t1, v1]] = [points[next - 1]!, points[next]!];
  return v0 + ((v1 - v0) * (at - t0)) / (t1 - t0 || 1);
}

// ---------------------------------------------------------------- what is read
export interface Caption {
  start_s: number;
  end_s: number;
  lines: string[];
  line_id: string;
}

/** What is said in each clip, by file. */
export type Said = ReadonlyMap<string, readonly Chunk[]>;

/** The subtitles: each word at the time its sound is heard. A word cut off is not written, a clip
 * nobody hears says nothing. */
export function captionsOf(
  strips: readonly Strip[],
  said: Said,
  minS: number,
  film: number,
): Caption[] {
  const found: Caption[] = [];
  for (const strip of strips) {
    if (!strip.voice) continue;
    const last = strip.start + strip.seconds * strip.speed;
    const when = (s: number) =>
      strip.at + (Math.min(Math.max(s, strip.start), last) - strip.start) / strip.speed;
    for (const chunk of said.get(strip.source) ?? []) {
      const rows = chunk.rows
        .map((row) =>
          row.filter((w) => {
            const middle = (w.start_s + w.end_s) / 2;
            return middle >= strip.start && middle <= last;
          }),
        )
        .filter((row) => row.length > 0);
      if (rows.length === 0) continue;
      found.push({
        start_s: when(rows[0]![0]!.start_s),
        end_s: when(rows.at(-1)!.at(-1)!.end_s),
        lines: rows.map((row) => row.map((w) => w.text).join(" ")),
        line_id: chunk.line_id,
      });
    }
  }
  found.sort((a, b) => a.start_s - b.start_s);
  return found
    .map((c, n) => {
      const after = found[n + 1]?.start_s ?? Infinity;
      const end = Math.min(Math.max(c.end_s, c.start_s + minS), after, film);
      return { ...c, start_s: round(c.start_s, 3), end_s: round(end, 3) };
    })
    .filter((c) => c.end_s > c.start_s);
}
