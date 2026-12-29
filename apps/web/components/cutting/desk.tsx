"use client";

import { Copy, Magnet, Redo2, Scissors, Trash2, Undo2 } from "lucide-react";
import { type ReactNode, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useStore } from "zustand";
import { Button } from "@/components/ui/button";
import { type FilmTable, type Said, filmFrames, startsOf } from "@/lib/film";
import { FilmDrawings } from "@/lib/film-drawings";
import {
  type History,
  colourPiece,
  duplicatePiece,
  insertPiece,
  nearestCut,
  newId,
  pieceOf,
  redo,
  removeLaid,
  removePiece,
  setFrames,
  soundOf,
  split,
  splitAt,
  step,
  takePiece,
  titleOf,
  trimStart,
  undo,
} from "@/lib/film-edit";
import { FilmFiles, FilmPlayer } from "@/lib/film-player";
import { isModShortcut, isTypingTarget } from "@/lib/shortcuts";
import { toast } from "@/lib/toast";
import { type Carried, type Desk, DeskProvider, type Picked, useDesk } from "./desk-context";
import { FilmScreenView, Transport, cutFrom } from "./film-view";
import { Inspector } from "./inspector";
import { Timeline } from "./timeline";

/** The film is over this instant: the piece there can be cut. */
function CutHere({ onCut }: { onCut: () => void }) {
  const desk = useDesk();
  const frame = useStore(desk.player.state, (s) => s.frame);
  return (
    <Button
      variant="outline"
      size="sm"
      data-testid="cut-here"
      disabled={!desk.editable || !splitAt(desk.edit, frame)}
      onClick={onCut}
      title="Coupe l’image affichée en deux (S)"
    >
      <Scissors aria-hidden="true" />
      Couper ici
    </Button>
  );
}

/**
 * The editing table (S14, ADR 0026): what can be added, the film as it is now, what is picked,
 * and the timeline under them. It keeps nothing by itself: `history` is its owner's.
 */
