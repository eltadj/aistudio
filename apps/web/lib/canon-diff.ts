/**
 * What a proposal changes in the canon (S16, docs/plan.md 17.5; M7-04), grouped by whom it
 * happens to. Pure, so unit-tested.
 */
import type { components } from "@studio/ts-types/api";
import { type CanonEvent, eventSubject, type Names, type StoryTime } from "./canon";

type Schemas = components["schemas"];
export type CanonDiff = Schemas["CanonDiffOut"];
export type CanonChange = Schemas["CanonChangeOut"];
type Entity = CanonDiff["entities"][number];

/** Of a script that brings nothing to the canon. */
export const NO_CHANGE: CanonDiff = { changes: [], entities: [], facts: {} };

export interface ChangeGroup {
  key: string;
  /** Null: a fact, a thread, a correction. */
  who: Entity | null;
  changes: CanonChange[];
}

/** The profile an entity enters the canon with is written in its creation: one line each. */
function spelled(change: CanonChange): CanonChange[] {
  const { event } = change;
  if (event.type !== "EntityCreated") return [change];
  return [
    change,
    ...Object.entries(event.core ?? {}).map(([attr, value]) => ({
      ...change,
      event: { type: "CoreAttributeSet", attr, value } as CanonEvent,
    })),
  ];
}

export function diffGroups(diff: CanonDiff): ChangeGroup[] {
  const people = new Map(diff.entities.map((e) => [e.id, e]));
  const groups = new Map<string, ChangeGroup>();
  for (const change of diff.changes.flatMap(spelled)) {
    // Someone's creation belongs with what is said of them.
    const id =
      change.event.type === "EntityCreated"
        ? change.subject_id
        : eventSubject(change.event, change.subject_id);
    const who = (id && people.get(id)) || null;
    const topic = change.event.type.startsWith("Thread") ? "Thread" : change.event.type;
    const key = who?.id ?? topic;
    const group = groups.get(key) ?? { key, who, changes: [] };
    group.changes.push(change);
    groups.set(key, group);
  }
  return [...groups.values()];
}

/** « depuis l’épisode 3 », « depuis le début ». */
export function sinceText(since: Pick<StoryTime, "episode">): string {
  return since.episode === 0 ? "depuis le début" : `depuis l’épisode ${since.episode}`;
}

export function diffNames(diff: CanonDiff): Names {
  return new Map([
    ...Object.entries(diff.facts),
    ...diff.entities.map((e) => [e.id, e.name] as const),
  ]);
}

/** « à partir de l’épisode 5 »: when the change starts, if it is not the beginning. */
export function startText(diff: CanonDiff): string | null {
  const first = diff.changes[0]?.at.episode ?? 0;
  return first === 0 ? null : `À partir de l’épisode ${first}`;
}
