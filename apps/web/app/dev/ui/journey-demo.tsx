"use client";
/**
 * The guided journey's components in /dev/ui (L1-07): the step rail, Claude's profile card,
 * the comparison, the sheet's progress, the compare ticks of the gallery and the home page's
 * « Reprendre » cards, each in its states. Frozen data; images are inline.
 */
import { useState } from "react";
import { GenerationGroup } from "@/components/lab/generation-group";
import { CompareStep } from "@/components/lab/journey/compare-step";
import { DirectionsView } from "@/components/lab/journey/directions-panel";
import { JourneyPhases, JourneyViews, NextBar } from "@/components/lab/journey/journey-rail";
import { ProfileCard } from "@/components/lab/journey/profile-card";
import { type CellActions, OldSheets, SheetProgress } from "@/components/lab/journey/sheet-step";
import { LaunchButton } from "@/components/lab/launch-button";
import { JourneyCard } from "@/components/lab/resume-journeys";
import {
  type OldSheetImage,
  type Profile,
  type SheetBoard,
  type SheetCellView,
  toggleCompare,
} from "@/lib/journey";
import type { Direction } from "@/lib/directions";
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
      <JourneyPhases step={2} reached={2} onStep={noop} />
      <JourneyViews step={2} onStep={noop} />
      <JourneyPhases step={7} reached={8} onStep={noop} />
      <JourneyViews step={7} onStep={noop} />
      <JourneyPhases step={10} reached={9} onStep={noop} />
      <JourneyViews step={10} onStep={noop} />
    </div>
  );
}

// ------------------------------------------------------------------ a place (ST-20)
const DIRECTIONS: Direction[] = [
  {
    axis: "architecture",
    title: "Brique et vitrine",
    pitch: "Un vieil immeuble de briques, la vitrine comme un écran.",
    prompt: "A 24-hour laundromat in an old red brick building, huge glowing shop window",
  },
  {
    axis: "composition",
    title: "Vue plongeante",
    pitch: "Vue d’en haut : les machines dessinent une grille.",
    prompt: "Top-down view of a laundromat, machines in a strict grid on checkered tiles",
  },
  {
    axis: "mood",
    title: "Abandon",
    pitch: "Une laverie oubliée, poussière et linge resté là.",
    prompt: "Abandoned dusty laundromat, forgotten clothes in open dryers, peeling posters",
  },
  {
    axis: "light",
    title: "Néon sous la pluie",
    pitch: "La nuit, un seul néon rose éclaire la rue mouillée.",
    prompt: "Night street with rain, one pink neon sign reflecting on wet asphalt",
  },
];

/** The place's rail (no voice), its four directions (one put aside, one price pending) and
 * « Étape suivante ». */
