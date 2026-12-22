import { describe, expect, it } from "vitest";
import {
  type CanonEntry,
  type ChangeSet,
  canonPhase,
  diffLines,
  entryEpisode,
  episodeLabel,
  episodeOf,
  gapsSentence,
  lintLines,
  proposeBlocked,
} from "./canon-entry";

const ID = "0f9e6a52-6a49-4c1f-9b9b-0c0d0e0f1011";
const SHA = "7c1e2f9a".padEnd(64, "0");

function changeSet(over: Partial<ChangeSet> = {}): ChangeSet {
  return {
    id: "cs1",
    universe_id: "u1",
    branch: "main",
    base_seq: 4,
    author_kind: "human",
    author: "creator@example.com",
    summary: "Canon entry of Arthur Penn (capsule v1)",
    status: "awaiting_approval",
    created_at: "2026-12-20T10:00:00Z",
    decided_at: null,
    validation: { errors: [], conflicts: [], lint: [], approval_reasons: [] },
    ops: [
      {
        subject_id: ID,
        story_pos: 0,
        event: {
          type: "EntityCreated",
          kind: "character",
          slug: "arthur-penn",
          name: "Arthur Penn",
          core: { face: "long", silhouette: "tall", palette: ["#C8A040"] },
        },
      },
      {
        subject_id: ID,
        story_pos: 0,
        event: { type: "SurfaceAttributeSet", attr: "outfit", value: "mustard jumper" },
      },
      {
        subject_id: ID,
        story_pos: 0,
        event: { type: "CapsuleVersionPublished", entity_id: ID, version: 1, manifest_sha256: SHA },
      },
    ],
    ...over,
  };
}

function entry(over: Partial<ChangeSet> = {}): CanonEntry {
  return {
    entity_id: ID,
    change_set: changeSet(over),
    manifest: null,
    manifest_asset_id: null,
    gaps: [],
  };
}

describe("canon phase", () => {
  it("proposes a draft, reviews a pending candidate, and is done in the canon", () => {
    expect(canonPhase("draft", null)).toBe("propose");
    expect(canonPhase("draft", entry({ status: "rejected" }))).toBe("propose");
    expect(canonPhase("candidate", entry())).toBe("review");
    expect(canonPhase("candidate", undefined)).toBe("propose");
    expect(canonPhase("canonical", entry({ status: "applied" }))).toBe("done");
    expect(canonPhase("approved", null)).toBe("done");
  });

  it("asks for a name and an approved reference first", () => {
    expect(proposeBlocked("draft-x7k2pq", 3)).toMatch(/provisoire/);
    expect(proposeBlocked("arthur-penn", 0)).toMatch(/Aucune référence approuvée/);
    expect(proposeBlocked("arthur-penn", 1)).toBeNull();
  });
});

describe("diff card", () => {
  it("reads each op for a person", () => {
    expect(diffLines(changeSet().ops, 9)).toEqual([
      {
        type: "EntityCreated",
        detail: "Personnage · arthur-penn · « Arthur Penn » · noyau (3 attributs)",
      },
      { type: "SurfaceAttributeSet", detail: "Tenue : mustard jumper" },
      { type: "CapsuleVersionPublished", detail: "v1 · 9 références" },
    ]);
    const [, , published] = diffLines(changeSet().ops);
    expect(published!.detail).toBe("v1");
    const outfit = [
      { subject_id: "o1", event: { type: "EntityCreated", kind: "outfit", slug: "s", name: "S" } },
      { event: { type: "CapsuleVersionPublished", entity_id: "o1", version: 1 } },
      { event: { type: "CapsuleVersionPublished", entity_id: "a1", version: 2 } },
      { event: { type: "OutfitChanged", outfit_slug: "s" } },
    ];
    expect(diffLines(outfit, 8, "Arthur").map((l) => l.detail)).toEqual([
      "Tenue · s · « S » · noyau (0 attribut)",
      "v1 · 8 références",
      "v2 de Arthur",
      "Arthur la porte",
    ]);
    expect(diffLines([{ event: { type: "Moved" } }])).toEqual([{ type: "Moved", detail: "" }]);
  });

  it("says when the entry starts in the story", () => {
    expect(episodeOf(0)).toBe(0);
    expect(episodeOf(3 * 2 ** 48 + 5)).toBe(3);
    expect(episodeLabel(0)).toBe("épisode 0 (fondateur)");
    expect(episodeLabel(2)).toBe("épisode 2");
    const later = changeSet({
      ops: [{ story_pos: 40 * 2 ** 48, event: { type: "EntityCreated" } }],
    });
    expect(entryEpisode(later)).toBe(40);
  });
});

describe("lint report", () => {
  it("leads with « Aucun conflit » and lists accepted gaps", () => {
    const cs = changeSet({
      validation: {
        lint: [
          {
            rule_id: "capsule.coverage",
            severity: "low",
            message: "x",
            evidence: "expressions",
            confidence: 1,
            executor: "structured",
            op_index: null,
          },
          {
            rule_id: "R12",
            severity: "medium",
            message: "name close to Archie",
            evidence: "",
            confidence: 1,
            executor: "structured",
            op_index: 0,
          },
        ],
      },
    });
    expect(lintLines(cs)).toEqual([
      { tone: "ok", text: "Aucun conflit" },
      { tone: "warning", text: "Manque accepté : expressions" },
      { tone: "warning", text: "name close to Archie (R12)" },
    ]);
  });

  it("shows errors and conflicts instead", () => {
    const cs = changeSet({
      status: "invalid",
      validation: {
        errors: [{ op_index: 0, code: "slug_taken", message: "slug 'arthur' is taken" }],
        conflicts: [
          { op_index: 0, subject: "arthur", event_id: "e1", seq: 9, type: "EntityCreated" },
        ],
      },
    });
    expect(lintLines(cs)).toEqual([
      { tone: "error", text: "slug 'arthur' is taken" },
      { tone: "error", text: "Conflit : EntityCreated a déjà changé arthur" },
    ]);
  });

  it("puts accepted gaps in a sentence", () => {
    expect(gapsSentence([])).toBeNull();
    expect(gapsSentence(["expressions", "dos"])).toMatch(
      /^La capsule entre sans : expressions, dos\./,
    );
  });
});
