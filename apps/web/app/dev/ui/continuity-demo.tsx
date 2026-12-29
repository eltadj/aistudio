"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BoardCheck } from "@/components/production/board-check";
import { ContinuityNotes } from "@/components/production/continuity-notes";
import {
  ContinuityPanel,
  SheetView,
  ShotContinuity,
} from "@/components/production/continuity-sheet";
import { FilmCheck } from "@/components/production/film-check";
import { Button } from "@/components/ui/button";
import type { Continuity, ContinuityNote, ContinuitySheet } from "@/lib/continuity";
import { isShot } from "@/lib/episode";
import { DRAWN, EPISODE, MONTAGE } from "./production-demo";

const noop = () => {};
const CLIENT = new QueryClient();
const ref = (entity_id: string) => ({ ir_version: "1" as const, entity_id, slug: entity_id });

const SHEET: ContinuitySheet = {
  ir_version: "1",
  looks: [
    {
      ir_version: "1",
      look_id: "mira-work",
      entity: ref("mira"),
      name: "Mira, au travail",
      outfit: null,
      pictured: true,
      clothes: "robe bleue à col blanc, ceinture en tissu nouée à gauche",
      shoes: "baskets blanches",
      hair: "chignon bas, raie à gauche",
      jewellery: "aucun bijou",
    },
    {
      ir_version: "1",
      look_id: "mira-night",
      entity: ref("mira"),
      name: "Mira, en chemise de nuit",
      outfit: null,
      pictured: false,
      clothes: "chemise de nuit blanche à manches longues",
      shoes: "pieds nus",
      hair: "cheveux lâchés",
      jewellery: "aucun bijou",
    },
  ],
  rooms: [
    {
      ir_version: "1",
      place: ref("laverie"),
      layout:
        "Vu de la porte : les machines sur le mur du fond, le comptoir à droite, la fenêtre à gauche.",
    },
  ],
  shots: [
    {
      ir_version: "1",
      shot_id: "ep14.sh01",
      looks: ["mira-work"],
      hands: [
        { ir_version: "1", entity: ref("mira"), opens: "une lettre dans la main gauche", ends: "" },
      ],
      things: "la lettre, encore pliée ; le hublot ouvert",
      light: "nuit, tubes au plafond, lumière froide",
      behind: "les machines, le comptoir au bord droit de l’image",
      action: "elle déplie la lettre des deux mains, lit, lève les yeux",
      change: "none",
      why: "",
    },
  ],
};
const note = (
  n: Partial<ContinuityNote["note"]> & { note_id: string; said: string },
  over: Partial<ContinuityNote> = {},
): ContinuityNote => ({
  note: {
    ir_version: "1",
    topic: "clothes",
    verdict: "contradiction",
    severity: "high",
    shots: ["ep14.sh02"],
    fix: "",
    entity: null,
    look_id: null,
    at_s: null,
    redo: null,
    ...n,
  },
  source: "sheet",
  blocking: false,
  intended: false,
  ...over,
});
const NOTES: ContinuityNote[] = [
  note(
    {
      note_id: "outfit.mira-night",
      said: "Aucune image validée ne montre Mira en chemise de nuit : chaque plan l’inventerait.",
      entity: ref("mira"),
      look_id: "mira-night",
    },
    { blocking: true },
  ),
  note(
    {
      note_id: "n1",
      topic: "action",
      shots: ["ep14.sh04", "ep14.sh09"],
      said: "Mira ouvre le même hublot deux fois : au plan 9 il est déjà ouvert.",
    },
    { blocking: true },
  ),
  note({
    note_id: "n2",
    topic: "rhythm",
    severity: "medium",
    shots: ["ep14.sh01", "ep14.sh02", "ep14.sh03", "ep14.sh04", "ep14.sh05"],
    said: "La caméra avance dans 5 plans sur 6.",
  }),
  note({
    note_id: "n3",
    topic: "hands",
    verdict: "uncertain",
    shots: ["ep14.sh03"],
    said: "On ne voit pas si la lettre est encore dans sa main.",
  }),
  note(
    {
      note_id: "n4",
      topic: "room",
      shots: ["ep14.sh05", "ep14.sh06"],
      said: "Le comptoir est passé de droite à gauche.",
    },
    { intended: true },
  ),
];
const PEOPLE: Continuity["people"] = [
  {
    entity_id: "mira",
    slug: "mira",
    name: "Mira",
    outfits: [{ slug: "mira-party", name: "Robe de fête" }],
  },
];
const base: Continuity = {
  wanted: true,
  writing: false,
  sheet: SHEET,
  people: PEOPLE,
  notes: NOTES,
  waits: true,
  board: "none",
  film: "none",
  viewer: "",
};

