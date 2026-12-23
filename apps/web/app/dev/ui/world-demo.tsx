"use client";
/**
 * The story of a universe in /dev/ui (S12, M7-04): its map, what an episode does to the world,
 * and what a proposal changes in the canon. Frozen data.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState } from "react";
import { CanonDiffView } from "@/components/canon/canon-diff";
import { VersionImages } from "@/components/review/version-images";
import { Chronology } from "@/components/world/chronology";
import { StoryMap } from "@/components/world/story-map";
import type { CanonEvent, StoredEvent } from "@/lib/canon";
import type { CanonDiff } from "@/lib/canon-diff";
import {
  type MapEpisode,
  mapNames,
  type MapRow,
  type StoryMap as Story,
  type StoryThread,
} from "@/lib/story-map";
import { asset, fingerprint } from "./lab-demo";

const CLIENT = new QueryClient();
const at = (episode: number, scene = 0) => ({
  episode,
  scene,
  beat: 0,
  shot: 0,
  ir_version: "1" as const,
});
const when = (episode: number, planned = false) => ({ at: at(episode), planned });

const episode = (number: number, title: string, more: Partial<MapEpisode> = {}): MapEpisode => ({
  number,
  id: number ? `ep-${number}` : null,
  title,
  status: "published",
  published: true,
  branch: "main",
  events: 2,
  planned: 0,
  ...more,
});
const COMING = { status: "script_review", published: false, branch: "ep-5", events: 0, planned: 3 };

const who = (id: string, name: string, kind: string) =>
  ({ id, slug: id, name, kind, thumbnail_asset_id: null }) as unknown as MapRow["entity"];
export const MIRA = who("mira", "Mira", "character");
const GUS = who("gus", "Gus", "character");
const LAUNDRY = who("laverie", "La laverie", "location");
const LETTER = who("lettre", "La lettre", "prop");

const thread = (id: string, setup: string, more: Partial<StoryThread>): StoryThread => ({
  thread_id: id,
  setup,
  opened: when(1),
  payoff: null,
  closed: null,
  open: true,
  ...more,
});

const STORY: Story = {
  episodes: [
    episode(0, ""),
    episode(1, "Le séchoir qui rêve"),
    episode(2, "La chaussette"),
    episode(3, "Une lettre tiède"),
    episode(4, "Le code de Gus"),
    episode(5, "La porte", COMING),
  ],
  threads: [
    thread("letter", "Qui a écrit la lettre ?", { opened: when(3) }),
    thread("door", "Où mène le séchoir 2 ?", {
      payoff: "Sur la Lune.",
      closed: when(5, true),
    }),
    thread("code", "Que veut dire le code de Gus ?", {
      opened: when(2),
      payoff: "« Bonne nuit. »",
      closed: when(4),
      open: false,
    }),
  ],
  rows: [
    {
      entity: GUS,
      episodes: [1, 2, 4],
      changes: { 1: 1, 4: 2 },
      versions: [{ version: 1, ...when(0) }],
    },
    {
      entity: MIRA,
      episodes: [1, 2, 3, 4, 5],
      changes: { 1: 1, 3: 2, 5: 1 },
      versions: [
        { version: 1, ...when(0) },
        { version: 2, ...when(4) },
      ],
    },
    {
      entity: LAUNDRY,
      episodes: [1, 2, 3, 4, 5],
      changes: { 1: 1 },
      versions: [{ version: 1, ...when(0) }],
    },
    { entity: LETTER, episodes: [3, 5], changes: { 3: 1 }, versions: [] },
  ],
  facts: { door: "Le séchoir 2 est une porte" },
};

const stored = (id: string, event: unknown, scene: number, more: Partial<StoredEvent> = {}) =>
  ({
    id,
    at: at(5, scene),
    branch: "ep-5",
    subject_id: null,
    superseded_by: null,
    type: (event as CanonEvent).type,
    event,
    ...more,
  }) as unknown as StoredEvent;

const EVENTS: StoredEvent[] = [
  stored(
    "1",
    { type: "FactDeclared", fact_id: "door", statement: "Le séchoir 2 est une porte", truth: true },
    1,
  ),
  stored("2", { type: "KnowledgeGained", character_id: "mira", fact_id: "door", belief: true }, 2, {
    subject_id: "mira",
  }),
  stored("3", { type: "ThreadPaidOff", thread_id: "door", payoff: "Sur la Lune." }, 3),
];

export function StoryDemo() {
  const [selected, setSelected] = useState(5);
  const shown = STORY.episodes.find((e) => e.number === selected)!;
  return (
    <QueryClientProvider client={CLIENT}>
      <div className="flex flex-col gap-8">
        <StoryMap story={STORY} slug="u" selected={selected} onSelect={setSelected} />
        <Chronology
          episode={shown}
          story={STORY}
          names={mapNames(STORY, [])}
          slug="u"
          events={{ data: selected === 5 ? EVENTS : [], error: null }}
        />
      </div>
    </QueryClientProvider>
  );
}

const change = (
  subject: string | null,
  event: unknown,
  before: unknown = null,
  since: number | null = null,
  from = 5,
) =>
  ({
    at: at(from),
    subject_id: subject,
    event,
    before,
    since: since === null ? null : at(since),
  }) as unknown as CanonDiff["changes"][number];

/** What an episode's script changes. */
export const SCRIPT_DIFF: CanonDiff = {
  changes: [
    change(null, {
      type: "FactDeclared",
      fact_id: "f",
      statement: "Une lettre était cachée.",
      truth: true,
    }),
    change("mira", { type: "KnowledgeGained", character_id: "mira", fact_id: "f", belief: true }),
    change(null, { type: "ThreadOpened", thread_id: "t", setup: "Qui a écrit la lettre ?" }),
  ],
  entities: [MIRA],
  facts: { f: "Une lettre était cachée." },
};

