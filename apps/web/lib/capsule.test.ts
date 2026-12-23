import { describe, expect, it } from "vitest";
import {
  addReferenceRequest,
  addRoles,
  type CapsuleBuild,
  type CapsuleCheck,
  type CapsuleItem,
  REJECT_REASONS,
  anchorsOf,
  coverage,
  currentItem,
  differing,
  flagged,
  formatScore,
  groupByRole,
  missingCount,
  missingRequest,
  neighbour,
  nextCandidate,
  outsideChecklist,
  proposable,
  referenceLabel,
  reviewKey,
  reviewQueue,
  scoreOf,
  shortSha,
  staleBuild,
} from "./capsule";

let n = 0;
function item(patch: Partial<CapsuleItem> = {}): CapsuleItem {
  n += 1;
  const id = patch.id ?? `item-${n}`;
  return {
    id,
    entity_id: "e",
    role: "view",
    status: "candidate",
    is_anchor: false,
    tags: [],
    view_yaw: null,
    view_pitch: null,
    outfit_slug: null,
    embedding_model: null,
    attrs: { ir_version: "1" },
    source_output_id: null,
    from_take: null,
    approved_at: null,
    created_at: `2026-12-19T09:${String(n).padStart(2, "0")}:00Z`,
    asset: {
      id: `asset-${id}`,
      sha256: "0".repeat(64),
      kind: "image",
      mime: "image/png",
      bytes: 1,
      width: 768,
      height: 1024,
      duration_ms: null,
      fps: null,
      thumbnail_asset_id: null,
      meta: {},
      created_at: "2026-12-19T09:00:00Z",
    },
    ...patch,
  };
}

const view = (yaw: number, patch: Partial<CapsuleItem> = {}) =>
  item({ view_yaw: yaw, attrs: { ir_version: "1", view_yaw: yaw }, ...patch });

describe("references by role", () => {
  it("orders the groups, puts the views around the character and leaves retired ones out", () => {
    const back = view(-180, { id: "back" });
    const right = view(45, { id: "right" });
    const front = view(0, { id: "front" });
    const left = view(-45, { id: "left" });
    const anchor = item({ id: "anchor", role: "anchor", status: "approved", is_anchor: true });
    const smile = item({
      id: "smile",
      role: "expression",
      attrs: { ir_version: "1", expression: "sourire" },
    });
    const gone = view(90, { id: "gone", status: "retired" });
    const groups = groupByRole([smile, back, right, gone, front, anchor, left]);
    expect(groups.map((g) => [g.role, g.label, g.items.map((i) => i.id)])).toEqual([
      ["anchor", "Référence officielle", ["anchor"]],
      ["view", "Vues", ["front", "left", "right", "back"]],
      ["expression", "Expressions", ["smile"]],
    ]);
  });

  it("names a reference by role, angle, expression and outfit", () => {
    expect(referenceLabel(view(-45))).toBe("Vue · Trois-quarts gauche");
    expect(referenceLabel(view(0, { is_anchor: true, status: "approved" }))).toBe(
      "Officielle · Face",
    );
    expect(
      referenceLabel(
        item({
          role: "expression",
          attrs: { ir_version: "1", expression: "sourire" },
          outfit_slug: "ciré",
        }),
      ),
    ).toBe("Expression · sourire · ciré");
  });

  it("lists the approved anchors only", () => {
    const a = item({ role: "anchor", status: "approved", is_anchor: true });
    const marked = view(0, { status: "approved", is_anchor: true });
    const waiting = item({ role: "anchor" });
    expect(anchorsOf([waiting, a, marked]).map((i) => i.id)).toEqual([marked.id, a.id]);
  });
});

describe("review queue", () => {
  const anchor = item({ id: "q-anchor", role: "anchor", status: "approved", is_anchor: true });
  const front = view(0, { id: "q-front" });
  const left = view(-45, { id: "q-left", status: "approved" });
  const right = view(45, { id: "q-right" });
  const items = [right, left, front, anchor];

  it("walks the candidates in board order", () => {
    expect(reviewQueue(items).map((i) => i.id)).toEqual(["q-front", "q-right"]);
  });

  it("shows the picked reference, else the first candidate", () => {
    expect(currentItem(items, null)?.id).toBe("q-front");
    expect(currentItem(items, "q-left")?.id).toBe("q-left");
    expect(currentItem(items, "unknown")?.id).toBe("q-front");
    expect(currentItem([left], null)?.id).toBe("q-left");
    expect(currentItem([], null)).toBeNull();
  });

  it("moves through every live reference with J and K", () => {
    expect(neighbour(items, "q-anchor", 1)).toBe("q-front");
    expect(neighbour(items, "q-front", 1)).toBe("q-left");
    expect(neighbour(items, "q-right", 1)).toBeNull();
    expect(neighbour(items, "q-anchor", -1)).toBeNull();
  });

  it("goes to the next candidate after a decision, else the one before", () => {
    expect(nextCandidate(items, "q-front")).toBe("q-right");
    expect(nextCandidate(items, "q-right")).toBe("q-front");
    expect(nextCandidate([front], "q-front")).toBeNull();
  });
});

