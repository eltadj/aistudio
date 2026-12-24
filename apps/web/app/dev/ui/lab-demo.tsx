"use client";
/**
 * Creative Lab components in /dev/ui (L1-06): exploration cards, the reference tray, the
 * launch button and the gallery's generation groups, each in its states. Frozen data; the
 * images are inline, so the gallery never asks the network for media.
 */
import type { PromptDoc } from "@studio/ts-types/ir";
import { useState } from "react";
import { ExplorationCard, ExplorationCardSkeleton } from "@/components/lab/exploration-card";
import { MediaSwitch } from "@/components/lab/composer";
import { GenerationGroup } from "@/components/lab/generation-group";
import { LaunchButton } from "@/components/lab/launch-button";
import { ReferenceTray } from "@/components/lab/reference-tray";
import type {
  Delivery,
  Asset,
  ComposerMedia,
  Estimate,
  Exploration,
  Generation,
  GenerationOutput,
  PlannedReference,
  ReferencePlan,
} from "@/lib/lab";

export const AT = "2026-12-19T09:30:00Z";
const MIRA_ID = "00000000-0000-4000-8000-000000000001";
const noop = () => {};

/** A fake output as the fakes paint it: a colour, and the band of 8 greys at the bottom. */
export function fingerprint(colour: string, width: number, height: number, band: number[]): string {
  const h = Math.max(8, Math.floor(height / 10));
  const w = Math.floor(width / 8);
  const cells = band
    .map((v, i) => {
      const level = 8 + 16 * v;
      const cw = i < 7 ? w : width - i * w;
      return `<rect x="${i * w}" y="${height - h}" width="${cw}" height="${h}" fill="rgb(${level},${level},${level})"/>`;
    })
    .join("");
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}"><rect width="100%" height="100%" fill="${colour}"/>${cells}</svg>`;
  return `data:image/svg+xml,${encodeURIComponent(svg)}`;
}

function solid(colour: string, width: number, height: number): string {
  return fingerprint(colour, width, height, []);
}

export function asset(id: string, width: number, height: number): Asset {
  return {
    id,
    sha256: id.padEnd(64, "0"),
    kind: "image",
    mime: "image/png",
    bytes: 1,
    width,
    height,
    duration_ms: null,
    fps: null,
    thumbnail_asset_id: null,
    meta: {},
    created_at: AT,
  };
}

// ------------------------------------------------------------------ exploration cards
export function exploration(
  patch: Partial<Exploration> & Pick<Exploration, "id" | "title">,
): Exploration {
  return {
    universe_id: "u",
    kind: "free",
    status: "active",
    mode: "copilot",
    entity_id: null,
    brief: {} as Exploration["brief"],
    envelope: null,
    pinned_refs: [],
    cover_asset_id: null,
    concept_asset_id: null,
    shot: null,
    step: null,
    generations: 0,
    cost_usd: 0,
    created_at: AT,
    updated_at: AT,
    ...patch,
  };
}

const CARDS: { exploration: Exploration; cover?: string }[] = [
  {
    exploration: exploration({
      id: "x-mira",
      title: "Mira sous la pluie",
      kind: "character",
      cover_asset_id: "cover",
      generations: 12,
      cost_usd: 1.44,
    }),
    cover: fingerprint("#8a6fb0", 832, 1216, [0, 5, 12, 3, 9, 11, 0, 15]),
  },
  {
    exploration: exploration({
      id: "x-laverie",
      title: "La laverie, version néons",
      kind: "location",
      cover_asset_id: "cover",
      generations: 3,
      cost_usd: 0.36,
    }),
    cover: fingerprint("#2f6f8f", 1280, 720, [1, 2, 3, 4, 5, 1, 0, 15]),
  },
  { exploration: exploration({ id: "x-new", title: "Exploration libre" }) },
  {
    exploration: exploration({
      id: "x-old",
      title: "Ancienne direction artistique, trop sombre",
      kind: "style",
      status: "archived",
      generations: 1,
      cost_usd: 0.12,
    }),
  },
];

export function ExplorationCardsDemo() {
  return (
    <ul
      aria-label="Explorations de démonstration"
      className="grid grid-cols-[repeat(auto-fill,minmax(12rem,1fr))] gap-4"
    >
      {CARDS.map(({ exploration: e, cover }) => (
        <li key={e.id}>
          <ExplorationCard exploration={e} href="/dev/ui" coverSrc={cover} />
        </li>
      ))}
      <li aria-hidden="true">
        <ExplorationCardSkeleton />
      </li>
    </ul>
  );
}

// ------------------------------------------------------------------ reference tray
const REF_COLOURS: Record<string, string> = {
  "ref-anchor": "#c44830",
  "ref-left": "#3078c4",
  "ref-import": "#1ec8a0",
};

