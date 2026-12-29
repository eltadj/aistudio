"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { Flame, RefreshCw, Wrench } from "lucide-react";
import { useState } from "react";
import { EpisodeHero } from "@/components/home/home-screen";
import { AdoptChoice } from "@/components/production/adopt-video";
import { ClipCard } from "@/components/production/clip-card";
import { NextTake } from "@/components/production/next-take";
import { NotePanel } from "@/components/production/note-panel";
import { EpisodeCard } from "@/components/production/episode-card";
import { EpisodeBudget, EpisodeTabs } from "@/components/production/episode-header";
import { EpisodeProblem } from "@/components/production/episode-screen";
import { MissingCast, NewEpisodeForm } from "@/components/production/episodes-screen";
import { ExportView } from "@/components/production/export-tab";
import { Findings } from "@/components/production/findings";
import { MontageView } from "@/components/production/montage-tab";
import { RepairWays } from "@/components/production/repair-take";
import { CanonChanges, ConflictCard, ScriptSkeleton } from "@/components/production/script-tab";
import { ShotCard } from "@/components/production/shot-card";
import { ShotReferences } from "@/components/production/shot-references";
import { StoryEditor } from "@/components/production/story-editor";
import { LookedAt, TakeColumn } from "@/components/production/take-column";
import { Button } from "@/components/ui/button";
import { NO_CHANGE } from "@/lib/canon-diff";
import type {
  Clip,
  Episode,
  EpisodeCard as InList,
  EpisodeTab,
  Montage,
  OpeningKey,
  Story,
  StoryboardShot,
  Take,
} from "@/lib/episode";
import type { Defect, RepairOption } from "@/lib/quality";
import type { LabVideo, LookedAt as Check, TakeReading } from "@/lib/reading";
import { NO_ZONE, type Zone } from "@/lib/zone";
import { asset, fingerprint } from "./lab-demo";
import { SCRIPT_DIFF } from "./world-demo";

const noop = () => {};
// The other approved references are only read once a tile is opened.
const CLIENT = new QueryClient();
const AT = "2026-12-23T10:00:00Z";
const ref = (entity_id: string) => ({ ir_version: "1" as const, entity_id, slug: entity_id });
export const NAMES = new Map([
  ["mira", "Mira"],
  ["gus", "Gus"],
  ["laverie", "La laverie"],
]);
const STILLS = ["#8a6fb0", "#6f9a8a", "#a8a49a"].map((colour, i) =>
  fingerprint(colour, 720, 1280, [i, 5, 12, 3, 9, 7, 0, 15]),
);

const CARD: InList = {
  id: "ep-demo",
  universe_id: "u",
  number: 14,
  title: "La lettre tiède",
  intent: "Mira trouve une lettre dans une machine à laver.",
  status: "animatic_review",
  mode: "copilot",
  paused: false,
  problem: null,
  waits: "animatic_gate",
  budget: { cap_usd: 50, spent_usd: 1.42, reserved_usd: 0, remaining_usd: 48.58 },
  thumbnail_asset_id: null,
  active_at: AT,
  created_at: AT,
  published_at: null,
};
const PROBLEM = {
  step: "clips",
  code: "budget_exceeded",
  title: "Le budget de l’épisode ne suffit pas",
  message: "Il reste 0,40 $ sur 12,00 $ ; ces clips en demandent 7,20 $.",
  hint: "Augmentez le budget de l’épisode, ou refaites moins de clips.",
} as NonNullable<InList["problem"]>;

export const STORY: Story = {
  ir_version: "1",
  episode_number: 14,
  title: "La lettre tiède",
  logline: "Une machine s’arrête, et rend une lettre.",
  target_seconds: 30,
  aspect: "9:16",
  threads_opened: [],
  threads_paid_off: [],
  scenes: [
    {
      ir_version: "1",
      scene_id: "ep14.s1",
      location: ref("laverie"),
      time_of_day: "night",
      weather: "",
      beats: [
        {
          ir_version: "1",
          beat_id: "ep14.s1.b1",
          purpose: "hook",
          summary: "Mira ouvre le hublot. Une lettre tombe, encore tiède.",
          location: ref("laverie"),
          cast: [ref("mira"), ref("gus")],
          dialogue: [
            {
              ir_version: "1",
              line_id: "ep14.s1.l1",
              speaker: ref("mira"),
              text: "Gus, tu as vu ça ?",
              delivery: "à voix basse",
            },
          ],
          proposed_events: [],
        },
      ],
    },
  ],
};

