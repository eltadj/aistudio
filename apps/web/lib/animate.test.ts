import { describe, expect, it } from "vitest";
import { ANIMATE_TEXT, animatePrompt, parseAnimate, withAnimate } from "./animate";

const ID = "0b6f3c1e-1d2a-4c55-9a39-5f1d2a6b7c01";

describe("« Animer cette image »", () => {
  it("starts the prompt with the image, then a movement to rewrite", () => {
    expect(animatePrompt(ID)).toEqual({
      segments: [
        { kind: "ref", asset_id: ID },
        { kind: "text", text: ANIMATE_TEXT },
      ],
      language: "fr",
    });
  });

  it("keeps the choice in the URL, next to the gallery's own keys", () => {
    expect(withAnimate("state=kept&step=4", ID)).toBe(`?state=kept&step=4&animate=${ID}`);
    expect(withAnimate(`state=kept&animate=${ID}`, null)).toBe("?state=kept");
    expect(withAnimate(`animate=${ID}`, null)).toBe("");
    expect(parseAnimate(new URLSearchParams(`animate=${ID}`))).toBe(ID);
    expect(parseAnimate(new URLSearchParams("animate=../etc"))).toBeNull();
    expect(parseAnimate(new URLSearchParams(""))).toBeNull();
  });
});