describe("keys", () => {
  it("maps J, K, A, Maj A and R", () => {
    expect(reviewKey({ key: "j", shiftKey: false }, false)).toEqual({ kind: "next" });
    expect(reviewKey({ key: "K", shiftKey: false }, false)).toEqual({ kind: "previous" });
    expect(reviewKey({ key: "a", shiftKey: false }, false)).toEqual({ kind: "approve" });
    expect(reviewKey({ key: "A", shiftKey: true }, false)).toEqual({ kind: "anchor" });
    expect(reviewKey({ key: "r", shiftKey: false }, false)).toEqual({ kind: "reject" });
    expect(reviewKey({ key: "x", shiftKey: false }, false)).toBeNull();
  });

  it("picks a reason with 1 to 9 while rejecting, cancels with Escape", () => {
    expect(REJECT_REASONS).toHaveLength(9);
    expect(reviewKey({ key: "1", shiftKey: false }, true)).toEqual({
      kind: "reason",
      reason: "Identité différente",
    });
    expect(reviewKey({ key: "9", shiftKey: false }, true)).toEqual({
      kind: "reason",
      reason: "Doublon",
    });
    expect(reviewKey({ key: "1", shiftKey: false }, false)).toBeNull();
    expect(reviewKey({ key: "0", shiftKey: false }, true)).toBeNull();
    expect(reviewKey({ key: "Escape", shiftKey: false }, true)).toEqual({ kind: "cancel" });
  });
});

describe("proposals", () => {
  const output = (id: string, state: "new" | "kept" | "rejected", assetId = `a-${id}`) => ({
    id,
    state,
    asset: { id: assetId } as CapsuleItem["asset"],
  });

  it("keeps the outputs not rejected and not already references, retired ones included", () => {
    const items = [
      item({ source_output_id: "o2" }),
      item({ source_output_id: "o3", status: "retired" }),
      item({ asset: { ...item().asset, id: "a-shared" } }),
    ];
    const outputs = [
      output("o1", "new"),
      output("o2", "kept"),
      output("o3", "kept"),
      output("o4", "rejected"),
      output("o5", "kept", "a-shared"),
      output("o6", "kept"),
    ];
    expect(proposable(outputs, items).map((o) => o.id)).toEqual(["o1", "o6"]);
  });
});

function check(patch: Partial<CapsuleCheck>): CapsuleCheck {
  return {
    key: "views",
    label: "Vues",
    required: true,
    needed: 0,
    covered: 0,
    ok: false,
    sheet_set: null,
    slots: [],
    ...patch,
  };
}

const slot = (key: string, covered_by: string | null = null) => ({ key, label: key, covered_by });

describe("checklist", () => {
  it("asks the sheet for the missing cells, as many as each line still needs", () => {
    const checks = [
      check({ key: "anchor", needed: 1 }),
      check({
        key: "views",
        sheet_set: "views",
        needed: 3,
        covered: 1,
        slots: [slot("front", "x"), slot("left"), slot("back")],
      }),
      check({
        key: "expressions",
        sheet_set: "expressions",
        required: false,
        needed: 2,
        covered: 1,
        slots: [slot("neutre", "y"), slot("sourire"), slot("colère"), slot("peur")],
      }),
      check({
        key: "done",
        sheet_set: "poses",
        ok: true,
        needed: 1,
        covered: 1,
        slots: [slot("a")],
      }),
    ];
    const request = missingRequest(checks);
    expect(request).toEqual([
      { set: "views", extra: [], only: ["left", "back"] },
      { set: "expressions", extra: [], only: ["sourire"] },
    ]);
    expect(missingCount(request)).toBe(3);
    expect(missingRequest([check({ ok: true })])).toEqual([]);
  });

  it("says which approved references fill no checklist line", () => {
    const front = item({ id: "front", status: "approved", view_yaw: 0 });
    const anchor = item({ id: "anchor", status: "approved", role: "anchor", is_anchor: true });
    const voice = item({ id: "voice", status: "approved", role: "voice" });
    const loose = item({ id: "loose", status: "approved" });
    const candidate = item({ id: "cand" });
    const build = {
      checks: [
        check({ key: "anchor" }),
        check({ key: "views", slots: [slot("front", "front"), slot("back")] }),
        check({ key: "voice" }),
      ],
    };
    expect([...outsideChecklist(build, [front, anchor, voice, loose, candidate])]).toEqual([
      "loose",
    ]);
    expect([...outsideChecklist({ checks: [] }, [front, voice])]).toEqual(["front", "voice"]);
  });

  it("shows coverage capped at what is needed", () => {
    expect(coverage({ covered: 2, needed: 6 })).toBe("2/6");
    expect(coverage({ covered: 7, needed: 4 })).toBe("4/4");
  });
});

