"use client";
/**
 * Steps 13 and 14, Canon, in /dev/ui (L1-10): a draft still to name; a draft ready again after
 * a proposal was taken back; a change set proposed by an agent, waiting for approval, with an
 * accepted gap; the entity in the canon with its seal. Then the toasts. Frozen data.
 */
import { useState } from "react";
import { CanonStepView } from "@/components/lab/journey/canon-step";
import { ToastList } from "@/components/ui/toaster";
import type { CanonEntry, CanonPhase, ChangeSet } from "@/lib/canon-entry";
import type { Lifecycle } from "@/lib/lifecycle";

const noop = () => {};
const ID = "6f1d2c3b-0000-4000-8000-00000000a001";
const SHA = "7c1e2f9a0b4d4e6f8a1b2c3d4e5f60718293a4b5c6d7e8f90123456789abcdef";
const REFERENCES = 9;

export const OPS: ChangeSet["ops"] = [
  {
    subject_id: ID,
    story_pos: 0,
    event: {
      type: "EntityCreated",
      kind: "character",
      slug: "arthur-penn",
      name: "Arthur Penn",
      core: {
        face: "long, kind, grey stubble",
        silhouette: "tall and stooped",
        proportions: "long arms",
        palette: ["#C8A040", "#3A3A48"],
      },
    },
  },
  {
    subject_id: ID,
    story_pos: 0,
    event: { type: "SurfaceAttributeSet", attr: "outfit", value: "pull moutarde" },
  },
  {
    subject_id: ID,
    story_pos: 0,
    event: { type: "CapsuleVersionPublished", entity_id: ID, version: 1, manifest_sha256: SHA },
  },
];

function entry(change: Partial<ChangeSet>, gaps: string[] = []): CanonEntry {
  return {
    entity_id: ID,
    manifest: {
      ir_version: "1",
      entity: { ir_version: "1", entity_id: ID, slug: "arthur-penn" },
      version: 1,
      items: Array.from({ length: REFERENCES }, (_, i) => ({
        ir_version: "1" as const,
        asset_id: `asset-${i}`,
        sha256: SHA,
        media: "image" as const,
        role: "identity" as const,
        entity: null,
        label: `Arthur ${i}`,
        reason: "",
      })),
      anchors: [],
      voice_asset_id: null,
      voice_settings: {},
      embedding_model: "fingerprint",
    },
    manifest_asset_id: "manifest",
    gaps,
    change_set: {
      id: "cs-demo",
      universe_id: "u",
      branch: "main",
      base_seq: 12,
      author_kind: "human",
      author: "creator@example.com",
      summary: "Canon entry of Arthur Penn (capsule v1)",
      ops: OPS,
      status: "awaiting_approval",
      validation: { errors: [], conflicts: [], lint: [], approval_reasons: [] },
      created_at: "2026-12-20T10:00:00Z",
      decided_at: null,
      ...change,
    },
  };
}

const PROPOSED = entry(
  {
    author_kind: "agent",
    author: "agent:art-director",
    validation: {
      errors: [],
      conflicts: [],
      approval_reasons: ["op 0 brings arthur-penn into the canon"],
      lint: [
        {
          rule_id: "capsule.coverage",
          severity: "low",
          message: "the capsule has no Expressions yet",
          evidence: "Expressions",
          confidence: 1,
          executor: "structured",
          op_index: null,
        },
        {
          rule_id: "names.close",
          severity: "low",
          message: "nom proche de « Archie »",
          evidence: "",
          confidence: 1,
          executor: "structured",
          op_index: 0,
        },
      ],
    },
  },
  ["Expressions"],
);

function Demo({
  name = "Arthur Penn",
  phase,
  lifecycle,
  current = null,
  blocked = null,
  capsuleVersion = null,
}: {
  name?: string;
  phase: CanonPhase;
  lifecycle: Lifecycle;
  current?: CanonEntry | null;
  blocked?: string | null;
  capsuleVersion?: number | null;
}) {
  const [episode, setEpisode] = useState(0);
  return (
    <CanonStepView
      name={name}
      phase={phase}
      lifecycle={lifecycle}
      entry={current}
      references={blocked ? 0 : REFERENCES}
      blocked={blocked}
      episode={episode}
      onEpisode={setEpisode}
      capsuleVersion={capsuleVersion}
      busy={null}
      error={null}
      disabled={false}
      sheetHref="#canon-done"
      onPropose={noop}
      onApprove={noop}
      onReject={noop}
      onEdit={noop}
      onExperiment={noop}
      onTestVideo={noop}
      onBack={noop}
    />
  );
}

export function CanonStepDemo() {
  return (
    <div className="grid gap-4 xl:grid-cols-2">
      <div data-testid="canon-demo-blocked">
        <Demo
          name="Nouveau personnage"
          phase="propose"
          lifecycle="draft"
          blocked="Son identifiant est encore provisoire : donnez-lui un nom dans sa fiche."
        />
      </div>
      <div data-testid="canon-demo-again">
        <Demo phase="propose" lifecycle="draft" current={entry({ status: "rejected" })} />
      </div>
      <div data-testid="canon-demo-review">
        <Demo phase="review" lifecycle="candidate" current={PROPOSED} />
      </div>
      <div data-testid="canon-demo-done">
        <Demo
          phase="done"
          lifecycle="canonical"
          current={entry({ status: "applied" })}
          capsuleVersion={1}
        />
      </div>
    </div>
  );
}

export function ToastDemo() {
  return (
    <div data-testid="toast-demo" className="w-80">
      <ToastList
        toasts={[
          { id: 1, message: "Arthur Penn est au canon", tone: "success" },
          { id: 2, message: "La laverie attend votre validation", tone: "info" },
        ]}
        onDismiss={noop}
      />
    </div>
  );
}
