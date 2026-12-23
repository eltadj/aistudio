import { describe, expect, it } from "vitest";
import {
  cellOf,
  cellText,
  columnLabel,
  episodeHeading,
  mapGroups,
  type MapEpisode,
  type MapRow,
  openThreadsLabel,
  openingEpisode,
  type StoryThread,
  threadSpan,
  threadStory,
} from "./story-map";

const at = (episode: number) => ({ episode, scene: 0, beat: 0, shot: 0, ir_version: "1" as const });
const episode = (number: number, more: Partial<MapEpisode> = {}): MapEpisode => ({
  number,
  id: null,
  title: "",
  status: null,
  published: true,
  branch: "main",
  events: 1,
  planned: 0,
  ...more,
});
const EPISODES = [
  episode(0),
  episode(1),
  episode(12),
  episode(14, { published: false, branch: "ep-14", events: 0, planned: 2 }),
];
const thread = (more: Partial<StoryThread> = {}): StoryThread => ({
  thread_id: "letter",
  setup: "Qui a écrit la lettre ?",
  opened: { at: at(1), planned: false },
  payoff: null,
  closed: null,
  open: true,
  ...more,
});
const row = {
  entity: { id: "mira", name: "Mira", kind: "character" },
  episodes: [1, 12],
  changes: { 12: 2 },
  versions: [
    { version: 1, at: at(0), planned: false },
    { version: 2, at: at(12), planned: false },
  ],
} as unknown as MapRow;

describe("story map", () => {
  it("draws an open thread to the last episode, a closed one to where it closes", () => {
    expect(threadSpan(thread(), EPISODES)).toEqual({
      from: 1,
      to: 3,
      planned: { opens: false, closes: false },
    });
    const closing = thread({ closed: { at: at(14), planned: true }, payoff: "Gus." });
    expect(threadSpan(closing, EPISODES)).toMatchObject({ to: 3, planned: { closes: true } });
    expect(threadStory(closing)).toBe("ouvert à l’épisode 1, se ferme à l’épisode 14");
    const closed = thread({ closed: { at: at(12), planned: false }, open: false });
    expect(threadSpan(closed, EPISODES)).toMatchObject({ from: 1, to: 2 });
    expect(threadStory(closed)).toBe("ouvert à l’épisode 1, fermé à l’épisode 12");
    expect(openThreadsLabel([thread(), closing, closed])).toBe("2 fils ouverts");
    expect(openThreadsLabel([closed])).toBe("Aucun fil ouvert");
  });

  it("says what a cell shows", () => {
    expect(cellOf(row, 12)).toMatchObject({ here: true, changes: 2, version: { version: 2 } });
    expect(cellText(row, EPISODES[2]!)).toBe(
      "Mira, Ép. 12 : 2 changements, version 2 de ses références",
    );
    expect(cellText(row, EPISODES[1]!)).toBe("Mira, Ép. 1 : présent");
    expect(cellText(row, EPISODES[3]!)).toBeNull();
  });

  it("opens on the last episode of the canon", () => {
    expect(openingEpisode(EPISODES)).toBe(12);
    expect(openingEpisode([episode(3, { events: 0 })])).toBe(3);
    expect(openingEpisode([])).toBeNull();
    expect(EPISODES.map(columnLabel)).toEqual(["Avant", "Ép. 1", "Ép. 12", "Ép. 14"]);
    expect(episodeHeading(episode(12, { title: "La lettre" }))).toBe("Épisode 12 · La lettre");
  });

  it("groups rows by what they are, without empty groups", () => {
    expect(mapGroups([row]).map((g) => [g.label, g.rows.length])).toEqual([["Personnages", 1]]);
  });
});
