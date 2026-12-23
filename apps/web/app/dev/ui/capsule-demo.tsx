"use client";
/**
 * References and capsule in /dev/ui (L1-08): the identity gauge, the review panel and its
 * prompts, the board by role, the sheet images to propose, the capsule card (unchecked,
 * incomplete with a flagged view, complete) and the inbox's queue. Frozen data; images inline.
 */
import { useState } from "react";
import { AddReferenceForm, type ReferenceTarget } from "@/components/capsule/add-reference";
import { CapsuleCard } from "@/components/capsule/capsule-card";
import { IdentityAnalysisView } from "@/components/capsule/identity-analysis";
import { IdentityGauge } from "@/components/capsule/identity-gauge";
import { InboxReferencesView } from "@/components/capsule/inbox-references";
import { ProposalTray } from "@/components/capsule/proposal-tray";
import { ReferenceBoard } from "@/components/capsule/reference-board";
import { type AssetSrc, ReviewPanel } from "@/components/capsule/reference-review";
import { LaunchButton } from "@/components/lab/launch-button";
import type {
  CapsuleBuild,
  CapsuleCheck,
  CapsuleItem,
  IdentityComparison,
  InboxReference,
} from "@/lib/capsule";
import type { Asset } from "@/lib/lab";
import { AT, asset, estimate, fingerprint, output } from "./lab-demo";
import { toneUrl } from "./voice-demo";

const noop = () => {};
/** Arthur's colour, and a stranger's (another concept promoted by mistake). */
const ARTHUR = "#8a6fb0";
const STRANGER = "#4a8a3f";

const COLOURS = new Map<string, string>();

function ref(
  id: string,
  patch: Partial<CapsuleItem> & { colour?: string; band?: number } = {},
): CapsuleItem {
  const { colour = ARTHUR, band = 0, ...rest } = patch;
  const a = asset(`asset-${id}`, 832, 1216);
  COLOURS.set(a.id, `${colour}|${band}`);
  const yaw = rest.view_yaw ?? null;
  return {
    id,
    entity_id: "arthur",
    role: "view",
    status: "candidate",
    is_anchor: false,
    tags: [],
    view_yaw: yaw,
    view_pitch: null,
    outfit_slug: null,
    embedding_model: "fake-fingerprint",
    attrs: { ir_version: "1", view_yaw: yaw },
    source_output_id: null,
    from_take: null,
    approved_at: null,
    created_at: AT,
    asset: a,
    ...rest,
  };
}

/** Inline pictures: the colour of the reference and a band that tells them apart; a voice is
 * a tone. */
export const capsuleSrc: AssetSrc = (a: Asset) => {
  if (a.kind === "audio") return toneUrl(700, (a.duration_ms ?? 2000) / 1000);
  const [colour = ARTHUR, band = "0"] = (COLOURS.get(a.id) ?? "").split("|");
  const b = Number(band);
  return fingerprint(colour, a.width ?? 832, a.height ?? 1216, [b, 3, 12, b ^ 5, 9, 1, 14, b]);
};

const ANCHOR = ref("anchor", {
  role: "anchor",
  status: "approved",
  is_anchor: true,
  view_yaw: 0,
  band: 1,
});
const FRONT = ref("front", { status: "approved", view_yaw: 0, band: 2 });
const LEFT = ref("left", {
  status: "approved",
  view_yaw: -45,
  band: 3,
  tags: ["pull-moutarde"],
  from_take: {
    episode_id: "episode",
    episode_number: 13,
    shot_id: "shot",
    shot: "ep13.sh04",
    take_id: "take",
    clip_id: "clip",
    at_s: 2.5,
  },
});
const RIGHT = ref("right", { view_yaw: 45, band: 4, tags: ["pull-moutarde"] });
const PROFILE_LEFT = ref("profile-left", { view_yaw: -90, band: 5 });
const PROFILE_RIGHT = ref("profile-right", { view_yaw: 90, band: 6, colour: STRANGER });
const BACK = ref("back", { view_yaw: -180, band: 7 });
const SMILE = ref("smile", {
  role: "expression",
  band: 8,
  attrs: { ir_version: "1", expression: "sourire" },
});
const ANGRY = ref("angry", {
  role: "expression",
  status: "approved",
  band: 9,
  attrs: { ir_version: "1", expression: "colère" },
});
/** Approved without an angle: in the capsule, outside the checklist (ST-15). */
const LOOSE = ref("loose", { status: "approved", band: 10 });
const ITEMS = [ANCHOR, FRONT, LEFT, RIGHT, PROFILE_LEFT, PROFILE_RIGHT, BACK, SMILE, ANGRY];
/** The complete capsule: the stranger's profile redrawn as Arthur, everything approved, and
 * the voice chosen at step 11. */
