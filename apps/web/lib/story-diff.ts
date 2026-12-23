/**
 * What a script proposed by Claude changes in the one of the episode (M5-06), beat by beat:
 * ids stay with what they name, so a rewritten line is read next to the one it replaces.
 */
import type { Beat, EntityRef, Line, Story } from "./episode";

export interface LineChange {
  id: string;
  speaker: EntityRef;
  /** null: the line is new. */
  before: string | null;
  /** null: the line is gone. */
  after: string | null;
}

export interface BeatChange {
  id: string;
  /** Number of its scene in the script that holds it. */
  scene: number;
  state: "added" | "removed" | "changed";
  before: string | null;
  after: string | null;
  lines: LineChange[];
}

export interface StoryDiff {
  title: { before: string; after: string } | null;
  beats: BeatChange[];
  /** Beats that stay word for word. */
  same: number;
}

interface Placed {
  scene: number;
  beat: Beat;
}

const placed = (story: Story): Placed[] =>
  story.scenes.flatMap((s, i) => s.beats.map((beat) => ({ scene: i + 1, beat })));

function lineChanges(before: readonly Line[], after: readonly Line[]): LineChange[] {
  const old = new Map(before.map((l) => [l.line_id, l]));
  const kept = new Set(after.map((l) => l.line_id));
  return [
    ...after.flatMap((l) => {
      const was = old.get(l.line_id);
      if (was && was.text === l.text && was.speaker.entity_id === l.speaker.entity_id) return [];
      return [{ id: l.line_id, speaker: l.speaker, before: was?.text ?? null, after: l.text }];
    }),
    ...before
      .filter((l) => !kept.has(l.line_id))
      .map((l) => ({ id: l.line_id, speaker: l.speaker, before: l.text, after: null })),
  ];
}

export function storyDiff(before: Story, after: Story): StoryDiff {
  const old = new Map(placed(before).map((p) => [p.beat.beat_id, p]));
  const now = placed(after);
  const kept = new Set(now.map((p) => p.beat.beat_id));
  const beats: BeatChange[] = [];
  let same = 0;
  for (const { scene, beat } of now) {
    const was = old.get(beat.beat_id);
    const lines = lineChanges(was?.beat.dialogue ?? [], beat.dialogue);
    if (!was) {
      const added = { id: beat.beat_id, scene, state: "added" as const, lines };
      beats.push({ ...added, before: null, after: beat.summary });
    } else if (was.beat.summary !== beat.summary || lines.length > 0) {
      const moved = was.beat.summary !== beat.summary;
      beats.push({
        id: beat.beat_id,
        scene,
        state: "changed",
        before: moved ? was.beat.summary : null,
        after: moved ? beat.summary : null,
        lines,
      });
    } else same += 1;
  }
  for (const { scene, beat } of placed(before)) {
    if (kept.has(beat.beat_id)) continue;
    const gone = { id: beat.beat_id, scene, state: "removed" as const };
    beats.push({ ...gone, before: beat.summary, after: null, lines: [] });
  }
  return {
    title: before.title === after.title ? null : { before: before.title, after: after.title },
    beats,
    same,
  };
}
