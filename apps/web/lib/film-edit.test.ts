import { describe, expect, it } from "vitest";
import type { FilmEdit, Piece, Sound, Title } from "./film";
import { filmFrames, startsOf } from "./film";
import {
  colourPiece,
  duplicatePiece,
  insertPiece,
  moveLaid,
  movePiece,
  nearestCut,
  opened,
  pieceName,
  pieceOf,
  redo,
  removePiece,
  rowsOf,
  sameFilm,
  setFrames,
  setLaidFrames,
  setPiece,
  setSpeed,
  slip,
  snapped,
  soundOf,
  split,
  splitAt,
  step,
  tight,
  timecode,
  titleOf,
  trimLaidStart,
  trimStart,
  undo,
  untilGesture,
} from "./film-edit";
import type { Asset } from "./lab";

const LENGTHS = new Map([["x", 4]]); // 96 images
const base = colourPiece("#000000", 24);
const clip = (id: string, frames: number, more: Partial<Piece> = {}): Piece => ({
  ...base,
  id,
  kind: "clip",
  asset_id: "x",
  frames,
  ...more,
});
const sound = (id: string, kind: Sound["kind"], at: number, frames = 24): Sound => ({
  ...{ ir_version: "1", id, kind, asset_id: "m", label: "", at, start: 10, frames, volume: 1 },
  ...{ fade_in: 0, fade_out: 0, loop: false, duck: false },
});
const title = (id: string, at: number): Title => ({ ...titleOf("Bonjour", at, 24), id });
const film = (pieces: Piece[], more: Partial<FilmEdit> = {}): FilmEdit => ({
  ...{ ir_version: "1", fps: 24, pieces, sounds: [], titles: [], ending: 0, shots: [] },
  ...more,
});
const lengths = (edit: FilmEdit) => edit.pieces.map((p) => `${p.id}:${p.start}+${p.frames}`);
const EDIT = film([clip("a", 48), clip("b", 60, { start: 12 }), clip("c", 24)], {
  sounds: [sound("music", "music", 0, 132), sound("step", "effect", 50)],
  titles: [title("t", 110)],
});

describe("cutting", () => {
  it("cuts the image on screen in two, and nothing moves", () => {
    const cut = split(EDIT, 68, "b2");
    expect(lengths(cut)).toEqual(["a:0+48", "b:12+20", "b2:32+40", "c:0+24"]);
    expect([cut.sounds, cut.titles]).toEqual([EDIT.sounds, EDIT.titles]);
    const slow = split(film([clip("a", 48, { speed: 0.5 })]), 20, "a2");
    expect(lengths(slow)).toEqual(["a:0+20", "a2:10+28"]);
  });

  it("does not leave a piece nobody would see", () => {
    expect(splitAt(EDIT, 49)).toBeNull();
    expect(split(EDIT, 48, "x")).toBe(EDIT);
  });

  it("takes its beginning off, or gives it back as far as the clip goes", () => {
    const shorter = trimStart(EDIT, "b", 10);
    expect(lengths(shorter)).toEqual(["a:0+48", "b:22+50", "c:0+24"]);
    // The noise stays on the same instant of its image, the title moves with its own.
    expect(shorter.sounds.map((s) => s.at)).toEqual([0, 48]);
    expect(shorter.titles[0]!.at).toBe(100);
    expect(lengths(trimStart(EDIT, "b", -40))).toEqual(["a:0+48", "b:0+72", "c:0+24"]);
    expect(lengths(trimStart(EDIT, "c", 90))[2]).toBe("c:21+3");
  });

  it("lasts longer than its clip, but no longer than a film may", () => {
    const longer = setFrames(EDIT, "a", 200, 24 * 60);
    expect(filmFrames(longer)).toBe(284);
    expect(longer.sounds.map((s) => s.at)).toEqual([0, 202]);
    expect(filmFrames(setFrames(EDIT, "a", 9999, 300))).toBe(300);
    expect(setFrames(EDIT, "a", 0, 300).pieces[0]!.frames).toBe(3);
  });

  it("shows another part of the same clip, for as long", () => {
    expect(lengths(slip(EDIT, "b", 20, LENGTHS))[1]).toBe("b:20+60");
    expect(lengths(slip(EDIT, "b", 80, LENGTHS))[1]).toBe("b:36+60");
  });

  it("goes slower or faster over the same images", () => {
    const slow = setSpeed(EDIT, "a", 0.5, LENGTHS);
    expect([slow.pieces[0]!.frames, slow.pieces[0]!.speed]).toEqual([96, 0.5]);
    // What was held past the end of the clip is not slowed down.
    const held = setSpeed(film([clip("a", 200)]), "a", 2, LENGTHS);
    expect(held.pieces[0]!.frames).toBe(48);
  });
});

