import { describe, expect, it } from "vitest";
import {
  conditionLabel,
  describeEvent,
  episodeRange,
  episodeStops,
  stateRows,
  storyTimeLabel,
  type CanonEvent,
  type EntityState,
  eventSubject,
  tellEvent,
} from "./canon";

const at = (episode: number, scene = 1) => ({
  at: { episode, scene, beat: 0, shot: 0, ir_version: "1" as const },
});

describe("canon labels", () => {
  it("labels conditions with body part and side", () => {
    expect(conditionLabel({ condition: "bandage", body_part: "hand", side: "left" })).toBe(
      "bandage (hand, gauche)",
    );
    expect(conditionLabel({ condition: "tired", body_part: "", side: "none" })).toBe("tired");
  });

  it("labels story time", () => {
    expect(storyTimeLabel({ episode: 12, scene: 3, beat: 0, shot: 0 })).toBe("ép. 12 · sc. 3");
    expect(storyTimeLabel({ episode: 0, scene: 0, beat: 0, shot: 0 })).toBe("ép. 0");
  });

  it("derives slider stops from the history", () => {
    const history = [at(12, 3), at(1), at(9), at(1, 2)];
    expect(episodeStops(history)).toEqual([1, 9, 12]);
    expect(episodeRange(history)).toEqual([0, 12]);
    expect(episodeRange([])).toEqual([0, 1]);
  });

  it("describes events with names", () => {
    const names = new Map([["loc-1", "Laverie"]]);
    const moved = { type: "Moved", location_id: "loc-1", mark: null } as CanonEvent;
    expect(describeEvent(moved, names)).toBe("Va à Laverie");
    const bandage = {
      type: "ConditionChanged",
      condition: "bandage",
      body_part: "hand",
      side: "left",
      active: true,
      visible: true,
    } as CanonEvent;
    expect(describeEvent(bandage)).toBe("Condition ajoutée : bandage (hand, gauche)");
    expect(
      describeEvent({ type: "OutfitChanged", outfit_slug: "yellow-raincoat" } as CanonEvent),
    ).toBe("Tenue : yellow raincoat");
    const created = {
      type: "EntityCreated",
      kind: "character",
      slug: "mira",
      name: "Mira",
      core: {},
    };
    expect(describeEvent(created as CanonEvent)).toBe("Création : Mira");
    const capsule = {
      type: "CapsuleVersionPublished",
      entity_id: "ent-mira",
      version: 2,
      manifest_sha256: "a".repeat(64),
    } as CanonEvent;
    expect(describeEvent(capsule, new Map([["ent-mira", "Mira"]]))).toBe(
      "Nouvelle version de ses références (v2)",
    );
  });

  it("lists state rows", () => {
    const state = {
      entity_id: "mira",
      outfit: "yellow-raincoat",
      location_id: "loc-1",
      mark: null,
      conditions: [],
    } as unknown as EntityState;
    expect(stateRows(state, new Map([["loc-1", "Laverie"]]))).toEqual([
      ["Tenue", "yellow-raincoat"],
      ["Lieu", "Laverie"],
    ]);
  });

  it("tells whom an event happens to", () => {
    const names = new Map([
      ["mira", "Mira"],
      ["gus", "Gus"],
      ["laundry", "la laverie"],
      ["secret", "Le séchoir 7 est une porte"],
    ]);
    const tell = (event: object, subject?: string) =>
      tellEvent(event as CanonEvent, names, subject);
    expect(tell({ type: "Moved", location_id: "laundry", mark: null }, "mira")).toBe(
      "Mira va à la laverie",
    );
    expect(
      tell({ type: "KnowledgeGained", character_id: "gus", fact_id: "secret", belief: true }),
    ).toBe("Gus apprend : Le séchoir 7 est une porte");
    expect(tell({ type: "SurfaceAttributeSet", attr: "hair", value: "roux" }, "mira")).toBe(
      "Mira · Cheveux : roux",
    );
    expect(
      tell({ type: "RelationshipChanged", a: "mira", b: "gus", kind: "trust", value: -0.5 }),
    ).toBe("Mira · Avec Gus, trust : −0,5");
    expect(tell({ type: "ThreadOpened", thread_id: "t", setup: "Qui ?" })).toBe(
      "Fil ouvert : Qui ?",
    );
    // Creating someone says their name.
    const created = { type: "EntityCreated", name: "Mira" } as CanonEvent;
    expect(eventSubject(created, "mira")).toBeNull();
  });
});