function planned(
  id: string,
  tag: string,
  source: "auto" | "manual",
  scope: "canonical" | "temporary",
  label: string,
  entityName: string | null,
): PlannedReference {
  return {
    tag,
    entity_name: entityName,
    asset: asset(id, 768, 1024),
    reference: {
      ir_version: "1",
      source,
      scope,
      item: {
        ir_version: "1",
        asset_id: id,
        sha256: id.padEnd(64, "0"),
        media: "image",
        role: source === "auto" ? "identity" : "style",
        label,
        reason: source === "auto" ? "mention" : "import",
        entity: null,
      },
    },
  } as PlannedReference;
}

/** The sheet of somebody: a reference with its entity, unlike an image somebody placed. */
function inCanon(r: PlannedReference): PlannedReference {
  const entity = { ir_version: "1", entity_id: "mira", slug: "mira" } as const;
  return { ...r, reference: { ...r.reference, item: { ...r.reference.item, entity } } };
}

const PLAN = {
  prompt: "Mira (@Image1 @Image2) plie le linge sous la pluie, ambiance @Image3",
  prompt_doc: { ir_version: "1", segments: [] },
  camera_preset: "face",
  planner_version: "refs-1",
  limits: { images: 10, videos: 3, audios: 3 },
  references: [
    planned("ref-anchor", "@Image1", "auto", "canonical", "Mira", "Mira"),
    planned("ref-left", "@Image2", "auto", "canonical", "Mira", "Mira"),
    planned("ref-import", "@Image3", "manual", "temporary", "moodboard", null),
  ],
  problems: [],
} as unknown as ReferencePlan;

const PLAN_WITH_PROBLEM = {
  ...PLAN,
  references: [],
  problems: [
    {
      code: "no_approved_reference",
      message: "Gus n’a aucune référence approuvée : il sera décrit par le texte seul.",
      blocking: false,
      entity_id: null,
    },
  ],
} as unknown as ReferencePlan;

/** Where each reference goes (ST-16): the first tray sends all three, the third would lose its
 * import (a request that drops a reference is never launched). */
const DELIVERY = (lost: boolean): Delivery => ({
  endpoint: "fal-ai/meta/muse-video-2/reference-to-video",
  references: [
    {
      tag: "@Image1",
      asset_id: "ref-anchor",
      sha256: "a".repeat(64),
      fields: ["reference_image_urls[0]"],
    },
    {
      tag: "@Image2",
      asset_id: "ref-left",
      sha256: "b".repeat(64),
      fields: ["reference_image_urls[1]"],
    },
    {
      tag: "@Image3",
      asset_id: "ref-import",
      sha256: "c".repeat(64),
      fields: lost ? [] : ["reference_image_urls[2]"],
    },
  ],
});

/** A character of the canon brings its whole identity card: one line until unfolded (ST-23). */
const MANY: ReferencePlan = {
  ...PLAN,
  problems: [],
  limits: { ...PLAN.limits, images: 20 },
  references: Array.from({ length: 13 }, (_, i) => {
    const base = PLAN.references[0]!;
    const colour = (0x5a4632 + i * 0x0b1407).toString(16).padStart(6, "0");
    return {
      ...base,
      tag: `@Image${i + 1}`,
      reference: {
        ...base.reference,
        item: { ...base.reference.item, asset_id: `ref-many-${colour}` },
      },
    };
  }),
};

/** A video and the image placed for it (ST-38): its start alone, with the references of who is
 * in it, or an inspiration. */
const VIDEO_PLANS: { plan: ReferencePlan; brought: boolean }[] = [
  {
    plan: {
      ...PLAN,
      references: [planned("ref-import", "@Image1", "manual", "temporary", "Mira au bar", null)],
      opening: {
        first_asset_id: "ref-import",
        last_asset_id: null,
        alone: true,
        left_out: ["Mira"],
      },
    },
    brought: false,
  },
  {
    plan: {
      ...PLAN,
      references: [
        planned("ref-import", "@Image1", "manual", "temporary", "Mira au bar", null),
        inCanon(planned("ref-anchor", "@Image2", "auto", "canonical", "Mira", "Mira")),
      ],
      opening: { first_asset_id: "ref-import", last_asset_id: null, alone: false, left_out: [] },
    },
    brought: true,
  },
  {
    plan: {
      ...PLAN,
      references: [
        inCanon(planned("ref-anchor", "@Image1", "auto", "canonical", "Mira", "Mira")),
        planned("ref-import", "@Image2", "manual", "temporary", "ambiance", null),
      ],
      opening: null,
    },
    brought: false,
  },
];

