"use client";
/**
 * The guided journey's components in /dev/ui (L1-07): the step rail, Claude's profile card,
 * the comparison, the sheet's progress, the compare ticks of the gallery and the home page's
 * « Reprendre » cards, each in its states. Frozen data; images are inline.
 */
import { useState } from "react";
import { GenerationGroup } from "@/components/lab/generation-group";
import { CompareStep } from "@/components/lab/journey/compare-step";
import { JourneyRail } from "@/components/lab/journey/journey-rail";
import { ProfileCard } from "@/components/lab/journey/profile-card";
import { SheetProgress } from "@/components/lab/journey/sheet-step";
import { LaunchButton } from "@/components/lab/launch-button";
import { JourneyCard } from "@/components/lab/resume-journeys";
import { type Profile, type SheetSetView, toggleCompare } from "@/lib/journey";
import type { GenerationOutput } from "@/lib/lab";
import {
  AT,
  OUTPUT_COLOURS,
  estimate,
  exploration,
  fingerprint,
  generation,
  output,
} from "./lab-demo";

const noop = () => {};

function outputSrc(o: Pick<GenerationOutput, "index">): string {
  return fingerprint(OUTPUT_COLOURS[o.index % 4]!, 832, 1216, [
    o.index,
    5,
    12,
    3,
    9,
    o.index ^ 3,
    0,
    15,
  ]);
}

// ------------------------------------------------------------------ rail
export function JourneyRailDemo() {
  return (
    <div className="flex flex-col gap-3">
      <JourneyRail step={2} reached={2} onStep={noop} />
      <JourneyRail step={7} reached={8} onStep={noop} />
      <JourneyRail step={10} reached={9} onStep={noop} />
    </div>
  );
}

// ------------------------------------------------------------------ profile card
const PROFILE: Profile = {
  ir_version: "1",
  kind: "character",
  name: "Arthur Penn",
  logline: "Veilleur de nuit qui parle aux machines",
  core: { silhouette: "voûté, 1,68 m", face: "rond, sourcils broussailleux" },
  surface: { outfit: "pull moutarde trop grand, pantoufles" },
  palette: ["#C9A227", "#3B4A5A", "#F2E8D5"],
  personality: "Doux, patient, un peu distrait",
  voice_brief: "Old, warm, slightly hoarse male voice",
  donts: ["jamais de lunettes"],
  tags: ["âgé", "doux", "nuit"],
  generation_prompt: {
    ir_version: "1",
    language: "en",
    segments: [
      {
        ir_version: "1",
        kind: "text",
        text: "An old night watchman of a laundromat, hunched, oversized mustard sweater",
      },
    ],
  },
};

export function ProfileCardDemo() {
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <ProfileCard
        profile={PROFILE}
        names={["Arthur", "Penn le veilleur"]}
        origin="claude"
        costUsd={0.012}
        applying={false}
        disabled={false}
        onApply={noop}
        onIgnore={noop}
        regenerate={
          <LaunchButton
            label="Régénérer"
            estimate={estimate(0.01)}
            estimating={false}
            disabledReason={null}
            launching={false}
            confirming={false}
            onRequest={noop}
            onConfirm={noop}
            onCancel={noop}
          />
        }
      />
      <ProfileCard
        profile={{ ...PROFILE, logline: "Veilleur de nuit qui parle aux sèche-linge" }}
        names={[]}
        origin="saved"
        costUsd={null}
        applying={false}
        disabled
        onApply={noop}
      />
    </div>
  );
}

// ------------------------------------------------------------------ gallery ticks
const CONCEPTS = generation("g-concepts", "completed", [
  output("g-concepts", 0, "kept"),
  output("g-concepts", 1, "new"),
  output("g-concepts", 2, "new"),
  output("g-concepts", 3, "new"),
]);

export function CompareTicksDemo() {
  const [picked, setPicked] = useState<string[]>(["g-concepts-o0", "g-concepts-o1"]);
  return (
    <GenerationGroup
      generation={CONCEPTS}
      selectedOutput={null}
      modelName="muse-image-2"
      onSelect={noop}
      onOpen={noop}
      onKeep={noop}
      onReject={noop}
      mediaSrc={outputSrc}
      compareOf={(o) => ({
        picked: picked.includes(o.id),
        full: picked.length >= 4,
        onToggle: () => setPicked((p) => toggleCompare(p, o.id)),
      })}
    />
  );
}

