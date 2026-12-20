import { describe, expect, it } from "vitest";
import type { CapsuleItem } from "./capsule";
import type { Generation, GenerationOutput, Model } from "./lab";
import {
  chosenVoice,
  defaultLine,
  designBlocked,
  designModels,
  designs,
  plainText,
  spokenLine,
  voiceIdOf,
  voiceSpec,
} from "./voice";

const model = (patch: Partial<Model>): Model =>
  ({
    backend_id: "fake.audio",
    kind: "voice",
    operators: ["tts", "voice_design"],
    limits: { max_outputs: 3 },
    ...patch,
  }) as unknown as Model;

const FAKE = model({});
const TTS = model({ backend_id: "elevenlabs.tts", operators: ["tts"] });
const DESIGN = model({ backend_id: "elevenlabs.voice-design", operators: ["voice_design"] });
const IMAGE = model({ backend_id: "fake.image", kind: "image", operators: ["generate"] });

const output = (meta: Record<string, unknown>): GenerationOutput =>
  ({ id: "o", index: 0, asset: { id: "a", meta } }) as unknown as GenerationOutput;

describe("voice step", () => {
  it("designs with the first voice model that can, in the catalog's order", () => {
    expect(designModels([IMAGE, TTS, DESIGN, FAKE]).map((m) => m.backend_id)).toEqual([
      "elevenlabs.voice-design",
      "fake.audio",
    ]);
    expect(designModels([IMAGE, TTS])).toEqual([]);
  });

  it("reads a description as the provider's text, a mention by its name", () => {
    expect(
      plainText({
        language: "en",
        segments: [
          { kind: "text", text: "Like " },
          { kind: "mention", label: "Mira", entity: { entity_id: "m", slug: "mira" } },
          { kind: "text", text: "’s brother,\n  but  lower." },
        ],
      }),
    ).toBe("Like Mira’s brother, but lower.");
    expect(plainText({ language: "en", segments: [] })).toBe("");
  });

  it("launches a voice design of three previews speaking the test line", () => {
    expect(voiceSpec(FAKE, "A warm baritone.", "Bonjour.")).toMatchObject({
      media: "audio",
      operator: "voice_design",
      backend_id: "fake.audio",
      prompt: "A warm baritone.",
      params: { text: "Bonjour." },
      n_outputs: 3,
      references: [],
    });
    const small = model({ limits: { max_outputs: 2 } as Model["limits"] });
    expect(voiceSpec(small, "x", "y").n_outputs).toBe(2);
    expect(defaultLine("Arthur Penn")).toMatch(/^Bonjour, je m’appelle Arthur Penn\. /);
    expect(defaultLine("Arthur Penn").length).toBeGreaterThanOrEqual(100);
  });

  it("says why the design cannot start", () => {
    expect(designBlocked(FAKE, "A voice.", "Bonjour.", false)).toBeNull();
    expect(designBlocked(FAKE, "A voice.", "Bonjour.", true)).toMatch(/archivée/);
    expect(designBlocked(null, "A voice.", "Bonjour.", false)).toMatch(/Aucun modèle/);
    expect(designBlocked(FAKE, "", "Bonjour.", false)).toBe("Décrivez la voix.");
    expect(designBlocked(FAKE, "A voice.", "  ", false)).toMatch(/réplique/);
  });

  it("keeps the voice designs of the feed, and reads what each preview says and proposes", () => {
    const feed = [
      { id: "1", media: "audio", operator: "voice_design" },
      { id: "2", media: "audio", operator: "tts" },
      { id: "3", media: "image", operator: "generate" },
    ] as Generation[];
    expect(designs(feed).map((g) => g.id)).toEqual(["1"]);
    const preview = output({ voice: { generated_voice_id: "fake01", text: "Bonjour." } });
    expect([spokenLine(preview), voiceIdOf(preview)]).toEqual(["Bonjour.", "fake01"]);
    expect(voiceIdOf(output({ voice: { voice_id: "v9" } }))).toBe("v9");
    expect([spokenLine(output({})), voiceIdOf(output({}))]).toEqual([null, null]);
  });

  it("finds the entity's voice: its approved voice reference", () => {
    const items = [
      { id: "a", role: "voice", status: "retired" },
      { id: "b", role: "view", status: "approved" },
      { id: "c", role: "voice", status: "approved" },
    ] as CapsuleItem[];
    expect(chosenVoice(items)?.id).toBe("c");
    expect(chosenVoice(items.slice(0, 2))).toBeNull();
  });
});