export function ReferenceTrayDemo() {
  const thumb = (r: PlannedReference) =>
    solid(REF_COLOURS[r.reference.item.asset_id] ?? "#888888", 96, 128);
  return (
    <div className="grid gap-6 sm:grid-cols-2">
      <ReferenceTray
        plan={PLAN}
        delivery={DELIVERY(false)}
        pending={false}
        error={null}
        edited
        uploading={false}
        uploadError={null}
        onRemove={noop}
        onUpload={noop}
        onReset={noop}
        thumbnailSrc={thumb}
      />
      <ReferenceTray
        plan={PLAN_WITH_PROBLEM}
        pending={false}
        error={null}
        edited={false}
        uploading
        uploadError={null}
        onRemove={noop}
        onUpload={noop}
        onReset={noop}
        thumbnailSrc={thumb}
      />
      <ReferenceTray
        plan={PLAN}
        delivery={DELIVERY(true)}
        pending={false}
        error={null}
        edited={false}
        uploading={false}
        uploadError={null}
        onRemove={noop}
        onUpload={noop}
        onReset={noop}
        thumbnailSrc={thumb}
      />
      <ReferenceTray
        plan={MANY}
        pending={false}
        error={null}
        edited={false}
        uploading={false}
        uploadError={null}
        onRemove={noop}
        onUpload={noop}
        onReset={noop}
        thumbnailSrc={(r) => solid(`#${r.reference.item.asset_id.slice(-6)}`, 96, 128)}
      />
      {VIDEO_PLANS.map(({ plan, brought }, i) => (
        <ReferenceTray
          key={i}
          plan={plan}
          pending={false}
          error={null}
          edited={i > 0}
          uploading={false}
          uploadError={null}
          onRemove={noop}
          onUpload={noop}
          onReset={noop}
          opening={{ brought, onStart: noop, onBring: noop }}
          thumbnailSrc={thumb}
        />
      ))}
    </div>
  );
}

// ------------------------------------------------------------------ launch button
export function estimate(usd: number, patch: Partial<Estimate> = {}): Estimate {
  return {
    backend_id: "meta.muse-image-2",
    unit: "image",
    units: 4,
    usd_per_unit: usd / 4,
    price: null,
    estimated_usd: usd,
    confirm_above_usd: 1,
    requires_confirmation: usd > 1,
    blocking: null,
    caps: [],
    ...patch,
  };
}

const LAUNCH_STATES: {
  label: string;
  estimate?: Estimate;
  estimating?: boolean;
  reason?: string;
  launching?: boolean;
  confirming?: boolean;
}[] = [
  { label: "Prêt", estimate: estimate(0.16) },
  { label: "Estimation", estimating: true },
  { label: "Sans prompt", reason: "Écrivez un prompt pour générer." },
  { label: "Envoi", estimate: estimate(0.16), launching: true },
  { label: "Au-delà de 1 $", estimate: estimate(2.4), confirming: true },
  { label: "Plafond atteint", estimate: estimate(0.48, { blocking: "lab" }) },
];

function LaunchState({ state }: { state: (typeof LAUNCH_STATES)[number] }) {
  const [confirming, setConfirming] = useState(Boolean(state.confirming));
  return (
    <div className="flex flex-col gap-1">
      <span className="text-xs text-ink-muted">{state.label}</span>
      <LaunchButton
        label="Générer"
        estimate={state.estimate}
        estimating={Boolean(state.estimating)}
        disabledReason={state.reason ?? null}
        launching={Boolean(state.launching)}
        confirming={confirming}
        onRequest={() => setConfirming(Boolean(state.estimate?.requires_confirmation))}
        onConfirm={() => setConfirming(false)}
        onCancel={() => setConfirming(false)}
      />
    </div>
  );
}

export function LaunchButtonsDemo() {
  return (
    <div className="grid grid-cols-[repeat(auto-fill,minmax(15rem,1fr))] gap-4">
      {LAUNCH_STATES.map((s) => (
        <LaunchState key={s.label} state={s} />
      ))}
    </div>
  );
}

// ------------------------------------------------------------------ generation groups
const PROMPT_DOC: PromptDoc = {
  language: "fr",
  segments: [
    { kind: "mention", entity: { entity_id: MIRA_ID, slug: "mira" }, label: "Mira" },
    { kind: "text", text: " plie le linge sous la pluie" },
  ],
};

export const OUTPUT_COLOURS = ["#8a6fb0", "#6f9a8a", "#a8a49a", "#4a8a3f"];

export function output(generation: string, index: number, state: GenerationOutput["state"]) {
  return {
    id: `${generation}-o${index}`,
    generation_id: generation,
    index,
    state,
    rating: null,
    note: null,
    tags: [],
    suggested_tags: [],
    attrs: { ir_version: "1" },
    detected_attrs: null,
    composition: null,
    created_at: AT,
    asset: asset(`${generation}-a${index}`, 832, 1216),
  } satisfies GenerationOutput;
}