const REDRAWN = ref("profile-right-redrawn", { view_yaw: 90, band: 11 });
const VOICE: CapsuleItem = {
  ...ref("voice", { role: "voice", status: "approved" }),
  asset: {
    ...asset("asset-voice", 0, 0),
    kind: "audio",
    mime: "audio/wav",
    width: null,
    height: null,
    duration_ms: 2000,
  },
};
const COMPLETE_ITEMS = [
  ...ITEMS.map((i) => ({
    ...i,
    status: "approved" as const,
    asset: i.id === PROFILE_RIGHT.id ? REDRAWN.asset : i.asset,
  })),
  VOICE,
];

const slot = (key: string, label: string, covered_by: string | null) => ({
  key,
  label,
  covered_by,
});

function checks(complete: boolean): CapsuleCheck[] {
  return [
    {
      key: "anchor",
      label: "Référence officielle",
      required: true,
      needed: 1,
      covered: 1,
      ok: true,
      sheet_set: null,
      slots: [],
    },
    {
      key: "views",
      label: "Vues",
      required: true,
      needed: 6,
      covered: complete ? 6 : 3,
      ok: complete,
      sheet_set: "views",
      slots: [
        slot("front", "Face", ANCHOR.id),
        slot("three_quarter_left", "Trois-quarts gauche", LEFT.id),
        slot("three_quarter_right", "Trois-quarts droit", complete ? RIGHT.id : null),
        slot("profile_left", "Profil gauche", complete ? PROFILE_LEFT.id : null),
        slot("profile_right", "Profil droit", complete ? PROFILE_RIGHT.id : FRONT.id),
        slot("back", "Dos", complete ? BACK.id : null),
      ],
    },
    {
      key: "expressions",
      label: "Expressions",
      required: false,
      needed: 4,
      covered: 1,
      ok: false,
      sheet_set: "expressions",
      slots: [
        slot("neutral", "Neutre", null),
        slot("joy", "Joie", null),
        slot("anger", "Colère", ANGRY.id),
        slot("surprise", "Surprise", null),
      ],
    },
    {
      key: "voice",
      label: "Voix",
      required: false,
      needed: 1,
      covered: complete ? 1 : 0,
      ok: complete,
      sheet_set: null,
      slots: [],
    },
  ];
}

function build(complete: boolean): CapsuleBuild {
  const approved = complete ? [...ITEMS, VOICE] : [ANCHOR, FRONT, LEFT, ANGRY];
  return {
    entity_id: "arthur",
    version: 1,
    complete,
    checks: checks(complete),
    coherence: {
      model: "fake-fingerprint",
      threshold: 0.75,
      reference: "anchors",
      compared_with: [ANCHOR.id],
      scores: [
        ...[FRONT, LEFT, RIGHT, PROFILE_LEFT, BACK, SMILE, ANGRY].map((i, k) => ({
          item_id: i.id,
          identity: 0.88 + k / 100,
          below: false,
        })),
        { item_id: PROFILE_RIGHT.id, identity: 0.12, below: true },
      ],
    },
    manifest: {
      ir_version: "1",
      entity: { ir_version: "1", entity_id: "arthur", slug: "arthur-penn" },
      version: 1,
      items: approved.map((i) => ({
        ir_version: "1",
        asset_id: i.asset.id,
        sha256: i.asset.sha256,
        media: i.asset.kind === "audio" ? "audio" : "image",
        role: i.role === "voice" ? "voice" : "identity",
        label: "Arthur Penn",
        reason: "capsule v1",
      })),
      anchors: [ANCHOR.asset.id],
      voice_settings: {},
      embedding_model: "fake-fingerprint",
    },
    manifest_asset_id: "manifest",
    manifest_sha256: "3f2a7c19e0d84b6a5f1c2e3d4b5a69788796a5b4c3d2e1f00112233445566770",
    embedded: 2,
    cost_usd: 0.001,
  };
}

