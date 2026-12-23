import { describe, expect, it } from "vitest";
import { type CanonDiff, diffGroups, diffNames, sinceText, startText } from "./canon-diff";

const at = (episode: number) => ({ episode, scene: 0, beat: 0, shot: 0, ir_version: "1" });
const diff = {
  changes: [
    {
      at: at(5),
      subject_id: "mira",
      event: { type: "OutfitChanged", outfit_slug: "uniform" },
      before: { type: "OutfitChanged", outfit_slug: "raincoat" },
      since: at(2),
    },
    {
      at: at(5),
      subject_id: null,
      event: { type: "ThreadPaidOff", thread_id: "letter", payoff: "Gus." },
      before: { type: "ThreadOpened", thread_id: "letter", setup: "Qui ?" },
      since: at(1),
    },
    {
      at: at(5),
      subject_id: "mira",
      event: { type: "KnowledgeGained", character_id: "mira", fact_id: "door", belief: true },
      before: null,
      since: null,
    },
    {
      at: at(5),
      subject_id: "zoe",
      event: { type: "EntityCreated", kind: "character", name: "Zoé", core: { hair: "roux" } },
      before: null,
      since: null,
    },
  ],
  entities: [
    { id: "mira", slug: "mira", name: "Mira" },
    { id: "zoe", slug: "zoe", name: "Zoé" },
  ],
  facts: { door: "Le séchoir est une porte" },
} as unknown as CanonDiff;

describe("canon diff", () => {
  it("gathers what is said of the same person, what is of no one apart", () => {
    expect(diffGroups(diff).map((g) => [g.who?.name ?? g.key, g.changes.length])).toEqual([
      ["Mira", 2],
      ["Thread", 1],
      ["Zoé", 2], // their creation, then the profile it holds
    ]);
  });

  it("names facts by what they say, and tells since when", () => {
    expect(diffNames(diff).get("door")).toBe("Le séchoir est une porte");
    expect([sinceText(at(0)), sinceText(at(3))]).toEqual(["depuis le début", "depuis l’épisode 3"]);
    expect(startText(diff)).toBe("À partir de l’épisode 5");
    expect(startText({ ...diff, changes: [] })).toBeNull();
  });
});
