import { describe, expect, it } from "vitest";
import type { Beat, EntityRef, Line, Story } from "./episode";
import { storyDiff } from "./story-diff";

const who = (id: string): EntityRef => ({ ir_version: "1", entity_id: id, slug: id });
const line = (id: string, text: string): Line =>
  ({ line_id: id, speaker: who("gus"), text, delivery: "" }) as Line;
const beat = (id: string, summary: string, ...dialogue: Line[]): Beat =>
  ({ beat_id: id, summary, dialogue, cast: [], purpose: "hook" }) as unknown as Beat;
const story = (title: string, ...scenes: Beat[][]): Story =>
  ({ title, scenes: scenes.map((beats, i) => ({ scene_id: `s${i}`, beats })) }) as unknown as Story;

describe("storyDiff", () => {
  const before = story(
    "La lettre",
    [beat("b1", "Une machine s’arrête."), beat("b2", "Gus approche.", line("l1", "Tu entends ?"))],
    [beat("b3", "La lettre tombe.")],
  );

  it("says nothing of a script that stays the same", () => {
    expect(storyDiff(before, before)).toEqual({ title: null, beats: [], same: 3 });
  });

  it("puts a new line next to the one it replaces", () => {
    const after = story(
      "La lettre",
      [beat("b1", "Une machine s’arrête."), beat("b2", "Gus approche.", line("l1", "Écoute."))],
      [beat("b3", "La lettre tombe.")],
    );
    const { beats, same } = storyDiff(before, after);
    expect(same).toBe(2);
    expect(beats).toEqual([
      {
        id: "b2",
        scene: 1,
        state: "changed",
        before: null,
        after: null,
        lines: [{ id: "l1", speaker: who("gus"), before: "Tu entends ?", after: "Écoute." }],
      },
    ]);
  });

  it("tells what comes, what goes and the new title", () => {
    const after = story("Le silence", [
      beat("b1", "Le tambour ralentit."),
      beat("b9", "Personne.", line("l9", "Allô ?")),
    ]);
    const { title, beats, same } = storyDiff(before, after);
    expect(title).toEqual({ before: "La lettre", after: "Le silence" });
    expect(same).toBe(0);
    expect(beats.map((b) => [b.id, b.state])).toEqual([
      ["b1", "changed"],
      ["b9", "added"],
      ["b2", "removed"],
      ["b3", "removed"],
    ]);
    expect(beats[1]!.lines[0]).toMatchObject({ before: null, after: "Allô ?" });
  });
});