// ------------------------------------------------------------------ gauge and panel
/** What Claude says of the smiling face against the anchor (ST-17): no score. */
const COMPARISON: IdentityComparison = {
  model: "claude-opus-5-5",
  attempts: 1,
  cost_usd: 0.021,
  trace_id: "trace",
  asset_id: "asset-smile",
  references: ["asset-anchor", "asset-front"],
  aspects: [
    { aspect: "face", verdict: "same", note: "Même visage rond, même nez, mêmes yeux en amande." },
    {
      aspect: "silhouette",
      verdict: "unclear",
      note: "Cadrage serré sur le visage : le corps ne se voit pas.",
    },
    {
      aspect: "hair",
      verdict: "differs",
      note: "La mèche tombe à droite ; elle tombe à gauche sur la référence officielle.",
    },
    { aspect: "clothes", verdict: "same", note: "Même col de veste bleu." },
    { aspect: "style", verdict: "same", note: "Même trait et même palette." },
  ],
  summary: "Vérifiez le côté de la mèche avant d’approuver : c’est la seule différence visible.",
};

export function IdentityGaugeDemo() {
  return (
    <div className="grid max-w-md gap-4" data-testid="gauge-demo">
      <IdentityGauge identity={null} threshold={0.75} />
      <IdentityGauge identity={0.91} threshold={0.75} />
      <IdentityGauge identity={0.32} threshold={0.75} />
      <IdentityGauge identity={null} threshold={0.75} measured={false} />
    </div>
  );
}