describe("moving, adding, taking away", () => {
  it("puts a piece elsewhere with what lies on it", () => {
    const moved = movePiece(EDIT, "b", 0);
    expect(moved.pieces.map((p) => p.id)).toEqual(["b", "a", "c"]);
    expect(moved.sounds.map((s) => s.at)).toEqual([0, 2]);
    expect(movePiece(EDIT, "b", 1)).toBe(EDIT);
  });

  it("takes one away: what lay on it waits at the cut; the last one stays", () => {
    const less = removePiece(EDIT, "b");
    expect(startsOf(less.pieces)).toEqual([0, 48]);
    expect(less.sounds.map((s) => s.at)).toEqual([0, 48]);
    expect(less.titles[0]!.at).toBe(50);
    const one = film([clip("a", 48)]);
    expect(removePiece(one, "a")).toBe(one);
  });

  it("adds at the closest cut", () => {
    expect([nearestCut(EDIT, 10), nearestCut(EDIT, 60), nearestCut(EDIT, 131)]).toEqual([0, 1, 3]);
    const more = insertPiece(EDIT, clip("n", 24), 1);
    expect(more.pieces.map((p) => p.id)).toEqual(["a", "n", "b", "c"]);
    expect(more.sounds.map((s) => s.at)).toEqual([0, 74]);
    expect(duplicatePiece(EDIT, "a", "a2").pieces.map((p) => p.id)).toEqual(["a", "a2", "b", "c"]);
  });

  it("makes a piece of a file, whole", () => {
    const asset = { id: "v", mime: "video/mp4", duration_ms: 4000 } as Asset;
    expect(pieceOf(asset, 24)).toMatchObject({ kind: "clip", asset_id: "v", frames: 96 });
    expect(pieceOf({ ...asset, mime: "image/png", duration_ms: null }, 24)).toMatchObject({
      kind: "image",
      frames: 48,
    });
  });
});

describe("sounds and titles", () => {
  it("lays a music under the whole film, a noise where the film is", () => {
    const file = { id: "s", mime: "audio/mpeg", duration_ms: 60_000 } as Asset;
    expect(soundOf(file, "Pluie", EDIT, 40)).toMatchObject({
      ...{ kind: "music", at: 0, frames: 132, duck: true, label: "Pluie" },
    });
    expect(soundOf({ ...file, duration_ms: 500 }, "Pas", EDIT, 40)).toMatchObject({
      ...{ kind: "effect", at: 40, frames: 12, duck: false },
    });
  });

  it("moves and shortens them inside the film", () => {
    expect(moveLaid(EDIT, "sounds", "step", 500).sounds[1]!.at).toBe(131);
    expect(trimLaidStart(EDIT, "sounds", "step", 6).sounds[1]).toMatchObject({
      ...{ at: 56, start: 16, frames: 18 },
    });
    expect(trimLaidStart(EDIT, "sounds", "step", -30).sounds[1]).toMatchObject({
      ...{ at: 40, start: 0, frames: 34 },
    });
    expect(setLaidFrames(EDIT, "titles", "t", 90).titles[0]!.frames).toBe(22);
    expect(setLaidFrames(EDIT, "sounds", "step", 90, 30).sounds[1]!.frames).toBe(30);
  });

  it("gives a row to each that would hide another", () => {
    const items = [sound("a", "effect", 0, 30), sound("b", "effect", 10), sound("c", "effect", 40)];
    expect(rowsOf(items).map((r) => r.map((s) => s.id))).toEqual([["a", "c"], ["b"]]);
  });
});

