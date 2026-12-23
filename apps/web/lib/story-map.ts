/**
 * The map of a universe's story (S12, docs/plan.md 17.5; M7-04): one column per episode, a bar
 * per thread from where it opens to where it closes, a row per character, place or prop.
 * Pure, so unit-tested.
 */
import type { components } from "@studio/ts-types/api";
import type { Names } from "./canon";

type Schemas = components["schemas"];
export type StoryMap = Schemas["StoryMapOut"];
export type MapEpisode = Schemas["MapEpisodeOut"];
export type StoryThread = Schemas["ThreadOut"];
export type MapRow = Schemas["MapRowOut"];

/** Rows of the map, under a heading that says what they are. */
export const MAP_GROUPS: readonly { label: string; kinds: readonly string[] }[] = [
  { label: "Personnages", kinds: ["character", "creature", "faction"] },
  { label: "Lieux", kinds: ["location"] },
  { label: "Accessoires", kinds: ["prop"] },
];

export function mapGroups(rows: readonly MapRow[]) {
  return MAP_GROUPS.map((g) => ({
    label: g.label,
    rows: rows.filter((r) => g.kinds.includes(r.entity.kind)),
  })).filter((g) => g.rows.length > 0);
}

export function columnLabel(episode: Pick<MapEpisode, "number">): string {
  return episode.number === 0 ? "Avant" : `Ép. ${episode.number}`;
}

export function episodeHeading(episode: Pick<MapEpisode, "number" | "title">): string {
  if (episode.number === 0) return "Avant le premier épisode";
  return `Épisode ${episode.number}${episode.title ? ` · ${episode.title}` : ""}`;
}

/** Where a thread is drawn, as indices of the columns. An open one runs to the last. */
export interface ThreadSpan {
  from: number;
  to: number;
  /** From there on, it is only foreseen: an episode not published opens or closes it. */
  planned: { opens: boolean; closes: boolean };
}

export function threadSpan(thread: StoryThread, episodes: readonly MapEpisode[]): ThreadSpan {
  const column = (n: number) => episodes.findIndex((e) => e.number === n);
  const closed = thread.closed;
  return {
    from: Math.max(0, column(thread.opened.at.episode)),
    to: closed ? column(closed.at.episode) : episodes.length - 1,
    planned: { opens: thread.opened.planned, closes: closed?.planned ?? false },
  };
}

/** « ouvert à l’épisode 1 », « ouvert à l’épisode 1, se ferme dans l’épisode 14 ». */
export function threadStory(thread: StoryThread): string {
  const at = (n: number) => (n === 0 ? "avant le premier épisode" : `à l’épisode ${n}`);
  const opened = `${thread.opened.planned ? "s’ouvre" : "ouvert"} ${at(thread.opened.at.episode)}`;
  if (!thread.closed) return opened;
  const closes = `${thread.closed.planned ? "se ferme" : "fermé"} ${at(thread.closed.at.episode)}`;
  return `${opened}, ${closes}`;
}

export function openThreadsLabel(threads: readonly StoryThread[]): string {
  const n = threads.filter((t) => t.open).length;
  if (n === 0) return "Aucun fil ouvert";
  return n === 1 ? "1 fil ouvert" : `${n} fils ouverts`;
}

export interface MapCell {
  here: boolean;
  changes: number;
  /** The version of its references that starts there. */
  version: MapRow["versions"][number] | null;
}

export function cellOf(row: MapRow, episode: number): MapCell {
  return {
    here: row.episodes.includes(episode),
    changes: row.changes[String(episode)] ?? 0,
    version: row.versions.filter((v) => v.at.episode === episode).at(-1) ?? null,
  };
}

/** What a cell shows, in words: for a pointer, a keyboard and a screen reader. */
export function cellText(row: MapRow, episode: MapEpisode): string | null {
  const { here, changes, version } = cellOf(row, episode.number);
  const said = [
    changes > 0 ? `${changes} changement${changes > 1 ? "s" : ""}` : here ? "présent" : null,
    version ? `version ${version.version} de ses références` : null,
  ].filter(Boolean);
  return said.length ? `${row.entity.name}, ${columnLabel(episode)} : ${said.join(", ")}` : null;
}

/** The episode read first: the last one of the canon where something happens, else the last. */
export function openingEpisode(episodes: readonly MapEpisode[]): number | null {
  const told = episodes.filter((e) => e.events > 0);
  return (told.at(-1) ?? episodes.at(-1))?.number ?? null;
}

/** id → name of all that the map and its events speak of; a fact by what it says. */
export function mapNames(
  story: StoryMap,
  entities: readonly { id: string; name: string }[],
): Names {
  return new Map([
    ...Object.entries(story.facts),
    ...entities.map((e) => [e.id, e.name] as const),
    ...story.rows.map((r) => [r.entity.id, r.entity.name] as const),
  ]);
}
