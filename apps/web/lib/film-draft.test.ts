import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { FilmEdit, FilmTable } from "./film";
import { FilmDraft } from "./film-draft";
import { colourPiece, removePiece, setFrames, step, undo } from "./film-edit";
import type { Asset } from "./lab";

const base = colourPiece("#000000", 24);
const EDIT: FilmEdit = {
  ...{ ir_version: "1", fps: 24, sounds: [], titles: [], ending: 0, shots: [] },
  pieces: ["a", "b"].map((id) => ({ ...base, id, frames: 24 })),
};
const table = (over: Partial<FilmTable> = {}) =>
  ({ edit: EDIT, film: EDIT, media: [], revision: 0, ...over }) as unknown as FilmTable;
const SHORT = setFrames(EDIT, "a", 12, 48);

describe("FilmDraft", () => {
  beforeEach(() => void vi.useFakeTimers());
  afterEach(() => void vi.useRealTimers());

  const made = (over: Partial<FilmTable> = {}) => {
    const sent: (number | null)[] = [];
    const draft = new FilmDraft(
      table(over),
      async (edit, revision) => {
        sent.push(edit ? edit.pieces[0]!.frames : null);
        return edit ? revision + 1 : 0;
      },
      10,
    );
    return { draft, sent };
  };

  it("saves what a person does, and nothing once it is the film again", async () => {
    const { draft, sent } = made();
    draft.change((h) => step(h, SHORT));
    await vi.runAllTimersAsync();
    expect([sent, draft.saver.revision]).toEqual([[12], 1]);
    draft.change(undo);
    await vi.runAllTimersAsync();
    expect([sent, draft.saver.revision]).toEqual([[12, null], 0]);
    // Nothing was kept, nothing to throw away.
    draft.change((h) => step(h, SHORT));
    draft.change(undo);
    await vi.runAllTimersAsync();
    expect(sent).toEqual([12, null]);
  });

  it("takes what the studio changed, unless the person has the last word", async () => {
    const { draft } = made();
    const theirs = setFrames(EDIT, "b", 30, 48);
    draft.read(table({ edit: theirs, film: theirs }));
    expect(draft.state.getState().history.now).toEqual(theirs);
    draft.change((h) => step(h, SHORT));
    draft.read(table({ edit: EDIT }));
    expect(draft.state.getState().history.now).toBe(SHORT);
    await vi.runAllTimersAsync();
    // An older copy read again after a save.
    draft.read(table({ edit: EDIT }));
    expect(draft.state.getState().history.now).toBe(SHORT);
  });

  it("keeps what is made while the film is put in use", async () => {
    const { draft, sent } = made();
    draft.change((h) => step(h, SHORT));
    await draft.saver.flush();
    draft.change((h) => step(h, setFrames(SHORT, "a", 20, 48)));
    draft.used(table({ edit: SHORT, film: SHORT }));
    await vi.runAllTimersAsync();
    expect([sent, draft.saver.revision]).toEqual([[12, 20], 1]);
  });

  it("keeps every file it met, and starts again from the server's copy", () => {
    const { draft } = made();
    const file = (id: string) => ({ id }) as Asset;
    draft.meet([file("x")]);
    draft.read(table({ media: [file("x"), file("y")] }));
    expect(draft.state.getState().media.map((a) => a.id)).toEqual(["x", "y"]);
    draft.change((h) => step(h, removePiece(EDIT, "a")));
    draft.restart(table({ edit: SHORT, revision: 7 }));
    expect(draft.saver.revision).toBe(7);
    expect(draft.state.getState().history).toMatchObject({ past: [], now: SHORT });
  });
});