export function PlaceJourneyDemo() {
  const [picked, setPicked] = useState([0, 1, 3]);
  return (
    <div className="flex flex-col gap-3">
      <JourneyPhases kind="location" step={4} reached={4} onStep={noop} />
      <JourneyPhases kind="prop" step={7} reached={10} onStep={noop} />
      <JourneyViews kind="location" step={4} onStep={noop} />
      <DirectionsView
        directions={DIRECTIONS}
        picked={picked}
        prices={[0.13, 0.13, 0.13, undefined]}
        onToggle={(i) =>
          setPicked((p) => (p.includes(i) ? p.filter((x) => x !== i) : [...p, i].sort()))
        }
      />
      <NextBar
        next={{
          done: "4 images, 1 gardée",
          left: "Le concept choisi sert de base à toutes les perspectives.",
          claude: "Claude peut changer un détail de l’image affichée.",
          action: { label: "Choisir ce concept", onClick: noop },
        }}
      />
      <NextBar
        next={{
          done: "Dernière étape",
          left: "Au canon, toute modification passera par votre accord.",
        }}
      />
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

function cellOf(
  set: string,
  key: string,
  label: string,
  attrs: SheetCellView["attrs"],
  extra: Partial<SheetCellView> = {},
): SheetCellView {
  return {
    set,
    key,
    label,
    attrs,
    output: null,
    chosen: false,
    state: "done",
    versions: [],
    generation: null,
    issues: [],
    ...extra,
  };
}

const viewCell = (i: number, extra: Partial<SheetCellView> = {}) => {
  const [key, label, yaw] = YAWS[i]!;
  const o = output(`g-views-${i}`, i, "new");
  return cellOf(
    "views",
    key,
    label,
    { ir_version: "1", view_yaw: yaw, framing: "wide", preset: `views.${key}` },
    { output: o, versions: [o], ...extra },
  );
};

/** A sheet under way: kept cells, a suspicious one, one with versions, cells still to come. */
const RUNNING_BOARD: SheetBoard = {
  latestSheetId: "s-1",
  running: true,
  old: [],
  sets: [
    {
      set: "views",
      label: "Vues",
      cells: [
        viewCell(0, { chosen: true, reference: "approved" }),
        viewCell(1, {
          versions: [output("g-views-1b", 1, "new"), output("g-views-1", 1, "new")],
        }),
        viewCell(2, { issues: ["several"] }),
        viewCell(3, { issues: ["duplicate"], state: "running" }),
        cellOf(
          "views",
          YAWS[4]![0],
          YAWS[4]![1],
          { ir_version: "1", view_yaw: 90 },
          {
            state: "running",
          },
        ),
        cellOf(
          "views",
          YAWS[5]![0],
          YAWS[5]![1],
          { ir_version: "1", view_yaw: 180 },
          {
            state: "waiting",
          },
        ),
      ],
    },
    {
      set: "expressions",
      label: "Expressions",
      cells: EXPRESSION_CELLS.map((label, i) =>
        cellOf(
          "expressions",
          i < 6 ? label : "free_7",
          label,
          {
            ir_version: "1",
            expression: label,
            framing: "close_up",
          },
          { state: "waiting" },
        ),
      ),
    },
  ],
};

/** After « Refaire » (ST-25): a new version to answer, one that failed, one refused. */
const REMADE_BOARD: SheetBoard = {
  latestSheetId: "s-4",
  running: false,
  old: [],
  sets: [
    {
      set: "views",
      label: "Vues",
      cells: [
        viewCell(0, {
          chosen: true,
          reference: "approved",
          fresh: output("g-views-1", 1, "new"),
          versions: [output("g-views-1", 1, "new"), output("g-views-0", 0, "kept")],
        }),
        viewCell(1, {
          chosen: true,
          reference: "approved",
          state: "failed",
          missed: true,
          generation: generation("g-missed", "failed", [], {
            error: {
              code: "provider_refused",
              message: "content policy",
              title: "Le service a refusé cette demande",
              hint: "Changez un mot du prompt, puis relancez.",
              retryable: false,
            },
          }),
        }),
        viewCell(2, { chosen: true, reference: "approved" }),
        viewCell(3),
        viewCell(4),
      ],
    },
  ],
};

const CANCELLED_BOARD: SheetBoard = {
  latestSheetId: "s-3",
  running: false,
  sets: [
    {
      set: "poses",
      label: "Poses",
      cells: ["au repos", "marche", "course", "assis", "désigne"].map((label, i) =>
        cellOf(
          "poses",
          `pose-${i}`,
          label,
          { ir_version: "1", pose: label, framing: "wide" },
          {
            output: i === 0 ? output("g-poses", 0, "new") : null,
            state: i === 0 ? "done" : "cancelled",
          },
        ),
      ),
    },
  ],
  old: [],
};

/** A set of clips (L2-08): the walk validated, the turn to look at. */
const MOTION_BOARD: SheetBoard = {
  latestSheetId: "s-5",
  running: false,
  sets: [
    {
      set: "motions",
      label: "Mouvements",
      cells: (["marche", "demi-tour"] as const).map((label, i) => {
        const still = output(`g-motion-${i}`, i + 1, "new");
        const clip = {
          ...still,
          asset: {
            ...still.asset,
            kind: "video" as const,
            duration_ms: 4000,
            width: 720,
            height: 1280,
          },
        };
        return cellOf(
          "motions",
          i === 0 ? "walk" : "turn",
          label,
          { ir_version: "1", pose: label },
          {
            output: clip,
            versions: [clip],
            ...(i === 0 ? { chosen: true, reference: "approved" as const } : {}),
          },
        );
      }),
    },
  ],
  old: [],
};

const OLD_IMAGES: OldSheetImage[] = YAWS.slice(0, 3).map(([key, label], i) => ({
  set: "views",
  setLabel: "Vues",
  key,
  label,
  output: output("g-old", i, "new"),
  generation: generation("g-old", "completed", [], { created_at: AT }),
}));

const ACTIONS: CellActions = {
  validate: noop,
  clear: noop,
  regenerate: noop,
  replace: noop,
  cellUsd: { views: 0.04, expressions: 0.04 },
  busy: false,
};

export function SheetProgressDemo() {
  return (
    <div className="flex flex-col gap-6">
      <SheetProgress
        sheetId="s-1"
        board={RUNNING_BOARD}
        paused={false}
        busy={false}
        error={null}
        onSignal={noop}
        srcOf={outputSrc}
        actions={ACTIONS}
      />
      <SheetProgress
        sheetId="s-2"
        board={{ ...RUNNING_BOARD, running: false }}
        paused={false}
        busy={false}
        error={null}
        onSignal={noop}
        srcOf={outputSrc}
        relaunch={{ cells: 11, usd: 0.44, onRelaunch: noop }}
      />
      <SheetProgress
        sheetId="s-2"
        board={RUNNING_BOARD}
        paused
        busy={false}
        error={null}
        onSignal={noop}
        srcOf={outputSrc}
      />
      <SheetProgress
        sheetId="s-3"
        board={CANCELLED_BOARD}
        paused={false}
        busy={false}
        error="Le signal n’est pas parti : l’orchestrateur ne répond pas."
        onSignal={noop}
        srcOf={outputSrc}
      />
      <SheetProgress
        sheetId="s-4"
        board={REMADE_BOARD}
        paused={false}
        busy={false}
        error={null}
        onSignal={noop}
        srcOf={outputSrc}
        actions={{
          ...ACTIONS,
          notes: {
            "views/three_quarter_right":
              "L’image n’est pas partie : le plafond du jour est atteint.",
          },
        }}
        validateAll={{ cells: 2, every: false, busy: false, onValidate: noop }}
      />
      <SheetProgress
        sheetId="s-5"
        board={MOTION_BOARD}
        paused={false}
        busy={false}
        error={null}
        onSignal={noop}
        srcOf={outputSrc}
        actions={{ ...ACTIONS, cellUsd: { motions: 0.32 } }}
      />
      <OldSheets images={OLD_IMAGES} busy={false} onKeep={noop} srcOf={outputSrc} />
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
