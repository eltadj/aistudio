"use client";

import { LineageGraph } from "@/components/lab/lineage-graph";
import { ProfileRevisions, VersionsView } from "@/components/library/versions";
import type {
  CapsuleVersion,
  CapsuleVersions,
  Lineage,
  ProfileRevision,
  VersionItem,
} from "@/lib/versions";
import { asset, AT, fingerprint } from "./lab-demo";

const COLOURS: Record<string, string> = {
  face: "#a8743c",
  profil: "#8a5a2e",
  dos: "#5f4426",
  cire: "#d8b32c",
  scene: "#2f4a63",
  pluie: "#3c5f7d",
  plan: "#28384a",
  lieu: "#46586a",
};
const WIDE = ["scene", "pluie", "plan", "lieu"];
const size = (id: string): [number, number] => (WIDE.includes(id) ? [160, 90] : [90, 120]);
const srcOf = (id: string) => fingerprint(COLOURS[id] ?? "#666", ...size(id), []);
const pic = (id: string) => asset(id, ...size(id));
/** Fifteen minutes after everything was made. */
const NOW = Date.parse(AT) + 15 * 60_000;
const noop = () => {};

const item = (id: string, role: VersionItem["role"] = "identity"): VersionItem =>
  ({ asset: pic(id), role, label: id, anchor: id === "face" }) as VersionItem;

function version(n: number, episode: number, items: VersionItem[], in_force = false) {
  return {
    version: n,
    manifest_sha256: String(n).repeat(64),
    branch: "main",
    since: { episode, scene: 0 },
    published_at: AT,
    in_force,
    items,
  } as unknown as CapsuleVersion;
}

const V1 = version(1, 0, [item("face"), item("profil"), item("dos")]);
const V2 = version(2, 5, [item("face"), item("profil"), item("cire", "outfit")], true);
const arthur = { id: "arthur", name: "Arthur", lifecycle: "canonical" };

const DATA = {
  versions: [V1, V2],
  working: { changed: true, added: [pic("dos")], removed: [pic("cire")] },
  pending: null,
} as unknown as CapsuleVersions;
const PENDING = {
  versions: [{ ...V1, in_force: true }],
  working: { changed: true, added: [pic("cire")], removed: [] },
  pending: { id: "cs", author_kind: "agent", ops: [{ story_pos: 3 * 2 ** 48 }] },
} as unknown as CapsuleVersions;

const profile = (revision: number, source: string, core: object, surface: object) =>
  ({
    id: `r${revision}`,
    revision,
    source,
    created_at: AT,
    profile: { kind: "character", name: "Arthur", logline: "Un veilleur", core, surface },
  }) as unknown as ProfileRevision;
const REVISIONS = [
  profile(3, "human:x", { face: "long, barbe grise" }, { outfit: "pull moutarde" }),
  profile(2, "agent:art-director", { face: "long" }, { outfit: "pull moutarde" }),
  profile(1, "human:x", { face: "long" }, {}),
];

const node = (id: string, depth: number, used: object[] = [], made = true) => ({
  asset: pic(id),
  depth,
  generation_id: made ? `g-${id}` : null,
  prompt: null,
  used_by: used,
});
const GRAPH = {
  focus: "scene",
  nodes: [
    node("face", -1, [{ name: "Arthur", versions: [1, 2] }]),
    node("lieu", -1, [], false),
    node("scene", 0),
    node("pluie", 1),
    node("plan", 2),
  ],
  edges: [
    { source: "face", target: "scene", kind: "reference" },
    { source: "lieu", target: "scene", kind: "reference" },
    { source: "scene", target: "pluie", kind: "edited" },
    { source: "pluie", target: "plan", kind: "reference" },
  ],
  truncated: false,
} as unknown as Lineage;
const ALONE = { ...GRAPH, nodes: [node("scene", 0)], edges: [] } as unknown as Lineage;

export function VersionsDemo() {
  const calls = { onPublish: noop, onApprove: noop, onReject: noop, onRestore: noop };
  return (
    <div className="flex flex-col gap-10">
      <VersionsView entity={arthur} data={DATA} now={NOW} srcOf={srcOf} {...calls} />
      <VersionsView entity={arthur} data={PENDING} now={NOW} srcOf={srcOf} {...calls} />
      <VersionsView
        entity={{ ...arthur, name: "Zoé", lifecycle: "draft" }}
        data={{ ...DATA, versions: [] }}
        now={NOW}
        {...calls}
      />
      <ProfileRevisions revisions={REVISIONS} draft now={NOW} onRestore={noop} />
    </div>
  );
}

export function LineageDemo() {
  return (
    <div className="flex flex-col gap-6">
      <LineageGraph graph={GRAPH} srcOf={srcOf} />
      <LineageGraph graph={ALONE} srcOf={srcOf} />
    </div>
  );
}
