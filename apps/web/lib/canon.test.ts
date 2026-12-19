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
    ).toBe("Tenue : yellow-raincoat");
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
      "Capsule de Mira : version 2",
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
});