export function generation(
  id: string,
  status: Generation["status"],
  outputs: GenerationOutput[],
  patch: Partial<Generation> = {},
): Generation {
  return {
    id,
    universe_id: "u",
    exploration_id: "x-mira",
    status,
    media: "image",
    mode: "copilot",
    backend_id: "meta.muse-image-2",
    model: "muse-image-2",
    operator: "generate",
    prompt: "Mira (@Image1) plie le linge sous la pluie",
    prompt_doc: PROMPT_DOC,
    n_outputs: 4,
    outputs,
    estimated_usd: 0.16,
    cost_usd: status === "completed" ? 0.16 : 0,
    attempts: 1,
    error: null,
    parent_generation_id: null,
    source_output_id: null,
    from_take: null,
    created_by: "creator@example.com",
    created_at: AT,
    submitted_at: status === "queued" ? null : AT,
    finished_at: status === "completed" || status === "failed" ? AT : null,
    ...patch,
  } as Generation;
}

const GROUPS: Generation[] = [
  generation("g-done", "completed", [
    output("g-done", 0, "kept"),
    output("g-done", 1, "new"),
    output("g-done", 2, "new"),
    output("g-done", 3, "new"),
  ]),
  generation("g-running", "running", [output("g-running", 0, "new")], {
    operator: "variation",
  }),
  generation("g-queued", "queued", []),
  generation("g-failed", "failed", [], {
    error: {
      code: "provider_error",
      message:
        "fal.muse-video-2: GET /meta/muse-video-2/requests/01a2 -> 422: Value error, At least one reference image or audio clip is required",
      retryable: false,
      title: "Le modèle n’a reçu aucune image ni aucun son de référence.",
      hint: "Mentionnez un personnage ou un lieu avec @, ajoutez une image de référence, ou retirez les mentions pour une vidéo à partir du texte seul.",
    },
  }),
  generation("g-budget", "budget_blocked", [], {
    error: { code: "budget_exceeded", message: "plafond du Lab atteint", retryable: false },
  }),
];

/** A video shot of 6 s in 16:9 (L1-11): one rendering, one done (its poster shown). */
function videoOutput(generationId: string): GenerationOutput {
  const o = output(generationId, 0, "new");
  return {
    ...o,
    asset: {
      ...asset(`${generationId}-a0`, 1280, 720),
      kind: "video",
      mime: "video/mp4",
      duration_ms: 6000,
      fps: 24,
    },
  };
}

const VIDEO = {
  media: "video",
  backend_id: "meta.muse-video-2",
  model: "muse-video-2.0",
  prompt: "Mira (@Image1 @Image2) traverse la laverie sous la pluie",
  n_outputs: 1,
  params: { duration: 6, ratio: "16:9" },
  estimated_usd: 0.96,
} as const satisfies Partial<Generation>;

const VIDEO_GROUPS: Generation[] = [
  generation("g-video-running", "running", [], VIDEO),
  generation("g-video-done", "completed", [videoOutput("g-video-done")], {
    ...VIDEO,
    cost_usd: 0.96,
  }),
];

export function VideoGroupsDemo() {
  return (
    <div className="flex flex-col gap-4">
      {VIDEO_GROUPS.map((g) => (
        <GenerationGroup
          key={g.id}
          generation={g}
          selectedOutput={null}
          modelName="muse-video-2.0"
          onSelect={noop}
          onOpen={noop}
          onKeep={noop}
          onReject={noop}
          mediaSrc={() => fingerprint("#3f6f8f", 1280, 720, [0, 5, 12, 3, 9, 3, 0, 15])}
        />
      ))}
    </div>
  );
}

export function MediaSwitchDemo() {
  const [media, setMedia] = useState<ComposerMedia>("video");
  return (
    <div className="flex flex-wrap items-center gap-6" data-testid="media-switch-demo">
      <MediaSwitch media={media} available={{ image: true, video: true }} onChange={setMedia} />
      <MediaSwitch media="image" available={{ image: true, video: false }} onChange={noop} />
    </div>
  );
}

export function GenerationGroupsDemo() {
  const [selected, setSelected] = useState<string | null>("g-done-o1");
  const src = (o: GenerationOutput) =>
    fingerprint(OUTPUT_COLOURS[o.index % 4]!, 832, 1216, [
      o.index,
      5,
      12,
      3,
      9,
      o.index ^ 3,
      0,
      15,
    ]);
  return (
    <div className="flex flex-col gap-4">
      {GROUPS.map((g) => (
        <GenerationGroup
          key={g.id}
          generation={g}
          selectedOutput={selected}
          modelName="muse-image-2"
          onSelect={(o) => setSelected(o.id)}
          onOpen={noop}
          onKeep={noop}
          onReject={noop}
          mediaSrc={src}
        />
      ))}
    </div>
  );
}