describe("identity", () => {
  const build = {
    coherence: {
      model: "fake-fingerprint",
      threshold: 0.75,
      reference: "anchors" as const,
      compared_with: [],
      scores: [
        { item_id: "a", identity: 0.93, below: false },
        { item_id: "b", identity: 0.12, below: true },
        { item_id: "c", identity: 0.4, below: true },
      ],
    },
  };

  it("finds an item's score and lists the flagged ones, lowest first", () => {
    expect(scoreOf(build, "a")).toEqual({ identity: 0.93, below: false });
    expect(scoreOf(build, "z")).toBeNull();
    expect(scoreOf(null, "a")).toBeNull();
    expect(flagged(build)).toEqual([
      { item_id: "b", identity: 0.12 },
      { item_id: "c", identity: 0.4 },
    ]);
  });

  it("formats scores and hashes for display", () => {
    expect(formatScore(0.9)).toBe("0,90");
    expect(shortSha("3f2a" + "0".repeat(56) + "9c01")).toBe("3f2a…9c01");
  });
});

describe("stale build", () => {
  const anchor = view(0, { status: "approved", is_anchor: true });
  const left = view(-45, { status: "approved" });
  const manifest = (assets: string[], anchors: string[]) =>
    ({
      manifest: {
        items: assets.map((asset_id) => ({ asset_id })),
        anchors,
      },
    }) as unknown as Pick<CapsuleBuild, "manifest">;

  it("holds while the approved references are those of the manifest", () => {
    const build = manifest([anchor.asset.id, left.asset.id], [anchor.asset.id]);
    expect(staleBuild(build, [anchor, left, view(45)])).toBe(false);
    expect(staleBuild(build, [anchor])).toBe(true);
    expect(staleBuild(build, [anchor, { ...left, is_anchor: true }])).toBe(true);
    expect(staleBuild(build, [anchor, left, item({ role: "negative", status: "approved" })])).toBe(
      false,
    );
  });
});

describe("differing (ST-17)", () => {
  it("keeps the aspects Claude saw differ, in its order", () => {
    const aspects = [
      { aspect: "face", verdict: "same", note: "" },
      { aspect: "hair", verdict: "differs", note: "plus courts" },
      { aspect: "clothes", verdict: "unclear", note: "" },
      { aspect: "style", verdict: "differs", note: "trait plus épais" },
    ] as const;
    expect(differing({ aspects: [...aspects] }).map((a) => a.aspect)).toEqual(["hair", "style"]);
    expect(differing({ aspects: [] })).toEqual([]);
  });
});

describe("« Ajouter aux références » (ST-19)", () => {
  it("offers the roles of the entity's kind, the usual one first", () => {
    expect(addRoles("character").map((r) => r.role)[0]).toBe("view");
    expect(addRoles("location").map((r) => r.label)).toContain("Plan du lieu");
    expect(addRoles("prop").some((r) => r.role === "expression")).toBe(false);
  });

  it("promotes a Lab output and adds any other image, approving both, with what the role asks", () => {
    const choice = { entityId: "e1", role: "view" as const, yaw: 45, expression: "joy" };
    expect(addReferenceRequest({ assetId: "a1", outputId: "o1" }, choice)).toEqual({
      kind: "output",
      outputId: "o1",
      body: {
        entity_id: "e1",
        role: "view",
        attrs: { ir_version: "1", view_yaw: 45 },
        approve: true,
      },
    });
    expect(
      addReferenceRequest({ assetId: "a1" }, { ...choice, role: "expression", yaw: null }),
    ).toEqual({
      kind: "asset",
      entityId: "e1",
      body: {
        asset_id: "a1",
        role: "expression",
        attrs: { ir_version: "1", expression: "joy" },
        approve: true,
      },
    });
    expect(
      addReferenceRequest({ assetId: "a1" }, { ...choice, role: "detail" }).body.attrs,
    ).toBeNull();
  });
});