/** What someone's next version and a change of their life look like, before and after. */
export const MIRA_DIFF: CanonDiff = {
  changes: [
    change(
      "mira",
      { type: "CapsuleVersionPublished", entity_id: "mira", version: 2, manifest_sha256: "" },
      { type: "CapsuleVersionPublished", entity_id: "mira", version: 1, manifest_sha256: "" },
      0,
    ),
    change(
      "mira",
      { type: "OutfitChanged", outfit_slug: "ciré jaune" },
      { type: "OutfitChanged", outfit_slug: "uniforme" },
      2,
    ),
    change(
      null,
      { type: "ThreadPaidOff", thread_id: "door", payoff: "Sur la Lune." },
      { type: "ThreadOpened", thread_id: "door", setup: "Où mène le séchoir 2 ?" },
      1,
    ),
  ],
  entities: [MIRA],
  facts: {},
};

/** The entry of someone new, with the profile they come with. */
export const ENTRY_DIFF: CanonDiff = {
  changes: [
    change(
      "arthur",
      {
        type: "EntityCreated",
        kind: "character",
        slug: "arthur-penn",
        name: "Arthur Penn",
        description_short: "",
        core: { face: "long, bienveillant, barbe grise", silhouette: "grand et voûté" },
      },
      null,
      null,
      0,
    ),
    change(
      "arthur",
      { type: "SurfaceAttributeSet", attr: "outfit", value: "pull moutarde" },
      null,
      null,
      0,
    ),
  ],
  entities: [who("arthur", "Arthur Penn", "character")],
  facts: {},
};

const COLOURS: Record<string, string> = { cire: "#d8b32c", uniforme: "#5f4426" };
const srcOf = (id: string) => fingerprint(COLOURS[id] ?? "#666", 90, 120, []);

/** The images of a new version, as « À valider » shows them under its sentence. */
export const versionImages = (event: CanonEvent) =>
  event.type === "CapsuleVersionPublished" ? (
    <VersionImages
      added={[asset("cire", 90, 120)]}
      removed={[asset("uniforme", 90, 120)]}
      srcOf={srcOf}
    />
  ) : null;

export function CanonDiffDemo() {
  return (
    <div className="grid gap-8 lg:grid-cols-3">
      <CanonDiffView diff={MIRA_DIFF} of={versionImages} />
      <CanonDiffView diff={ENTRY_DIFF} />
      <CanonDiffView diff={SCRIPT_DIFF} />
    </div>
  );
}
