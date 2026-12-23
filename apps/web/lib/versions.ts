/**
 * Versions and lineage (docs/plan.md 17.5, S9; L2-05): what two versions of a capsule have in
 * common, what a profile revision changed, and where each media of a lineage graph is drawn.
 * Pure, so unit-tested.
 */
import type { components } from "@studio/ts-types/api";
import { assetContentUrl } from "./browser-api";
import { fieldLabel, type Profile } from "./journey";
import { ALL_FIELDS } from "./journey-words";
import type { MediaItem } from "./media";
import { REF_ROLE_LABELS } from "./refs";

type Schemas = components["schemas"];
export type CapsuleVersions = Schemas["CapsuleVersionsOut"];
export type CapsuleVersion = Schemas["CapsuleVersionOut"];
export type VersionItem = Schemas["VersionItemOut"];
export type ProfileRevision = Schemas["ProfileRevisionOut"];
export type Lineage = Schemas["LineageOut"];
export type LineageNode = Schemas["LineageNodeOut"];

type Asset = Schemas["AssetOut"];

const PLAYABLE = ["image", "video", "audio"] as const;

export function assetMedia(asset: Asset, label: string): MediaItem {
  return {
    id: asset.id,
    assetId: asset.id,
    kind: PLAYABLE.find((k) => k === asset.kind) ?? "image",
    label,
    src: assetContentUrl(asset.id),
    thumbSrc: asset.thumbnail_asset_id ? assetContentUrl(asset.thumbnail_asset_id) : null,
    width: asset.width ?? null,
    height: asset.height ?? null,
    durationMs: asset.duration_ms ?? null,
    fps: asset.fps ?? null,
    mime: asset.mime,
    bytes: asset.bytes,
    sha256: asset.sha256,
  };
}

/** « Officielle · v2 », « Tenue · v2 »: what a reference is for, and in which version. */
export function itemLabel(item: VersionItem, version: number): string {
  const role = item.anchor ? "officielle" : REF_ROLE_LABELS[item.role];
  return `${role.charAt(0).toUpperCase()}${role.slice(1)} · v${version}`;
}

/** The official image of a version: the face it gives. */
export function officialOf(version: CapsuleVersion): VersionItem | null {
  return (version.items ?? []).find((i) => i.anchor) ?? null;
}

/** « à partir de l’épisode 5 », « depuis le début ». */
export function sinceLabel(since: { episode: number }): string {
  return since.episode === 0 ? "depuis le début" : `à partir de l’épisode ${since.episode}`;
}

export interface VersionDiff {
  onlyA: VersionItem[];
  onlyB: VersionItem[];
  both: VersionItem[];
  /** The official image of each, when they differ: what to look at first. */
  official: { a: VersionItem; b: VersionItem } | null;
}

export function versionDiff(a: CapsuleVersion, b: CapsuleVersion): VersionDiff {
  const inA = new Set((a.items ?? []).map((i) => i.asset.id));
  const inB = new Set((b.items ?? []).map((i) => i.asset.id));
  const faces = [a, b].map((v) => (v.items ?? []).find((i) => i.anchor));
  const [first, second] = faces;
  return {
    onlyA: (a.items ?? []).filter((i) => !inB.has(i.asset.id)),
    onlyB: (b.items ?? []).filter((i) => !inA.has(i.asset.id)),
    both: (b.items ?? []).filter((i) => inA.has(i.asset.id)),
    official:
      first && second && first.asset.id !== second.asset.id ? { a: first, b: second } : null,
  };
}

/** « + 2 références, − 1 »: a version against the one before it. */
export function changeLine(added: number, removed: number): string {
  const parts: string[] = [];
  if (added > 0) parts.push(`+ ${added} référence${added > 1 ? "s" : ""}`);
  if (removed > 0)
    parts.push(`− ${removed}${parts.length ? "" : ` référence${removed > 1 ? "s" : ""}`}`);
  return parts.length ? parts.join(", ") : "mêmes images, autre choix de l’image officielle";
}

