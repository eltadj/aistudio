"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState } from "react";
import { Saved } from "@/components/cutting/cutting-table";
import { CuttingDesk } from "@/components/cutting/desk";
import { Shelf } from "@/components/cutting/shelf";
import type { Autosave } from "@/lib/autosave";
import type { FilmEdit, FilmTable, Piece } from "@/lib/film";
import { type History, colourPiece, opened, titleOf } from "@/lib/film-edit";
import { createStore } from "zustand";
import { asset } from "./lab-demo";
import { DRAWN, srcOf } from "./production-demo";

const CLIENT = new QueryClient();
const noop = () => {};
const AT = "2026-12-23T10:00:00Z";
const FPS = 24;
const plain = colourPiece("#000000", FPS);
const shown = (n: number, frames: number, over: Partial<Piece> = {}): Piece => ({
  ...plain,
  id: `p${n}`,
  kind: "image",
  asset_id: `still-${n - 1}`,
  shot_id: `shot-${n}`,
  frames,
  ...over,
});
const EDIT: FilmEdit = {
  ir_version: "1",
  fps: FPS,
  pieces: [
    shown(1, 84),
    shown(2, 60, { grade: { ...plain.grade, exposure: 0.2 } }),
    { ...plain, id: "card", colour: "#101820", frames: 24 },
    shown(3, 96, { join: { ir_version: "1", kind: "dissolve", frames: 12 } }),
  ],
  sounds: [],
  titles: [{ ...titleOf("Le lendemain", 144, FPS), id: "t1", frames: 24, fade: 0 }],
  ending: 12,
  shots: ["shot-1", "shot-2", "shot-3"],
};
const CAPTIONS: FilmTable["settings"]["captions"] = {
  ...{ font: "Inter", size: 0.05, edge: 0.005, max_lines: 2, max_chars: 28, min_s: 0.7 },
  vertical: { left: 0.07, right: 0.14, bottom: 0.21 },
  other: { left: 0.1, right: 0.1, bottom: 0.08 },
};
const TABLE: FilmTable = {
  status: "final_review",
  editable: true,
  aspect: "9:16",
  edit: EDIT,
  automatic: EDIT,
  film: EDIT,
  revision: 3,
  changed: true,
  in_use: 2,
  versions: [
    { number: 2, by: "creator", at: AT, seconds: 14.5 },
    { number: 1, by: "creator", at: AT, seconds: 16 },
  ],
  takes: [1, 2, 3].map((n) => ({
    take_id: `take-${n}`,
    unit_id: `unit-${n}`,
    unit_key: `ep14.u${n}`,
    number: n === 2 ? 3 : 1,
    kept: true,
    asset: {
      ...asset(`still-${n - 1}`, 720, 1280),
      duration_ms: 6000,
      thumbnail_asset_id: `still-${n - 1}`,
    },
    shot_ids: [`shot-${n}`],
    said: [],
    action_end_s: n === 1 ? 3.1 : null,
  })),
  media: [],
  shots: DRAWN.slice(0, 3).map((s, i) => ({
    unit_key: `ep14.u${i + 1}`,
    id: `shot-${i + 1}`,
    key: `ep14.sh0${i + 1}`,
    place_id: "place-1",
    description: s.shot.description,
    seconds: [6, 4, 5][i]!,
  })),
  settings: {
    ...{ max_s: 300, hold_s: 0.2, fade_s: 0.01, overlap_s: 0.25, duck_db: -12, duck_ramp_s: 0.3 },
    ...{ duck_gap_s: 0.6, frame_gap: 0.06 },
    match: { strength: 0.6, exposure: 0.6, contrast: 0.4, saturation: 0.5, warmth: 0.8, tint: 0.6 },
    captions: CAPTIONS,
  },
};
const saver = (status: string, problem: string | null = null) =>
  ({ state: createStore(() => ({ status, problem })) }) as unknown as Autosave<FilmEdit>;
const SAVERS = [
  saver("saved"),
  saver("saving"),
  saver("failed", "le studio ne répond pas"),
  saver("stale", "Ce montage a changé dans un autre onglet"),
];

/** S14, the editing table: a shot, a card and a title, and what the saving says. */
export function CuttingTableDemo() {
  const [history, setHistory] = useState<History>(() => opened(EDIT));
  return (
    <QueryClientProvider client={CLIENT}>
      <div className="flex flex-col gap-4">
        <div className="flex flex-wrap items-center gap-6">
          {SAVERS.map((s, i) => (
            <Saved key={i} saver={s} onReload={noop} />
          ))}
        </div>
        <div className="flex h-[44rem]">
          <CuttingDesk
            episodeId="ep-demo"
            table={TABLE}
            history={history}
            setHistory={setHistory}
            srcOf={srcOf}
            shelf={
              <Shelf universeId="u" brought={[]} importing={false} problem={null} onImport={noop} />
            }
          />
        </div>
      </div>
    </QueryClientProvider>
  );
}
