/**
 * The montage on the table (TM-03): every change of a person, with the way back, saved as it is
 * made, and what the studio changes meanwhile (a shot filmed again elsewhere).
 */
import { type StoreApi, createStore } from "zustand";
import { Autosave } from "./autosave";
import { type FilmEdit, type FilmTable, whole } from "./film";
import { type History, opened, sameFilm, step } from "./film-edit";
import type { Asset } from "./lab";

/** Keeps `edit`, or throws the draft away when null; the new revision. */
type Send = (edit: FilmEdit | null, revision: number) => Promise<number>;

export class FilmDraft {
  readonly state: StoreApi<{
    history: History;
    /** The montage the episode has now. */
    film: FilmEdit;
    /** Every file met: going back may need one the montage no longer has. */
    media: Asset[];
  }>;
  readonly saver: Autosave<FilmEdit>;

  constructor(table: FilmTable, send: Send, delay?: number) {
    this.state = createStore(() => ({
      history: opened(whole(table.edit)),
      film: whole(table.film),
      media: table.media,
    }));
    this.saver = new Autosave<FilmEdit>(
      // The film of the episode again: there is nothing left to keep.
      (edit, revision) => {
        const kept = sameFilm(edit, this.state.getState().film) ? null : edit;
        return kept || revision ? send(kept, revision) : Promise.resolve(0);
      },
      table.revision,
      delay,
    );
  }

  change(next: (history: History) => History): void {
    const { history } = this.state.getState();
    const after = next(history);
    if (after === history) return;
    this.state.setState({ history: after });
    if (after.now !== history.now) this.saver.push(after.now);
  }

  meet(more: readonly Asset[]): void {
    const { media } = this.state.getState();
    const others = more.filter((a) => !media.some((b) => b.id === a.id));
    if (others.length) this.state.setState({ media: [...media, ...others] });
  }

  /** What the server says now: its montage takes the place of an older copy of the same one. */
  read(table: FilmTable): void {
    this.meet(table.media);
    this.state.setState({ film: whole(table.film) });
    const { history } = this.state.getState();
    const theirs = whole(table.edit);
    const saved = this.saver.state.getState().status === "saved";
    if (saved && table.revision === this.saver.revision && !sameFilm(theirs, history.now))
      this.state.setState({ history: step(history, theirs) });
  }

  /** Starts again from what the server has. */
  restart(table: FilmTable): void {
    this.saver.restart(table.revision);
    this.meet(table.media);
    this.state.setState({ history: opened(whole(table.edit)), film: whole(table.film) });
  }

  /** What was saved is the film of the episode now; what was made meanwhile is a new draft. */
  used(table: FilmTable): void {
    this.saver.restart(table.revision);
    this.meet(table.media);
    this.state.setState({ film: whole(table.film) });
    const { now } = this.state.getState().history;
    if (!sameFilm(now, whole(table.film))) this.saver.push(now);
  }
}