const SEEN: ContinuityNote[] = [
  note(
    {
      note_id: "b1",
      topic: "shoes",
      shots: ["ep14.sh01", "ep14.sh02"],
      redo: "ep14.sh02",
      said: "Mira est pieds nus au plan 1 et porte des talons au plan 2, sans les avoir mis.",
      fix: "Montrer ses pieds nus.",
    },
    { source: "board", blocking: true },
  ),
  note(
    {
      note_id: "b2",
      topic: "room",
      shots: ["ep14.sh01", "ep14.sh03"],
      severity: "medium",
      said: "Le comptoir passe de droite à gauche alors que la caméra n’a pas traversé la pièce.",
    },
    { source: "board" },
  ),
];

const WATCHED: ContinuityNote[] = [
  note(
    {
      note_id: "f1",
      topic: "room",
      shots: ["ep14.sh01", "ep14.sh03"],
      redo: "ep14.sh03",
      at_s: 10.2,
      said: "Le comptoir est à gauche au plan 3 ; il était à droite au plan 1, vu du même côté.",
      fix: "Montrer le comptoir à droite.",
    },
    { source: "film", blocking: true },
  ),
  note(
    {
      note_id: "f2",
      topic: "sound",
      severity: "medium",
      shots: [],
      at_s: 6,
      said: "Un tiers du film est presque silencieux : ni ambiance, ni bruits.",
    },
    { source: "film" },
  ),
];

/** The continuity of an episode: being written, missing, written, and what does not follow. */
export function ContinuityDemo() {
  const panel = (continuity: Continuity) => (
    <ContinuityPanel
      episode={EPISODE}
      continuity={continuity}
      shots={[]}
      universeSlug="moon"
      readOnly={false}
      onShot={noop}
    />
  );
  const compared = (board: Continuity["board"], notes: ContinuityNote[] = []) => (
    <BoardCheck
      episode={{
        ...EPISODE,
        status: "animatic_review",
        waits: board === "due" ? "board_check" : "animatic_gate",
      }}
      continuity={{ ...base, board, notes }}
      shots={DRAWN}
      universeSlug="moon"
      readOnly={false}
      onShot={noop}
    />
  );
  const watched = (
    film: Continuity["film"],
    waits: typeof EPISODE.waits = "final_gate",
    more: Partial<Continuity> = {},
    status: typeof EPISODE.status = "final_review",
  ) => (
    <FilmCheck
      episode={{ ...EPISODE, status, waits }}
      continuity={{ ...base, notes: [], film, ...more }}
      cuts={MONTAGE.cuts.filter(isShot)}
      onShow={noop}
    />
  );
  return (
    <QueryClientProvider client={CLIENT}>
      <div className="flex flex-col gap-5">
        {panel({ ...base, sheet: null, notes: [], writing: true, waits: false })}
        {panel({ ...base, sheet: null, notes: [] })}
        {compared("running")}
        {compared("due")}
        {compared("done")}
        {compared("done", SEEN)}
        {watched("running", null)}
        {watched("due", "film_check")}
        {watched("due")}
        {watched("done", "final_gate", {
          viewer: "Mira reçoit une lettre qu’elle n’attendait pas. On ne sait pas qui l’a écrite.",
        })}
        {watched("done", "film_notes", { notes: WATCHED })}
        {watched("due", null, {}, "published")}
        {watched("done", null, { notes: WATCHED }, "published")}
        <ContinuityNotes
          notes={NOTES}
          label="Remarques de continuité"
          universeSlug="moon"
          onShot={noop}
          onAnswer={noop}
          repair={() => (
            <Button variant="ghost" size="sm">
              Corriger le découpage
            </Button>
          )}
        />
        <SheetView
          sheet={SHEET}
          people={PEOPLE}
          places={{ laverie: "La laverie" }}
          open
          readOnly={false}
          onChange={noop}
        />
        <div className="max-w-md rounded-card bg-panel p-5">
          <ShotContinuity shotKey="ep14.sh01" continuity={base} readOnly={false} onChange={noop} />
        </div>
      </div>
    </QueryClientProvider>
  );
}