export const EPISODE: Episode = {
  ...CARD,
  workflow_id: "",
  target_seconds: 30,
  aspect: "9:16",
  doing: null,
  done: 0,
  total: 3,
  story: STORY,
  reply: "",
  conflict: null,
  change_set_id: null,
  findings: [],
  drawn: true,
  behind: 0,
};

export const FINDINGS: Episode["findings"] = [
  {
    rule_id: "gus-cannot-climb",
    severity: "blocker",
    message: "Gus roule : il ne grimpe jamais.",
    evidence: "Gus grimpe sur le séchoir",
    confidence: 0.95,
    executor: "llm",
    op_index: null,
    entity_id: null,
  } as Episode["findings"][number],
];

const reference = (
  id: string,
  name: string,
  source: "auto" | "manual",
): StoryboardShot["references"][number] => ({
  tag: `@Image${id}`,
  entity_name: name,
  asset: asset(`ref-${id}`, 768, 1024),
  reference: {
    ir_version: "1",
    source,
    scope: "canonical",
    item: {
      ir_version: "1",
      asset_id: `ref-${id}`,
      sha256: id.padEnd(64, "0"),
      media: "image",
      role: "identity",
      entity: null,
      label: `${name}, de face`,
      reason: source === "auto" ? "image de référence approuvée" : "choisie pour ce plan",
    },
  },
});

function shot(n: number, over: Partial<StoryboardShot> = {}): StoryboardShot {
  return {
    id: `shot-${n}`,
    key: `ep14.sh0${n}`,
    ordinal: n,
    version: 1,
    status: "planned",
    shot: {
      ir_version: "1",
      shot_id: `ep14.sh0${n}`,
      time: { ir_version: "1", episode: 14, scene: 1, beat: 1, shot: n },
      duration_s: 5,
      camera: {
        ir_version: "1",
        framing: n === 1 ? "wide" : "close_up",
        yaw_deg: 0,
        pitch_deg: 0,
        lens_mm: 35,
        move: n === 2 ? "push_in" : "static",
        stage_camera_id: null,
      },
      location: ref("laverie"),
      placements: [],
      dialogue: [],
      description: "Mira opens the round door; a letter slides out.",
      intent: "wonder",
      contract: { ir_version: "1", pre: [], post: [], invariants: [] },
      continuous_with_previous: false,
    },
    entities: [],
    image: null,
    fresh: true,
    chosen: false,
    versions: [],
    image_usd: 0.04,
    job: null,
    lines: [],
    references: [reference("1", "Mira", "auto"), reference("2", "Gus", "manual")],
    problems: [],
    findings: [],
    unit_id: "unit",
    unit_key: "ep14.uA",
    overrides: [],
    ...over,
  };
}
const job = (status: string, error: unknown = null) =>
  ({ id: "job", status, error }) as unknown as StoryboardShot["job"];
const FAILED = {
  code: "content_refused",
  title: "Le modèle a refusé cette image",
  message: "content_policy_violation",
  hint: "Reformulez le plan, puis redessinez-le.",
  retryable: false,
};
export const DRAWN = [1, 2, 3].map((n) => shot(n, { image: asset(`still-${n - 1}`, 720, 1280) }));