// ------------------------------------------------------------------ comparison
export function CompareDemo() {
  const items = CONCEPTS.outputs.slice(0, 3).map((o) => ({ output: o, total: 4 }));
  return (
    <CompareStep
      items={items}
      missing={0}
      conceptAssetId={CONCEPTS.outputs[1]!.asset.id}
      explorationId="x-arthur"
      models={[]}
      disabled={false}
      choosing={null}
      onKeep={noop}
      onReject={noop}
      onRemove={noop}
      onChoose={noop}
      onLaunched={noop}
      onBack={noop}
      srcOf={outputSrc}
    />
  );
}

// ------------------------------------------------------------------ sheet progress
const YAWS: [string, string, number][] = [
  ["front", "Face", 0],
  ["three_quarter_left", "Trois-quarts gauche", -45],
  ["three_quarter_right", "Trois-quarts droit", 45],
  ["profile_left", "Profil gauche", -90],
  ["profile_right", "Profil droit", 90],
  ["back", "Dos", 180],
];
const EXPRESSION_CELLS = ["neutre", "joie", "colère", "tristesse", "surprise", "peur", "malicieux"];

const SHEET_SETS: SheetSetView[] = [
  {
    set: "views",
    label: "Vues",
    generation: generation("g-views", "running", [], { created_at: AT }),
    cells: YAWS.map(([key, label, yaw], i) => ({
      key,
      label,
      attrs: { ir_version: "1", view_yaw: yaw, framing: "wide", preset: `views.${key}` },
      output: i < 4 ? output("g-views", i, "new") : null,
      state: i < 4 ? "done" : "running",
    })),
  },
  {
    set: "expressions",
    label: "Expressions",
    generation: generation("g-expressions", "queued", [], { created_at: AT }),
    cells: EXPRESSION_CELLS.map((label, i) => ({
      key: i < 6 ? label : "free_7",
      label,
      attrs: { ir_version: "1", expression: label, framing: "close_up" },
      output: null,
      state: "waiting",
    })),
  },
];

const CANCELLED_SETS: SheetSetView[] = [
  {
    set: "poses",
    label: "Poses",
    generation: generation("g-poses", "cancelled", [], { created_at: AT }),
    cells: ["au repos", "marche", "course", "assis", "désigne"].map((label, i) => ({
      key: `pose-${i}`,
      label,
      attrs: { ir_version: "1", pose: label, framing: "wide" },
      output: i === 0 ? output("g-poses", 0, "new") : null,
      state: i === 0 ? "done" : "cancelled",
    })),
  },
];

export function SheetProgressDemo() {
  const src = (cell: SheetSetView["cells"][number]) =>
    cell.output ? outputSrc(cell.output) : undefined;
  return (
    <div className="flex flex-col gap-6">
      <SheetProgress
        sheetId="s-1"
        sets={SHEET_SETS}
        paused={false}
        busy={false}
        error={null}
        onSignal={noop}
        srcOf={src}
      />
      <SheetProgress
        sheetId="s-2"
        sets={SHEET_SETS}
        paused
        busy={false}
        error={null}
        onSignal={noop}
        srcOf={src}
      />
      <SheetProgress
        sheetId="s-3"
        sets={CANCELLED_SETS}
        paused={false}
        busy={false}
        error="Le signal n’est pas parti : l’orchestrateur ne répond pas."
        onSignal={noop}
        srcOf={src}
      />
    </div>
  );
}

// ------------------------------------------------------------------ resume cards
export function JourneyCardsDemo() {
  return (
    <ul className="grid grid-cols-1 gap-2 md:grid-cols-3">
      <li>
        <JourneyCard
          slug="moon-laundromat"
          imageSrc={outputSrc({ index: 1 })}
          exploration={exploration({
            id: "x-arthur",
            title: "Arthur Penn",
            kind: "character",
            step: 7,
            generations: 3,
            cost_usd: 0.4,
          })}
        />
      </li>
      <li>
        <JourneyCard
          slug="moon-laundromat"
          exploration={exploration({ id: "x-new", title: "Nouveau personnage", kind: "character" })}
        />
      </li>
    </ul>
  );
}