export function CuttingDesk({
  episodeId,
  table,
  history,
  setHistory,
  shelf,
  srcOf,
}: {
  episodeId: string;
  table: FilmTable;
  history: History;
  setHistory: (next: (h: History) => History) => void;
  shelf: ReactNode;
  srcOf: (assetId: string) => string;
}) {
  const edit = history.now;
  const { editable, settings } = table;
  const [picked, pick] = useState<Picked | null>(null);
  const [magnet, setMagnet] = useState(true);
  const [captions, setCaptions] = useState(true);
  const root = useRef<HTMLDivElement>(null);
  const held = useRef<Carried | null>(null);
  const carry = useCallback((what: Carried | null) => void (held.current = what), []);
  const carried = useCallback(() => held.current, []);
  const [{ player, drawings }] = useState(() => {
    const files = new FilmFiles(srcOf);
    return { player: new FilmPlayer(files, table.settings), drawings: new FilmDrawings(files) };
  });
  useEffect(() => () => player.pause(), [player]);

  const assets = useMemo(
    () => new Map([...table.takes.map((t) => t.asset), ...table.media].map((a) => [a.id, a])),
    [table],
  );
  const lengths = useMemo(
    () =>
      new Map(
        [...assets.values()].flatMap((a) =>
          a.duration_ms ? [[a.id, a.duration_ms / 1000] as const] : [],
        ),
      ),
    [assets],
  );
  const said: Said = useMemo(() => new Map(table.takes.map((t) => [t.asset.id, t.said])), [table]);
  const used = edit.pieces.map((p) => p.asset_id).join() + edit.sounds.map((s) => s.asset_id);
  useEffect(() => player.show(edit, lengths, said), [player, edit, lengths, said]);
  useEffect(() => void player.load(), [player, used]);

  const change = useCallback<Desk["change"]>(
    (next, gesture) => {
      if (!editable) return;
      if (filmFrames(next) > settings.max_s * next.fps) {
        toast(`Un film dure au plus ${settings.max_s / 60} minutes.`, "info");
        return;
      }
      setHistory((h) => step(h, next, gesture ?? null));
    },
    [editable, settings, setHistory],
  );
  const adjust = useCallback<Desk["adjust"]>(
    (next, gesture) => editable && setHistory((h) => step(h, next(h.now), gesture ?? null)),
    [editable, setHistory],
  );
  const settle = useCallback(() => setHistory((h) => ({ ...h, gesture: null })), [setHistory]);
  const add = useCallback<Desk["add"]>(
    (what, frame) => {
      const at = frame ?? player.state.getState().frame;
      if (what.kind === "title") {
        const title = {
          ...titleOf("Votre titre", Math.min(at, filmFrames(edit) - 1), edit.fps),
          look: what.band ? ("band" as const) : ("plain" as const),
        };
        change({ ...edit, titles: [...edit.titles, title] });
        pick({ list: "titles", id: title.id });
        player.seek(title.at + title.fade);
        return;
      }
      if (what.kind === "file" && what.asset.kind === "audio") {
        const sound = soundOf(what.asset, what.label, edit, at);
        change({ ...edit, sounds: [...edit.sounds, sound] });
        pick({ list: "sounds", id: sound.id });
        return;
      }
      const piece =
        what.kind === "take"
          ? takePiece(
              what.take,
              table.shots.find((s) => s.id === what.take.shot_ids[0]),
              edit.fps,
            )
          : what.kind === "colour"
            ? colourPiece(what.colour, edit.fps)
            : pieceOf(what.asset, edit.fps, { label: what.label.slice(0, 200) });
      const index = nearestCut(edit, at);
      const next = insertPiece(edit, piece, index);
      change(next);
      pick({ list: "pieces", id: piece.id });
      player.seek(startsOf(next.pieces)[index]!);
    },
    [edit, change, player, table],
  );

  const cut = useCallback(() => {
    const id = newId("p");
    const next = split(edit, player.state.getState().frame, id);
    if (next === edit) return;
    change(next);
    pick({ list: "pieces", id });
  }, [edit, change, player]);
  const remove = useCallback(() => {
    if (!picked) return;
    if (picked.list === "pieces") change(removePiece(edit, picked.id));
    else change(removeLaid(edit, picked.list, picked.id));
    pick(null);
  }, [edit, change, picked]);
  const twice = useCallback(() => {
    if (picked?.list !== "pieces") return;
    const id = newId("p");
    change(duplicatePiece(edit, picked.id, id));
    pick({ list: "pieces", id });
  }, [edit, change, picked]);
  /** The image shown becomes the first, or the last, of its piece. */
  const edgeHere = useCallback(
    (side: "start" | "end") => {
      const { frame } = player.state.getState();
      const starts = startsOf(edit.pieces);
      const n = starts.findLastIndex((s) => s <= frame);
      const piece = edit.pieces[n];
      if (!piece) return;
      const into = frame - starts[n]!;
      if (side === "start") {
        change(trimStart(edit, piece.id, into));
        player.seek(starts[n]!);
      } else change(setFrames(edit, piece.id, into + 1, Infinity));
      pick({ list: "pieces", id: piece.id });
    },
    [edit, change, player],
  );
  const back = useCallback(() => setHistory(undo), [setHistory]);
  const forth = useCallback(() => setHistory(redo), [setHistory]);

  useEffect(() => {
    const keys = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      const slider = target instanceof HTMLInputElement && target.type === "range";
      if (e.defaultPrevented || (isTypingTarget(target) && !slider)) return;
      // A button of the page, outside the table, keeps its own keys.
      if (target !== document.body && !root.current?.contains(target)) return;
      if (isModShortcut(e, "z")) back();
      else if ((e.metaKey || e.ctrlKey) && e.shiftKey && e.key.toLowerCase() === "z") forth();
      else if (isModShortcut(e, "y")) forth();
      else if (e.metaKey || e.ctrlKey || e.altKey) return;
      else {
        const { frame } = player.state.getState();
        const by = e.shiftKey ? 10 : 1;
        const acts: Record<string, () => void> = {
          " ": () => player.toggle(),
          s: cut,
          delete: remove,
          backspace: remove,
          d: twice,
          i: () => edgeHere("start"),
          o: () => edgeHere("end"),
          r: () => document.querySelector<HTMLElement>("[data-testid=see-cut]")?.click(),
          escape: () => pick(null),
          ...(slider
            ? {}
            : {
                arrowleft: () => {
                  player.pause();
                  player.seek(frame - by);
                },
                arrowright: () => {
                  player.pause();
                  player.seek(frame + by);
                },
                arrowup: () => player.seek(cutFrom(edit, frame, -1)),
                arrowdown: () => player.seek(cutFrom(edit, frame, 1)),
              }),
        };
        const act = acts[e.key.toLowerCase()];
        // A menu or a dialog keeps its keys, a row of choices its arrows. Space is the film's.
        const row = e.key.startsWith("Arrow") ? ",[role=tablist],[role=radiogroup]" : "";
        if (!act || target?.closest(`[role=menu],[role=dialog]${row}`)) return;
        act();
      }
      e.preventDefault();
    };
    window.addEventListener("keydown", keys);
    return () => window.removeEventListener("keydown", keys);
  }, [player, edit, back, forth, cut, remove, twice, edgeHere]);

  const desk: Desk = {
    ...{ episodeId, table, edit, editable, lengths, said, assets, picked, pick, change, settle },
    ...{ adjust, add, carry, carried, magnet, player, drawings, srcOf },
  };
  return (
    <DeskProvider value={desk}>
      <div
        ref={root}
        data-testid="cutting-desk"
        className="grid min-h-0 flex-1 grid-rows-[minmax(14rem,1fr)_minmax(13rem,36%)] gap-3"
      >
        <div className="grid min-h-0 grid-cols-[minmax(11rem,16rem)_minmax(0,1fr)_minmax(13rem,18rem)] gap-3">
          <aside aria-label="À ajouter" className="flex min-h-0 flex-col rounded-card bg-panel p-3">
            {shelf}
          </aside>
          <div className="flex min-h-0 min-w-0 flex-col items-center gap-2">
            <div className="flex min-h-0 w-full flex-1 justify-center">
              <FilmScreenView captions={captions} />
            </div>
            <Transport captions={captions} onCaptions={setCaptions} />
          </div>
          <aside
            aria-label="Réglages"
            className="min-h-0 overflow-y-auto rounded-card bg-panel p-3"
          >
            <Inspector />
          </aside>
        </div>
        <Timeline
          tools={
            <>
              <CutHere onCut={cut} />
              <Button
                variant="outline"
                size="sm"
                disabled={
                  !editable || !picked || (picked.list === "pieces" && edit.pieces.length < 2)
                }
                onClick={remove}
                title="Retire du film ce qui est choisi (Suppr)"
                data-testid="remove-picked"
              >
                <Trash2 aria-hidden="true" />
                Retirer
              </Button>
              <Button
                variant="outline"
                size="sm"
                disabled={!editable || picked?.list !== "pieces"}
                onClick={twice}
                title="Le même morceau une deuxième fois (D)"
              >
                <Copy aria-hidden="true" />
                Dupliquer
              </Button>
              <span className="w-2" />
              <Button
                variant="ghost"
                size="icon"
                disabled={history.past.length === 0}
                onClick={back}
                title="Revenir en arrière (Ctrl Z)"
                data-testid="undo"
              >
                <Undo2 aria-hidden="true" />
                <span className="sr-only">Revenir en arrière</span>
              </Button>
              <Button
                variant="ghost"
                size="icon"
                disabled={history.future.length === 0}
                onClick={forth}
                title="Refaire (Ctrl Maj Z)"
                data-testid="redo"
              >
                <Redo2 aria-hidden="true" />
                <span className="sr-only">Refaire</span>
              </Button>
              <Button
                variant="ghost"
                size="icon"
                aria-pressed={magnet}
                onClick={() => setMagnet(!magnet)}
                title={magnet ? "Aimant : les bords vont aux coupes" : "Aimant arrêté"}
              >
                <Magnet aria-hidden="true" className={magnet ? "text-ink" : "opacity-40"} />
                <span className="sr-only">Aimant</span>
              </Button>
            </>
          }
        />
      </div>
    </DeskProvider>
  );
}