export const take = (status: Take["status"], over: Partial<Take> = {}): Take => ({
  id: `take-${status}`,
  unit_id: "unit",
  generation_id: "g",
  parent_take_id: null,
  model: "Muse Video 2 (fal)",
  operator: "generate",
  status,
  current: true,
  clip: { ...asset("still-0", 720, 1280), kind: "video", mime: "video/mp4", duration_ms: 15000 },
  instruction: "",
  cost_usd: 2.4,
  checked: false,
  unseen: [],
  confidence: null,
  defects: [],
  repairs: null,
  adopted_from: null,
  kept_by: null,
  error: null,
  created_by: "creator",
  created_at: AT,
  ...over,
});
const inNext = (
  id: string,
  name: string,
  over: Partial<Clip["next"]["references"][number]["reference"]["item"]>,
  source: "auto" | "manual" = "auto",
): Clip["next"]["references"][number] => {
  const r = reference(id, name, source);
  return { ...r, reference: { ...r.reference, item: { ...r.reference.item, ...over } } };
};
/** What the next take of a speaking shot sends: its image, a voice, and one picture added. */
const NEXT: Clip["next"] = {
  model: "Muse Video 2 (fal)",
  duration_s: 5,
  references: [
    inNext("1", "Plan 1", { role: "keyframe" }),
    inNext("2", "Lumière du soir", { role: "style" }, "manual"),
    inNext("3", "Mira", { role: "voice", media: "audio", entity: ref("mira") }),
  ],
  problems: [
    {
      code: "storyboard_voice",
      message: "Mira n’a pas de voix approuvée : le clip reprend sa voix du storyboard",
      blocking: false,
      entity_id: ref("mira").entity_id,
    },
  ],
};

function clip(over: Partial<Clip> = {}, status = "planned"): Clip {
  return {
    model: "Muse Video 2 (fal)",
    unit: {
      id: `unit-${status}`,
      episode_id: "ep-demo",
      key: "ep14.uA",
      shots: ["ep14.sh01", "ep14.sh02", "ep14.sh03"],
      status,
      duration_s: 15,
      aspect: "9:16",
      backend_id: "one",
      prompt: "",
      cache_key: "",
      references: [],
      problems: [],
      limits: {} as Clip["unit"]["limits"],
      overrides: [],
      planner_version: "rules-1",
      estimate: { estimated_usd: 2.4 } as Clip["unit"]["estimate"],
    },
    next: { model: "Muse Video 2 (fal)", duration_s: 15, references: [], problems: [] },
    launched: false,
    after: null,
    waits_for_previous: false,
    takes: [],
    ...over,
  };
}
export const defect = (over: Partial<Defect> = {}): Defect => ({
  id: "defect-1",
  code: "MISSING_ENTITY",
  severity: "high",
  confidence: 0.94,
  sure: true,
  start_s: 5,
  end_s: 7.5,
  description: "On ne voit pas Gus à côté de la machine.",
  shot: "ep14.sh02",
  entity: { id: "gus", name: "Gus" },
  origin: "perception",
  status: "open",
  ...over,
});
export const HAND = defect({
  id: "defect-2",
  code: "ARTIFACT",
  sure: false,
  start_s: 11,
  end_s: 12,
  description: "La main gauche de Mira semble avoir six doigts.",
  shot: "ep14.sh03",
  entity: null,
});
const NOTE = defect({
  id: "defect-3",
  code: "INTENT_MISMATCH",
  confidence: 1,
  origin: "human",
  start_s: 1,
  end_s: 2,
  description: "Mira tient la lettre de la main droite.",
  shot: "ep14.sh01",
  entity: null,
});
const WAYS: RepairOption[] = [
  { operator: "regenerate_shot" as const, shot: "ep14.sh02", usd: 0.41, recommended: true },
  { operator: "edit" as const, usd: 1.21 },
  { operator: "trim_continue" as const, cut_s: 5, usd: 0.81 },
  { operator: "redub" as const, line: "ep14.s1.l1", usd: 0.004 },
  { operator: "regenerate_unit" as const, usd: 1.23 },
].map(({ usd, ...way }) => ({
  shot: null,
  line: null,
  cut_s: null,
  defects: ["defect-1"],
  chance: 0.5,
  recommended: false,
  ...way,
  estimated_usd: usd,
}));
export const srcOf = (id: string) => STILLS[Number(id.split("-")[1])] ?? STILLS[0]!;