describe("the hand", () => {
  it("goes back and forth, a gesture being one step", () => {
    let h = opened(EDIT);
    for (const v of [0.8, 0.6, 0.4]) h = step(h, setPiece(h.now, "a", { volume: v }), "volume:a");
    h = step(h, removePiece(h.now, "c"));
    expect(h.past).toHaveLength(2);
    h = undo(h);
    expect(h.now.pieces[0]!.volume).toBe(0.4);
    h = undo(h);
    expect(h.now).toBe(EDIT);
    expect(undo(h)).toBe(h);
    h = redo(redo(h));
    expect(h.now.pieces).toHaveLength(2);
    expect(redo(h)).toBe(h);
    // Another gesture on the same setting later is another step.
    h = undo(h);
    expect(step(h, setPiece(h.now, "a", { volume: 1 }), "volume:a").past).toHaveLength(2);
  });

  it("goes to a mark when it is near one", () => {
    expect(snapped(47, [0, 48, 100], 3)).toBe(48);
    expect(snapped(40, [0, 48, 100], 3)).toBe(40);
  });

  it("says a length and an instant", () => {
    expect(tight(60, 24)).toBe("2,50\u202fs");
    expect(timecode(24 * 67 + 5, 24)).toBe("1:07.05");
  });
});

describe("untilGesture", () => {
  const table = (action_end_s: number | null) =>
    ({
      takes: [{ take_id: "t", action_end_s }],
      settings: { hold_s: 0.25 },
    }) as unknown as Parameters<typeof untilGesture>[1];
  const until = (piece: Piece, end: number | null) =>
    untilGesture({ ...piece, take_id: "t" }, table(end), LENGTHS, 24);

  it("cuts a little after the gesture is over", () => {
    expect(until(clip("a", 48), 2.5)).toBe(66); // 2.75 s
    expect(until(clip("a", 48, { start: 12 }), 2.5)).toBe(54);
    expect(until(clip("a", 48, { speed: 0.5 }), 1)).toBe(60); // twice as long
  });

  it("never goes past the end of the clip", () => {
    expect(until(clip("a", 48), 4)).toBe(96);
  });

  it("has nothing to say without a gesture, or once it is behind", () => {
    expect(until(clip("a", 48), null)).toBeUndefined();
    expect(until(clip("a", 24, { start: 72 }), 2.5)).toBeUndefined();
    expect(untilGesture(clip("a", 48), table(2), LENGTHS, 24)).toBeUndefined();
  });
});

describe("pieceName", () => {
  const shots = [{ id: "s3", key: "ep01.sh03" }] as unknown as Parameters<
    typeof pieceName
  >[1]["shots"];
  const named = (more: Partial<Piece>) => pieceName(clip("a", 48, more), { shots });

  it("says the shot, else what was added, by its first words", () => {
    expect(named({ shot_id: "s3", label: "essai" })).toBe("Plan 3");
    expect(named({ shot_id: null, label: "generique" })).toBe("generique");
    expect(named({ shot_id: null, label: "" })).toBe("Vidéo ajoutée");
    const asked = named({ shot_id: null, label: "Une laverie la nuit, des néons roses, il pleut" });
    expect(asked).toBe("Une laverie la nuit, des néons r…");
  });
});

describe("sameFilm", () => {
  it("compares what is seen and heard, not the names of the parts", () => {
    const named = EDIT.pieces.map((p) => ({ ...p, id: `${p.id}x`, follow: !p.follow }));
    expect(sameFilm(EDIT, { ...EDIT, pieces: named, shots: ["one"] })).toBe(true);
    expect(sameFilm(EDIT, { ...EDIT, ending: 12 })).toBe(false);
    expect(sameFilm(EDIT, movePiece(EDIT, "c", 0))).toBe(false);
    expect(sameFilm(EDIT, setFrames(EDIT, "a", 30, 96))).toBe(false);
  });
});
