import { describe, expect, it } from "vitest";
import { mentionKeys, mentionQuery, toMentionEntity, type MentionOut } from "./mentions";

const MIRA: MentionOut = {
  id: "00000000-0000-4000-8000-000000000001",
  universe_id: "00000000-0000-4000-8000-0000000000aa",
  kind: "character",
  slug: "mira",
  name: "Mira",
  lifecycle: "canonical",
  thumbnail_asset_id: "11111111-1111-4111-8111-111111111111",
  summary: "",
};

describe("mentions", () => {
  it("reads the palette's mention mode from a leading @", () => {
    expect(mentionQuery("@mi")).toBe("mi");
    expect(mentionQuery("  @")).toBe("");
    expect(mentionQuery("laverie")).toBeNull();
  });

  it("turns an API mention into a pill entity with its thumbnail URL", () => {
    expect(toMentionEntity(MIRA)).toEqual({
      id: MIRA.id,
      slug: "mira",
      name: "Mira",
      kind: "character",
      lifecycle: "canonical",
      thumbnailUrl: `/api/v1/assets/${MIRA.thumbnail_asset_id}/content`,
      summary: null,
      capsuleVersion: null,
    });
    expect(toMentionEntity({ ...MIRA, thumbnail_asset_id: null }).thumbnailUrl).toBeNull();
    // The seal carries the capsule version in the canon (L1-10).
    expect(toMentionEntity({ ...MIRA, capsule_version: 2 }).capsuleVersion).toBe(2);
  });

  it("keys every query under mentions, searches case-insensitively", () => {
    expect(mentionKeys.search("u", " Mi ")).toEqual(["mentions", "u", "search", "mi"]);
    expect(mentionKeys.entity("u", MIRA.id).slice(0, 1)).toEqual(mentionKeys.all);
  });
});