/** S13 and the home: how an episode starts, waits, stops. */
export function EpisodeListDemo() {
  return (
    <div className="flex flex-col gap-4">
      <div className="grid gap-3 md:grid-cols-2">
        <EpisodeCard episode={CARD} imageSrc={STILLS[0]} />
        <EpisodeCard episode={{ ...CARD, status: "draft", title: "", waits: "script" }} />
        <EpisodeCard
          episode={{ ...CARD, status: "generating", waits: null, problem: PROBLEM }}
          imageSrc={STILLS[1]}
        />
        <EpisodeCard episode={{ ...CARD, paused: true }} compact />
      </div>
      <EpisodeHero episode={CARD} imageSrc={STILLS[0]} />
      <NewEpisodeForm
        number={15}
        targetSeconds={45}
        pending={false}
        error={null}
        onCreate={noop}
        onCancel={noop}
      />
      <MissingCast missing={["character", "location"]} pending={false} error={null} onNew={noop} />
    </div>
  );
}

/** S14, tab Script: at work, a contradiction, the script and what it changes. */
export function EpisodeScriptDemo() {
  const [story, setStory] = useState(STORY);
  const [tab, setTab] = useState<EpisodeTab>("storyboard");
  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-wrap items-center gap-4">
        <EpisodeTabs episode={EPISODE} tab={tab} onTab={setTab} />
        <EpisodeBudget
          episode={EPISODE}
          costs={{
            spent_usd: 1.42,
            reserved_usd: 0,
            storyboard_usd: 0,
            images: 0,
            lines: 0,
            clips: 3,
            clips_usd: 7.2,
            total_usd: 8.62,
            budget_usd: 50,
          }}
          pending={false}
          error={null}
          onBudget={noop}
        />
      </div>
      <EpisodeProblem problem={PROBLEM} />
      <ConflictCard
        conflict={{
          explanation: "Le canon dit que Gus roule : il ne peut pas monter sur le séchoir.",
          options: [
            { label: "Gus reste au sol", intent: "Mira grimpe à sa place." },
            { label: "Mira le porte", intent: "Mira soulève Gus." },
          ],
        }}
      >
        {() => (
          <Button variant="outline" size="sm">
            Prendre cette voie
          </Button>
        )}
      </ConflictCard>
      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_20rem]">
        <StoryEditor
          story={story}
          names={NAMES}
          places={[{ id: "laverie", slug: "laverie", name: "La laverie" }]}
          onEdit={(edit) => setStory(edit)}
        />
        <div className="flex flex-col gap-5">
          <CanonChanges diff={SCRIPT_DIFF} />
          <CanonChanges diff={NO_CHANGE} />
          <Findings findings={FINDINGS} />
        </div>
      </div>
      <ScriptSkeleton />
    </div>
  );
}

/** « Signaler un défaut » (M7-02), as the viewer opens it beside the film. */
function NoteDemo() {
  const [zone, setZone] = useState<Zone>({ ...NO_ZONE, atMs: 1500 });
  return (
    <div className="flex rounded-card border border-line-strong">
      <QueryClientProvider client={CLIENT}>
        <NotePanel
          take={{
            id: "take",
            episodeId: "episode",
            lines: STORY.scenes.flatMap((s) => s.beats.flatMap((b) => b.dialogue)),
          }}
          zone={zone}
          onZone={setZone}
          onClose={noop}
          onLaunched={noop}
        />
      </QueryClientProvider>
    </div>
  );
}

/** S14, what the studio says of a clip it read, what a person notes on it, and the ways to
 * repair it (M6, M7-02). */
