"use client";
/**
 * The showrunner's cards in /dev/ui (M5-06): a script against the one on screen (words and
 * canon), a first script, one already taken and one the script has overtaken; a contradiction
 * and its ways out; a shot to draw again, then launched. Frozen data.
 */
import type { ReactNode } from "react";
import { ConflictCardView, RedoCardBody, ScriptCardBody } from "@/components/claude/episode-cards";
import type { RedoCard, ScriptCard } from "@/lib/chat";
import { NAMES, STORY } from "./production-demo";

const noop = () => {};
const PRICE = {
  estimated_usd: 0.08,
  max_usd: 0.24,
  caps: [],
  blocking: null,
  requires_confirmation: false,
  confirm_above_usd: 5,
} as unknown as NonNullable<ScriptCard["estimate"]>;

const [SCENE] = STORY.scenes;
const [BEAT] = SCENE!.beats;
const [LINE] = BEAT!.dialogue;
const REWRITTEN: ScriptCard["story"] = {
  ...STORY,
  title: "La lettre qui rit",
  scenes: [
    {
      ...SCENE!,
      beats: [
        { ...BEAT!, dialogue: [{ ...LINE!, text: "Gus, cette lettre glousse." }] },
        {
          ...BEAT!,
          beat_id: "ep14.s1.b2",
          summary: "Gus recule. La lettre éclate de rire.",
          dialogue: [],
        },
      ],
    },
  ],
};

const FACT = {
  type: "FactDeclared",
  fact_id: "f",
  statement: "Une lettre était cachée.",
  truth: true,
};
const CHANGES = [
  { sign: "added", event: { ...FACT, fact_id: "g", statement: "La lettre sait rire." } },
  { sign: "removed", event: { type: "KnowledgeGained", character_id: "gus", fact_id: "g" } },
  { sign: "kept", event: FACT },
] as unknown as ScriptCard["changes"];

const script = (over: Partial<ScriptCard> = {}): ScriptCard => ({
  kind: "script",
  story: REWRITTEN as ScriptCard["story"],
  before: STORY as ScriptCard["before"],
  findings: [],
  decision: null,
  decided_at: null,
  decided_by: "",
  changes: CHANGES,
  stale: false,
  estimate: PRICE,
  ...over,
});

const redo = (over: Partial<RedoCard> = {}): RedoCard => ({
  kind: "redo",
  step: "storyboard",
  shots: [{ id: "s2", number: 2 }],
  note: "De nuit, lumière froide du hublot sur le visage de Mira.",
  decision: null,
  decided_at: null,
  decided_by: "",
  ...over,
});

const IDLE = { deciding: false, error: null, onDecide: noop };

function Column({ id, children }: { id: string; children: ReactNode }) {
  return (
    <div className="w-88 space-y-3 self-start rounded-card bg-panel p-3" data-testid={id}>
      {children}
    </div>
  );
}

export function EpisodeChatDemo() {
  const estimate = { data: PRICE, isFetching: false, isError: false, error: null };
  return (
    <div className="flex flex-wrap gap-4">
      <Column id="demo-script-card">
        <ScriptCardBody card={script()} names={NAMES} {...IDLE} />
      </Column>
      <Column id="demo-first-script-card">
        <ScriptCardBody
          card={script({
            story: STORY as ScriptCard["story"],
            before: null,
            changes: CHANGES.slice(2).map((c) => ({ ...c, sign: "added" as const })),
          })}
          names={NAMES}
          {...IDLE}
        />
      </Column>
      <Column id="demo-episode-cards">
        <ConflictCardView
          card={{
            kind: "conflict",
            explanation: "Gus roule : il ne peut pas grimper sur le séchoir.",
            options: [
              {
                label: "Mira grimpe à sa place",
                intent: "Mira grimpe sur le séchoir, Gus tient l’échelle.",
              },
              { label: "Gus rêve", intent: "Gus rêve qu’il grimpe, puis se réveille." },
            ],
          }}
          onTake={noop}
        />
        <RedoCardBody card={redo()} estimate={estimate} {...IDLE} />
        <RedoCardBody
          card={redo({
            step: "clips",
            shots: [
              { id: "s1", number: 1 },
              { id: "s2", number: 2 },
              { id: "s3", number: 3 },
            ],
            note: "Plus lentement, la lettre tombe à la fin.",
            decision: "approved",
          })}
          estimate={estimate}
          {...IDLE}
        />
      </Column>
      <Column id="demo-script-card-over">
        <ScriptCardBody
          card={script({ changes: [], stale: true, estimate: null })}
          names={NAMES}
          {...IDLE}
        />
        <ScriptCardBody
          card={script({ changes: [], decision: "used", estimate: null })}
          names={NAMES}
          {...IDLE}
          error={null}
        />
      </Column>
    </div>
  );
}
