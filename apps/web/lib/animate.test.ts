import { describe, expect, it } from "vitest";
import { ANIMATE_TEXT, animatePrompt, framedLike, parseAnimate, withAnimate } from "./animate";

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

  it("keeps the frame of the image: a wide one starts a wide video", () => {
    const params = [
      { name: "duration", values: null },
      { name: "ratio", values: ["9:16", "16:9", "1:1", "4:3"] },
    ] as unknown as Parameters<typeof framedLike>[0];
    expect(framedLike(params, { width: 1376, height: 768 })).toEqual({ ratio: "16:9" });
    expect(framedLike(params, { width: 832, height: 1216 })).toEqual({ ratio: "9:16" });
    expect(framedLike(params, { width: 1024, height: 1000 })).toEqual({ ratio: "1:1" });
    expect(framedLike(params, { width: null, height: null })).toEqual({});
    const sizes = [{ name: "size", values: ["832x1216", "1216x832"] }] as unknown as typeof params;
    expect(framedLike(sizes, { width: 1920, height: 1080 })).toEqual({ size: "1216x832" });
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