export interface FieldChange {
  key: string;
  label: string;
  before: string;
  after: string;
}

/** What a revision of the profile says differently from the one before it (none: the first). */
export function profileChanges(before: Profile | null, after: Profile): FieldChange[] {
  const rows = (p: Profile | null): Map<string, string> => {
    const out = new Map<string, string>();
    if (!p) return out;
    out.set("name", p.name);
    out.set("logline", p.logline ?? "");
    for (const [k, v] of Object.entries({ ...p.core, ...p.surface })) out.set(k, String(v ?? ""));
    out.set("palette", (p.palette ?? []).join(", "));
    return out;
  };
  const [then, now] = [rows(before), rows(after)];
  const label = (key: string) =>
    ({ name: "Nom", logline: "En une phrase", palette: "Couleurs" })[key] ??
    fieldLabel(ALL_FIELDS, key);
  return [...new Set([...then.keys(), ...now.keys()])]
    .filter((key) => (then.get(key) ?? "") !== (now.get(key) ?? ""))
    .map((key) => ({
      key,
      label: label(key),
      before: then.get(key) ?? "",
      after: now.get(key) ?? "",
    }));
}

/** Who wrote a revision: « vous », « Claude ». */
export function authorLabel(source: string): string {
  return source.startsWith("agent:") ? "Claude" : "à la main";
}

// ------------------------------------------------------------------ lineage
export interface PlacedNode {
  node: LineageNode;
  column: number;
  row: number;
}

export interface LineageLayout {
  nodes: PlacedNode[];
  columns: number;
  rows: number;
}

/**
 * One column per depth, sources on the left. In a column, a media stands near what it is
 * linked to in the column drawn before it, so the lines cross as little as possible. Columns
 * are drawn from the media asked about outwards, on both sides.
 */
export function lineageLayout(graph: Lineage): LineageLayout {
  const depths = [...new Set(graph.nodes.map((n) => n.depth))].sort((a, b) => a - b);
  const rowOf = new Map<string, number>();
  const neighbours = new Map<string, string[]>();
  for (const e of graph.edges) {
    neighbours.set(e.source, [...(neighbours.get(e.source) ?? []), e.target]);
    neighbours.set(e.target, [...(neighbours.get(e.target) ?? []), e.source]);
  }
  const placed: PlacedNode[] = [];
  const outwards = [...depths].sort((a, b) => Math.abs(a) - Math.abs(b) || a - b);
  for (const depth of outwards) {
    const weight = (n: LineageNode) => {
      const rows = (neighbours.get(n.asset.id) ?? []).flatMap((id) => rowOf.get(id) ?? []);
      return rows.length ? rows.reduce((s, r) => s + r, 0) / rows.length : Infinity;
    };
    const column = graph.nodes
      .filter((n) => n.depth === depth)
      .map((n, i) => ({ n, i, w: weight(n) }))
      .sort((a, b) => (a.w === b.w ? a.i - b.i : a.w - b.w));
    column.forEach(({ n }, row) => {
      rowOf.set(n.asset.id, row);
      placed.push({ node: n, column: depths.indexOf(depth), row });
    });
  }
  return {
    nodes: placed,
    columns: depths.length,
    rows: Math.max(1, ...depths.map((d) => graph.nodes.filter((n) => n.depth === d).length)),
  };
}

/** Under a node: the entity it is a reference of (with its version), else how it was made. */
export function nodeCaption(node: LineageNode): string {
  const use = node.used_by[0];
  if (use) {
    const last = use.versions.at(-1);
    return last ? `${use.name} · v${last}` : use.name;
  }
  if (!node.generation_id) return "Importée";
  return node.asset.kind === "video" ? "Vidéo" : node.asset.kind === "audio" ? "Voix" : "Image";
}