export function EpisodeRepairsDemo() {
  const [way, setWay] = useState("regenerate_shot|ep14.sh02|");
  const clips: Take[] = [
    take("needs_review", { checked: true, confidence: 0.2, defects: [defect(), NOTE, HAND] }),
    take("needs_review", {
      checked: true,
      confidence: 0.96,
      repairs: {
        operator: "regenerate_shot",
        defects: ["On ne voit pas Gus à côté de la machine."],
        succeeded: true,
      },
    }),
    take("needs_review", {
      checked: true,
      unseen: ["Claude n’a pas pu regarder ce clip"],
    }),
  ];
  return (
    <div className="flex flex-col gap-5">
      {clips.map((shown, i) => (
        <ClipCard
          key={i}
          clip={clip({ launched: true, takes: [shown] }, `read-${i}`)}
          aspect="9 / 16"
          shown={shown}
          srcOf={srcOf}
          busy={false}
          readOnly={false}
          repair={
            i === 0 ? (
              <Button variant="outline">
                <Wrench aria-hidden="true" />
                Réparer
              </Button>
            ) : undefined
          }
          onOpen={noop}
          onDecide={noop}
          onNote={noop}
          onJudge={noop}
        />
      ))}
      <div className="flex flex-wrap items-start gap-5">
        <div className="max-w-md rounded-card border border-line-strong bg-panel p-4">
          <RepairWays
            options={WAYS}
            lines={STORY.scenes.flatMap((s) => s.beats.flatMap((b) => b.dialogue))}
            chosen={way}
            onChoose={setWay}
          />
        </div>
        <NoteDemo />
      </div>
    </div>
  );
}

const READING: TakeReading = {
  take_id: "take",
  shots: [
    { shot: "ep14.sh01", start_s: 0, end_s: 5, seen: true },
    { shot: "ep14.sh02", start_s: 5, end_s: 10, seen: true },
    { shot: "ep14.sh03", start_s: 10, end_s: 15, seen: true },
  ],
  likeness: [
    { entity: { id: "mira", name: "Mira" }, mean: 0.86, curve: likeness([91, 90, 88, 86, 84, 83]) },
    { entity: { id: "gus", name: "Gus" }, mean: 0.7, curve: likeness([88, 87, 52, 48, 71, 82]) },
  ],
  drift_below: 0.6,
  looked_at: [
    looked({ code: "MISSING_ENTITY", right: false, entity: { id: "gus", name: "Gus" } }),
    looked({ code: "MISSING_ENTITY", entity: { id: "mira", name: "Mira" }, shot: "ep14.sh01" }),
    looked({ code: "ARTIFACT", right: null, shot: "ep14.sh03" }),
    looked({ kind: "duration", code: "DURATION_MISMATCH", shot: null, question: null }),
    looked({ kind: "dialogue", code: "DIALOGUE_MISMATCH", shot: "ep14.sh01", question: null }),
    looked({ kind: "extra_cut", code: null, shot: null, question: null }),
  ],
};
function likeness(hundredths: number[]) {
  return hundredths.map((value, i) => ({ at_s: 1 + i * 2.6, value: value / 100 }));
}
function looked(over: Partial<Check>): Check {
  return {
    kind: "judge",
    code: null,
    shot: "ep14.sh02",
    entity: null,
    right: true,
    question: "Is Gus visible next to the machine?",
    seen: over.right === false ? "Personne à côté de la machine." : null,
    ...over,
  };
}
const filmed = (n: number) => ({
  ...asset(`film-${n}`, 720, 1280),
  kind: "video" as const,
  mime: "video/mp4",
  duration_ms: 15000,
  thumbnail_asset_id: `still-${n}`,
});
const labVideo = (n: number, over: Partial<LabVideo> = {}): LabVideo => ({
  generation_id: `lab-${n}`,
  asset: filmed(n),
  prompt: "Gus roule jusqu’au séchoir et lève les yeux.",
  exploration: { id: "x", title: "Épisode 14, plan 2" },
  from_here: false,
  misfit: null,
  created_at: AT,
  ...over,
});

/** S15, a shot: two takes on their own time, what was checked, and the videos of the Lab that
 * can become one (M7-03). */
