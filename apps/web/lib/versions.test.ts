import { describe, expect, it } from "vitest";
import type { Profile } from "./journey";
import {
  type CapsuleVersion,
  changeLine,
  type Lineage,
  type LineageNode,
  lineageLayout,
  nodeCaption,
  profileChanges,
  sinceLabel,
  versionDiff,
} from "./versions";

const version = (n: number, ids: string[], official: string): CapsuleVersion =>
  ({
    version: n,
    items: ids.map((id) => ({
      asset: { id, kind: "image" },
      role: "identity",
      label: id,
      anchor: id === official,
    })),
  }) as unknown as CapsuleVersion;

describe("versionDiff", () => {
  it("says what each version has apart and in common", () => {
    const diff = versionDiff(version(1, ["a", "b", "c"], "a"), version(2, ["a", "c", "d"], "a"));
    expect(diff.onlyA.map((i) => i.asset.id)).toEqual(["b"]);
    expect(diff.onlyB.map((i) => i.asset.id)).toEqual(["d"]);
    expect(diff.both.map((i) => i.asset.id)).toEqual(["a", "c"]);
    expect(diff.official).toBeNull();
  });

  it("gives the two official images when they differ", () => {
    const diff = versionDiff(version(1, ["a", "b"], "a"), version(2, ["a", "b"], "b"));
    expect(diff.official?.a.asset.id).toBe("a");
    expect(diff.official?.b.asset.id).toBe("b");
  });

  it("reads a version whose content is lost as empty", () => {
    const lost = { ...version(1, [], ""), items: null } as CapsuleVersion;
    expect(versionDiff(lost, version(2, ["a"], "a")).onlyB).toHaveLength(1);
  });
});

it("words a change", () => {
  expect(changeLine(2, 1)).toBe("+ 2 références, − 1");
  expect(changeLine(1, 0)).toBe("+ 1 référence");
  expect(changeLine(0, 3)).toBe("− 3 références");
  expect(changeLine(0, 0)).toContain("image officielle");
  expect(sinceLabel({ episode: 0 })).toBe("depuis le début");
  expect(sinceLabel({ episode: 5 })).toBe("à partir de l’épisode 5");
});

it("lists the fields of a profile that changed, with their names on screen", () => {
  const before = {
    kind: "character",
    name: "Arthur",
    logline: "Un veilleur",
    core: { face: "long" },
    surface: { outfit: "pull" },
    palette: ["#111"],
  } as unknown as Profile;
  const after = {
    ...before,
    core: { face: "rond" },
    surface: { outfit: "pull", hair: "gris" },
  } as unknown as Profile;
  expect(profileChanges(before, after)).toEqual([
    { key: "face", label: "Visage", before: "long", after: "rond" },
    { key: "hair", label: "Cheveux", before: "", after: "gris" },
  ]);
  expect(profileChanges(after, after)).toEqual([]);
});

const node = (id: string, depth: number, more: object = {}): LineageNode =>
  ({
    asset: { id, kind: "image" },
    depth,
    generation_id: `g-${id}`,
    used_by: [],
    ...more,
  }) as unknown as LineageNode;

describe("lineageLayout", () => {
  it("puts sources on the left and keeps linked images close", () => {
    const graph = {
      focus: "me",
      nodes: [node("s1", -1), node("s2", -1), node("r1", -2), node("me", 0), node("k", 1)],
      edges: [
        { source: "s1", target: "me", kind: "reference" },
        { source: "s2", target: "me", kind: "edited" },
        { source: "r1", target: "s2", kind: "reference" },
        { source: "me", target: "k", kind: "edited" },
      ],
      truncated: false,
    } as Lineage;
    const layout = lineageLayout(graph);
    const at = Object.fromEntries(
      layout.nodes.map((p) => [p.node.asset.id, [p.column, p.row]] as const),
    );
    expect(at).toEqual({ me: [2, 0], s1: [1, 0], s2: [1, 1], r1: [0, 0], k: [3, 0] });
    expect([layout.columns, layout.rows]).toEqual([4, 2]);
  });

  it("orders a column by where its links are, not by arrival", () => {
    const graph = {
      focus: "me",
      nodes: [node("me", 0), node("a", 1), node("b", 1), node("of-b", 2), node("of-a", 2)],
      edges: [
        { source: "me", target: "a", kind: "reference" },
        { source: "me", target: "b", kind: "reference" },
        { source: "b", target: "of-b", kind: "reference" },
        { source: "a", target: "of-a", kind: "reference" },
      ],
      truncated: false,
    } as Lineage;
    const rows = Object.fromEntries(
      lineageLayout(graph).nodes.map((p) => [p.node.asset.id, p.row] as const),
    );
    expect(rows["of-a"]).toBe(rows.a);
    expect(rows["of-b"]).toBe(rows.b);
  });
});

it("says under an image whose reference it is, else how it came", () => {
  const use = { name: "Arthur", versions: [1, 2] };
  expect(nodeCaption(node("a", 0, { used_by: [use] }))).toBe("Arthur · v2");
  expect(nodeCaption(node("a", 0, { used_by: [{ ...use, versions: [] }] }))).toBe("Arthur");
  expect(nodeCaption(node("a", 0, { generation_id: null }))).toBe("Importée");
  expect(nodeCaption(node("a", 0, { asset: { id: "a", kind: "video" } }))).toBe("Vidéo");
});
