import { describe, expect, it } from "vitest";
import { catchUp, promptText, referencesDiff, settingsDiff, settleOn, wordDiff } from "./compare";
import type { GenerationSpec, Model } from "./lab";

describe("the words that change", () => {
  it("keeps what is common, marks what left and what came", () => {
    expect(wordDiff("a red hat at night", "a blue hat at dawn")).toEqual([
      { text: "a", side: "both" },
      { text: "red", side: "a" },
      { text: "blue", side: "b" },
      { text: "hat at", side: "both" },
      { text: "night", side: "a" },
      { text: "dawn", side: "b" },
    ]);
    expect(wordDiff("same  words", "same words")).toEqual([{ text: "same words", side: "both" }]);
    expect(wordDiff("", "new")).toEqual([{ text: "new", side: "b" }]);
  });

  it("shows two very long texts whole instead of freezing", () => {
    const long = "mot ".repeat(1600);
    expect(wordDiff(long, `${long}fin`).map((p) => p.side)).toEqual(["a", "b"]);
  });

  it("reads mentions by their name, then the instruction", () => {
    const doc = {
      segments: [
        { kind: "mention", label: "Mira" },
        { kind: "text", text: " walks" },
      ],
    } as unknown as Parameters<typeof promptText>[0];
    expect(promptText(doc, { prompt: "@Image1 walks", instruction: "slowly" })).toBe(
      "@Mira walks slowly",
    );
    expect(promptText(null, { prompt: "@Image1 walks", instruction: "" })).toBe("@Image1 walks");
  });
});

describe("references and settings", () => {
  const ref = (asset_id: string, label: string) => ({ item: { asset_id, label, media: "image" } });
  const spec = (over: object) =>
    ({
      references: [],
      params: {},
      n_outputs: 1,
      backend_id: "m",
      ...over,
    }) as unknown as GenerationSpec;

  it("compares references by their image", () => {
    const diff = referencesDiff(
      spec({ references: [ref("1", "Mira, face"), ref("2", "Mira, profil")] }),
      spec({ references: [ref("1", "autre nom")], source_asset_id: "3" }),
    );
    expect(diff.onlyA.map((r) => r.label)).toEqual(["Mira, profil"]);
    expect(diff.onlyB.map((r) => r.label)).toEqual(["image de départ"]);
    expect(diff.both).toBe(1);
  });

  it("names the settings as the picker does, never an internal one", () => {
    const models = [
      { backend_id: "m", label: "Modèle M", params: [{ name: "ratio", label: "Format" }] },
      { backend_id: "n", label: "Modèle N", params: [] },
    ] as unknown as Model[];
    expect(
      settingsDiff(
        spec({ params: { ratio: "9:16", seed: 1, internal: "x" } }),
        spec({ backend_id: "n", params: { seed: 1 } }),
        models,
      ),
    ).toEqual([
      { label: "Modèle", a: "Modèle M", b: "Modèle N" },
      { label: "Format", a: "9:16", b: "—" },
    ]);
  });
});

describe("two videos on one clock", () => {
  it("leaves half a frame alone, nudges a small gap, jumps a large one", () => {
    expect(catchUp(1, 1.01, 24)).toEqual({ rate: 1, jump: false });
    expect(catchUp(1.1, 1, 24).rate).toBeCloseTo(1.1);
    expect(catchUp(1, 1.08, 24).rate).toBeCloseTo(0.92);
    expect(catchUp(2, 1, 24)).toEqual({ rate: 1, jump: true });
  });

  it("stops on the middle of a frame, the last one at the latest", () => {
    expect(settleOn(1, 24, 4)).toBeCloseTo(24.5 / 24);
    expect(settleOn(9, 24, 4)).toBeCloseTo(95.5 / 24);
  });
});
