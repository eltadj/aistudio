import { describe, expect, it } from "vitest";
import { suggestions } from "./copilot";

const image = { kind: "output", media: "image" } as const;

describe("suggestions", () => {
  it("speaks of the character or of the place shown", () => {
    expect(suggestions({ items: [image], subject: "character" })).toEqual(
      expect.arrayContaining(["Change sa veste", "Montre-le de profil", "Anime cette image"]),
    );
    expect(suggestions({ items: [image], subject: "location" })[0]).toBe(
      "Crée une autre version de ce lieu",
    );
    expect(suggestions({ items: [image], subject: null })).toContain("Change la lumière");
  });

  it("compares several images and modifies no video", () => {
    expect(suggestions({ items: [image, image], subject: "character" })[0]).toBe(
      "Compare ces images",
    );
    const video = suggestions({
      items: [{ kind: "output", media: "video" }],
      subject: "character",
    });
    expect(video).not.toContain("Change sa veste");
  });

  it("starts from nothing when there is nothing to look at", () => {
    expect(suggestions({ items: [], subject: "character" })).toContain("Propose 3 variantes");
    expect(
      suggestions({ items: [{ kind: "output", media: "audio" }], subject: "character" }),
    ).toContain("Propose 3 variantes");
  });
});
