import { describe, expect, it } from "vitest";
import { lookLine, parseOutfit, withOutfit } from "./wardrobe";

const look = { worn: false, since: null, images: 0, lifecycle: "draft" };
const at = (episode: number) => ({ ir_version: "1" as const, episode, scene: 0, beat: 0, shot: 0 });

describe("the wardrobe", () => {
  it("says where an outfit stands", () => {
    expect(lookLine(look)).toBe("En préparation dans le Lab");
    expect(lookLine({ ...look, lifecycle: "candidate" })).toBe("Attend votre décision");
    expect(lookLine({ ...look, images: 2 })).toBe("Approuvée");
    expect(lookLine({ ...look, since: at(0) })).toBe("Depuis le début de l’histoire");
    expect(lookLine({ ...look, since: at(5), worn: true })).toBe(
      "À partir de l’épisode 5 · portée",
    );
  });

  it("opens a composer on a look", () => {
    expect(parseOutfit("?outfit=abc:raincoat")).toEqual({ abc: "raincoat" });
    expect(parseOutfit("?outfit=abc")).toEqual({});
    expect(parseOutfit("")).toEqual({});
  });

  it("changes one entity's look; the usual one needs no entry", () => {
    expect(withOutfit({ a: "x" }, "b", "y")).toEqual({ a: "x", b: "y" });
    expect(withOutfit({ a: "x", b: "y" }, "a", null)).toEqual({ b: "y" });
  });
});
