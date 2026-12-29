"use client";

import { createContext, useContext } from "react";
import type { FilmDrawings } from "@/lib/film-drawings";
import type { FilmPlayer } from "@/lib/film-player";
import type { EditTake, FilmEdit, FilmTable, Lengths, Said } from "@/lib/film";
import type { Asset } from "@/lib/lab";

/** What is picked on the table: a piece of the image, a sound or a title. */
export interface Picked {
  list: "pieces" | "sounds" | "titles";
  id: string;
}

/** What is carried from the shelf to the timeline. */
export type Carried =
  | { kind: "take"; take: EditTake }
  | { kind: "file"; asset: Asset; label: string }
  | { kind: "colour"; colour: string }
  | { kind: "title"; band: boolean };

/** What every part of the editing table works on. */
export interface Desk {
  episodeId: string;
  table: FilmTable;
  edit: FilmEdit;
  editable: boolean;
  lengths: Lengths;
  said: Said;
  /** The files it knows: the takes, what the montage uses, what was just brought. */
  assets: ReadonlyMap<string, Asset>;
  picked: Picked | null;
  pick: (picked: Picked | null) => void;
  /** Another montage; `gesture`: what one movement of the hand changes is one step back. */
  change: (next: FilmEdit, gesture?: string) => void;
  /** The same, on the montage as it is when this ends: what takes a moment to work out. */
  adjust: (next: (edit: FilmEdit) => FilmEdit, gesture?: string) => void;
  /** The movement is over. */
  settle: () => void;
  /** Adds something at `frame`, else where the film is. */
  add: (what: Carried, frame?: number) => void;
  /** What the hand carries now, for the timeline to know what falls on it. */
  carry: (what: Carried | null) => void;
  carried: () => Carried | null;
  /** Edges go to the nearest mark. */
  magnet: boolean;
  player: FilmPlayer;
  drawings: FilmDrawings;
  srcOf: (assetId: string) => string;
}

const DeskContext = createContext<Desk | null>(null);
export const DeskProvider = DeskContext.Provider;

export function useDesk(): Desk {
  const desk = useContext(DeskContext);
  if (!desk) throw new Error("useDesk outside the editing table");
  return desk;
}

/** Follows the pointer until it is released; `move` gets how far it went, in pixels. */
export function follow(
  start: { clientX: number; clientY: number },
  move: (dx: number, dy: number, at: PointerEvent) => void,
  end: (at: PointerEvent) => void,
): void {
  const moved = (e: PointerEvent) => move(e.clientX - start.clientX, e.clientY - start.clientY, e);
  const over = (e: PointerEvent) => {
    window.removeEventListener("pointermove", moved);
    window.removeEventListener("pointerup", over);
    window.removeEventListener("pointercancel", over);
    end(e);
  };
  window.addEventListener("pointermove", moved);
  window.addEventListener("pointerup", over);
  window.addEventListener("pointercancel", over);
}