export function ShotTakesDemo() {
  const [selected, setSelected] = useState(1);
  const takes: Take[] = [
    take("needs_review", {
      id: "take-2",
      clip: filmed(1),
      cost_usd: 0.01,
      checked: true,
      confidence: 0.96,
      adopted_from: { id: "x", title: "Épisode 14, plan 2" },
    }),
    take("needs_review", {
      id: "take-1",
      clip: filmed(0),
      checked: true,
      confidence: 0.2,
      defects: [defect(), NOTE, HAND],
    }),
  ];
  return (
    <div className="flex flex-col gap-5">
      <div className="grid gap-4 lg:grid-cols-2">
        {takes.map((t, i) => (
          <TakeColumn
            key={t.id}
            take={t}
            number={takes.length - i}
            aspect="9 / 16"
            shot="ep14.sh02"
            reading={i === 0 ? { ...READING, likeness: [] } : READING}
            selected={selected === i}
            srcOf={srcOf}
            onSelect={() => setSelected(i)}
            onJudge={noop}
            actions={<Button variant="outline">Garder</Button>}
          />
        ))}
      </div>
      <div className="grid gap-5 lg:grid-cols-[20rem_minmax(0,1fr)]">
        <div className="rounded-card bg-panel p-5">
          <LookedAt reading={{ ...READING, likeness: [] }} />
        </div>
        <div className="rounded-card bg-panel p-5">
          <AdoptChoice
            offer={{
              unit_id: "unit",
              aspect: "9:16",
              duration_s: 15,
              estimated_usd: 0.03,
              confirm_above_usd: 0.5,
              videos: [
                labVideo(1, { from_here: true }),
                labVideo(2),
                labVideo(0, { misfit: "length", asset: { ...filmed(0), duration_ms: 6000 } }),
              ],
            }}
            srcOf={srcOf}
            pending={false}
            error={null}
            onAdopt={noop}
          />
        </div>
      </div>
    </div>
  );
}

/** S14, tabs Storyboard and Génération: every state of a shot and of a clip. */
export function EpisodeShotsDemo() {
  const shots: [StoryboardShot, string | undefined][] = [
    [shot(1), undefined],
    [shot(2, { job: job("running") }), undefined],
    [shot(3, { image: asset("still-0", 720, 1280) }), STILLS[0]],
    [shot(4, { image: asset("still-1", 720, 1280), fresh: false }), STILLS[1]],
    [shot(5, { job: job("failed", FAILED) }), undefined],
  ];
  const redo = (
    <Button variant="ghost">
      <RefreshCw aria-hidden="true" />
      Refaire
    </Button>
  );
  const clips: [Clip, Take | null][] = [
    [clip(), null],
    [clip({ launched: true, takes: [take("running", { clip: null })] }, "running"), null],
    [
      clip({ launched: true, takes: [take("needs_review"), take("rejected")] }, "review"),
      take("needs_review", { instruction: "Mira plus près de la caméra" }),
    ],
    [clip({ launched: true, takes: [take("accepted")] }, "approved"), take("accepted")],
    [
      clip({
        launched: false,
        takes: [take("abandoned", { clip: null, error: FAILED as unknown as Take["error"] })],
      }),
      null,
    ],
  ];
  return (
    <div className="flex flex-col gap-5">
      <ul className="grid grid-cols-[repeat(auto-fill,minmax(10rem,1fr))] gap-3">
        {shots.map(([s, src], i) => (
          <li key={s.id}>
            <ShotCard shot={s} aspect="9 / 16" selected={i === 2} imageSrc={src} onSelect={noop} />
          </li>
        ))}
      </ul>
      <div className="max-w-md rounded-card bg-panel p-5">
        <QueryClientProvider client={CLIENT}>
          <ShotReferences
            shot={shot(1)}
            pending={false}
            error={null}
            srcOf={(a) => STILLS[a.id === "ref-1" ? 0 : 1]!}
            onChange={noop}
          />
        </QueryClientProvider>
      </div>
      <div className="max-w-xl rounded-card bg-panel p-5">
        <NextTake
          next={NEXT}
          overrides={[]}
          aspect="9 / 16"
          storyboardHref="#"
          pending={false}
          error={null}
          srcOf={(a) => STILLS[a.id === "ref-1" ? 0 : 1]!}
          onChange={noop}
        />
      </div>
      {clips.map(([c, shown], i) => (
        <ClipCard
          key={i}
          clip={c}
          plan={DRAWN}
          aspect="9 / 16"
          shown={shown}
          srcOf={srcOf}
          busy={false}
          readOnly={false}
          redo={c.takes.length > 0 && i !== 1 ? redo : undefined}
          onOpen={noop}
          onDecide={noop}
        />
      ))}
    </div>
  );
}