export function ReviewPanelDemo() {
  const anchors = [ANCHOR.asset];
  return (
    <div className="flex flex-col gap-4">
      <ReviewPanel
        item={RIGHT}
        anchors={anchors}
        identity={0.91}
        threshold={0.75}
        position={{ at: 1, total: 5 }}
        busy={false}
        error={null}
        keyboard={false}
        srcOf={capsuleSrc}
        onApprove={noop}
        onAnchor={noop}
        onReject={noop}
        onNext={noop}
        onPrevious={null}
      />
      <ReviewPanel
        item={PROFILE_RIGHT}
        anchors={anchors}
        identity={0.12}
        threshold={0.75}
        position={{ at: 3, total: 5 }}
        busy={false}
        error={null}
        keyboard={false}
        srcOf={capsuleSrc}
        initial="reject"
        onApprove={noop}
        onAnchor={noop}
        onReject={noop}
        onNext={noop}
        onPrevious={noop}
      />
      <ReviewPanel
        item={LEFT}
        anchors={anchors}
        identity={null}
        threshold={0.75}
        measured={false}
        position={{ at: 2, total: 5 }}
        busy={false}
        error={null}
        keyboard={false}
        srcOf={capsuleSrc}
        analysis={
          <IdentityAnalysisView
            result={null}
            error={null}
            launch={
              <LaunchButton
                label="Analyser avec Claude"
                estimate={estimate(0.14)}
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
        }
        onApprove={noop}
        onAnchor={noop}
        onReject={noop}
        onNext={noop}
        onPrevious={noop}
      />
      <ReviewPanel
        item={SMILE}
        anchors={anchors}
        identity={null}
        threshold={0.75}
        measured={false}
        position={{ at: 4, total: 5 }}
        busy={false}
        error={null}
        keyboard={false}
        srcOf={capsuleSrc}
        analysis={<IdentityAnalysisView result={COMPARISON} error={null} launch={null} />}
        onApprove={noop}
        onAnchor={noop}
        onReject={noop}
        onNext={noop}
        onPrevious={noop}
      />
      <ReviewPanel
        item={FRONT}
        anchors={[]}
        identity={null}
        threshold={0.75}
        busy={false}
        error="La décision n’est pas enregistrée : seule une personne choisit la référence officielle."
        keyboard={false}
        srcOf={capsuleSrc}
        initial="anchor"
        onApprove={noop}
        onAnchor={noop}
        onReject={noop}
        onNext={null}
        onPrevious={noop}
      />
    </div>
  );
}

// ------------------------------------------------------------------ board and tray
export function ReferenceBoardDemo() {
  const [items, setItems] = useState<CapsuleItem[]>(ITEMS);
  const [picked, setPicked] = useState<string | null>(null);
  const decide = (id: string, patch: Partial<CapsuleItem>) =>
    setItems((all) => all.map((i) => (i.id === id ? { ...i, ...patch } : i)));
  return (
    <ReferenceBoard
      items={items}
      build={build(false)}
      threshold={0.75}
      picked={picked}
      onPick={setPicked}
      keyboard={false}
      busy={false}
      error={null}
      srcOf={capsuleSrc}
      actions={
        <LaunchButton
          label="Mesurer l’identité"
          estimate={estimate(0.003)}
          estimating={false}
          disabledReason={null}
          launching={false}
          confirming={false}
          onRequest={noop}
          onConfirm={noop}
          onCancel={noop}
        />
      }
      onApprove={(i) => decide(i.id, { status: "approved" })}
      onAnchor={(i) => decide(i.id, { status: "approved", is_anchor: true })}
      onReject={(i) => decide(i.id, { status: "retired" })}
    />
  );
}

const TRAY = ["Face", "Trois-quarts gauche", "Trois-quarts droit", "Profil gauche"].map(
  (label, index) => {
    const o = output("sheet-views", index, "new");
    COLOURS.set(o.asset.id, `${ARTHUR}|${index + 10}`);
    return { output: o, label, group: "Vues" };
  },
);

export function ProposalTrayDemo() {
  return (
    <ProposalTray
      items={TRAY}
      busy={false}
      error={null}
      disabled={false}
      srcOf={capsuleSrc}
      onPropose={noop}
    />
  );
}

// ------------------------------------------------------------------ capsule card
export function CapsuleCardDemo() {
  const measure = (
    <LaunchButton
      label="Vérifier la capsule"
      estimate={estimate(0)}
      estimating={false}
      disabledReason={null}
      launching={false}
      confirming={false}
      onRequest={noop}
      onConfirm={noop}
      onCancel={noop}
    />
  );
  return (
    <div className="flex flex-col gap-4">
      <CapsuleCard
        build={null}
        items={[...ITEMS, LOOSE]}
        stale={false}
        measure={measure}
        generate={null}
        srcOf={capsuleSrc}
      />
      <CapsuleCard
        build={build(false)}
        items={[...ITEMS, LOOSE]}
        stale
        measure={measure}
        generate={
          <div className="flex flex-wrap items-end justify-between gap-3 rounded-chip border border-line bg-raised p-3">
            <p className="text-xs text-ink-muted">
              La planche peut faire les 6 cases qui manquent depuis le concept choisi.
            </p>
            <LaunchButton
              label="Générer les manquants (6)"
              estimate={estimate(0.24)}
              estimating={false}
              disabledReason={null}
              launching={false}
              confirming={false}
              onRequest={noop}
              onConfirm={noop}
              onCancel={noop}
            />
          </div>
        }
        srcOf={capsuleSrc}
      />
      <CapsuleCard
        build={{
          ...build(true),
          coherence: {
            ...build(true).coherence,
            scores: build(true).coherence.scores.map((s) => ({
              ...s,
              identity: 0.9,
              below: false,
            })),
          },
          manifest_sha256: "9b41d07e5c2a8f3361e0b7d4a9c58f2e17d6b3a0c4e9f8172635a4b3c2d1e0f9",
        }}
        items={COMPLETE_ITEMS}
        stale={false}
        measure={measure}
        generate={null}
        srcOf={capsuleSrc}
      />
      <CapsuleCard
        build={{
          ...build(true),
          coherence: {
            model: null,
            threshold: 0.75,
            reference: "anchors",
            compared_with: [ANCHOR.id],
            scores: [],
          },
          manifest: { ...build(true).manifest, embedding_model: null },
        }}
        items={COMPLETE_ITEMS}
        stale={false}
        measure={
          <LaunchButton
            label="Vérifier la capsule (sans score)"
            estimate={estimate(0)}
            estimating={false}
            disabledReason={null}
            launching={false}
            confirming={false}
            onRequest={noop}
            onConfirm={noop}
            onCancel={noop}
          />
        }
        generate={null}
        srcOf={capsuleSrc}
      />
    </div>
  );
}

// ------------------------------------------------------------------ inbox
const MIRA = asset("asset-mira", 768, 1024);
COLOURS.set(MIRA.id, "#c97a3a|2");

const INBOX: InboxReference[] = [
  {
    item: RIGHT,
    entity: {
      id: "arthur",
      universe_id: "u",
      name: "Arthur Penn",
      slug: "arthur-penn",
      kind: "character",
      lifecycle: "draft",
    },
    anchors: [ANCHOR.asset],
    identity: 0.91,
    below: false,
    threshold: 0.75,
    measured: true,
  },
  {
    item: { ...PROFILE_RIGHT, entity_id: "mira", asset: { ...MIRA, id: "asset-mira-2" } },
    entity: {
      id: "mira",
      universe_id: "u",
      name: "Mira",
      slug: "mira",
      kind: "character",
      lifecycle: "canonical",
    },
    anchors: [MIRA],
    identity: 0.41,
    below: true,
    threshold: 0.75,
    measured: true,
  },
];
COLOURS.set("asset-mira-2", `${STRANGER}|4`);

export function InboxDemo() {
  const [picked, setPicked] = useState<string | null>(null);
  return (
    <div className="flex flex-col gap-4">
      <InboxReferencesView
        items={INBOX}
        picked={picked}
        onPick={setPicked}
        universeSlug={() => undefined}
        busy={false}
        error={null}
        hasMore={false}
        onMore={noop}
        srcOf={capsuleSrc}
        keyboard={false}
        onApprove={noop}
        onAnchor={noop}
        onReject={noop}
      />
      <InboxReferencesView
        items={[]}
        picked={null}
        onPick={noop}
        universeSlug={() => undefined}
        busy={false}
        error={null}
        hasMore={false}
        onMore={noop}
        onApprove={noop}
        onAnchor={noop}
        onReject={noop}
      />
    </div>
  );
}

// ---------------------------------------------------------------- « Ajouter aux références »
const TARGETS: ReferenceTarget[] = [
  { id: "arthur", name: "Arthur", kind: "character" },
  { id: "laverie", name: "La laverie", kind: "location" },
];
const PICTURE = { label: "Image 2/4", src: "" };

/** ST-19: ready for Arthur (a view, its angle, his three approved references); a place's
 * roles; done; an error; an empty universe. */
export function AddReferenceDemo() {
  const approved = [ANCHOR, FRONT, LEFT].map((i) => ({ ...i, status: "approved" as const }));
  return (
    <div className="flex flex-wrap items-start gap-4">
      <AddReferenceForm
        media={PICTURE}
        targets={TARGETS}
        initialEntityId="arthur"
        active={approved}
        srcOf={capsuleSrc}
        pending={false}
        error={null}
        done={null}
        onSubmit={noop}
        onClose={noop}
      />
      <AddReferenceForm
        media={PICTURE}
        targets={TARGETS}
        initialEntityId="laverie"
        active={[]}
        srcOf={capsuleSrc}
        pending={false}
        error={null}
        done={null}
        onSubmit={noop}
        onClose={noop}
      />
      <AddReferenceForm
        media={PICTURE}
        targets={TARGETS}
        initialEntityId="arthur"
        active={[...approved, { ...SMILE, status: "approved" as const }]}
        srcOf={capsuleSrc}
        pending={false}
        error={null}
        done={{ item: { ...SMILE, status: "approved" }, entity: "Arthur" }}
        onSubmit={noop}
        onClose={noop}
      />
      <AddReferenceForm
        media={PICTURE}
        targets={TARGETS}
        initialEntityId="arthur"
        active={approved}
        srcOf={capsuleSrc}
        pending={false}
        error="Seule une personne approuve une référence."
        done={null}
        onSubmit={noop}
        onClose={noop}
      />
      <AddReferenceForm
        media={PICTURE}
        targets={[]}
        active={undefined}
        pending={false}
        error={null}
        done={null}
        onSubmit={noop}
        onClose={noop}
      />
    </div>
  );
}