const film = (id: string, over: Partial<ReturnType<typeof asset>> = {}) => ({
  ...asset(id, 1080, 1920),
  kind: "video" as const,
  mime: "video/mp4",
  duration_ms: 15_000,
  bytes: 9_400_000,
  thumbnail_asset_id: id,
  ...over,
});
const LINE = {
  ir_version: "1" as const,
  line_id: "ep14.s1.l1",
  speaker: ref("mira"),
  text: "Gus, tu as entendu ?",
} as Montage["cuts"][number]["lines"][number];
export const MONTAGE: Montage = {
  complete: true,
  fps: 24,
  aspect: "9:16",
  seconds: 15,
  cuts: [6, 4, 5].map((length, i) => ({
    shot_id: `shot-${i + 1}`,
    key: `ep14.sh0${i + 1}`,
    unit_key: "ep14.uA",
    start_s: [0, 6, 10][i]!,
    seconds: length,
    lines: i === 1 ? [LINE] : [],
  })),
  captions: [],
  openings: [
    { key: "direct", preview: film("still-0") },
    { key: "close", preview: film("still-1") },
    { key: "moment", preview: null },
  ],
  version: 0,
  draft: false,
  editable: true,
  opening_s: 2,
  moment_shot_id: "shot-3",
  moment_chosen: false,
  released: false,
  files: [
    { key: "direct", name: "a.mp4", asset: film("still-0") },
    { key: "close", name: "b.mp4", asset: film("still-1") },
    { key: "moment", name: "c.mp4", asset: film("still-2", { duration_ms: 17_000 }) },
    { key: "clean", name: "d.mp4", asset: film("still-0") },
    { key: "subtitles", name: "e.srt", asset: film("still-0", { kind: "text", bytes: 740 }) },
    {
      key: "timeline",
      name: "f.zip",
      asset: film("still-0", { kind: "timeline", bytes: 41_000_000 }),
    },
  ],
  proposed: (["candidate", "candidate", "approved", "retired"] as const).map((status, i) => ({
    item_id: `item-${i}`,
    entity_id: "mira",
    entity_name: i === 1 ? "La laverie" : "Mira",
    status,
    asset: asset(`still-${i % 3}`, 720, 1280),
    shot_key: `ep14.sh0${i + 1}`,
    identity: i === 1 ? 0.91 : null,
  })),
};

/** S14, tab Montage: the film to approve; one opening still being made. */
export function EpisodeMontageDemo() {
  const [opening, setOpening] = useState<OpeningKey>("direct");
  const [cut, setCut] = useState<Montage["cuts"][number] | null>(MONTAGE.cuts[1]!);
  return (
    <div className="flex flex-col gap-8">
      <MontageView
        montage={MONTAGE}
        shots={DRAWN}
        aspect="9 / 16"
        opening={opening}
        onOpening={setOpening}
        cut={cut}
        onCut={setCut}
        srcOf={srcOf}
        actions={
          <>
            <Button variant="outline" size="sm">
              <Flame aria-hidden="true" />
              En faire le moment fort
            </Button>
            <Button variant="ghost">
              <RefreshCw aria-hidden="true" />
              Refaire ce plan
            </Button>
          </>
        }
      />
      <MontageView
        montage={{ ...MONTAGE, cuts: [], seconds: 0, openings: [] }}
        aspect="9 / 16"
        opening="direct"
        onOpening={noop}
        cut={null}
        onCut={noop}
        srcOf={srcOf}
      />
    </div>
  );
}

/** S14, tab Export: the files, and the images proposed to the library. */
export function EpisodeExportDemo() {
  return (
    <ExportView
      montage={MONTAGE}
      srcOf={srcOf}
      libraryHref="/inbox"
      onOpen={noop}
      onDecide={noop}
    />
  );
}
