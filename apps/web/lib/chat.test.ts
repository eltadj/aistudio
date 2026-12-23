import { describe, expect, it } from "vitest";
import {
  type CardVariant,
  type GenerationCard,
  cardBlockedReason,
  chatAvailable,
  chatKey,
  launchable,
  parseEvents,
  selectionRefs,
  streamError,
} from "./chat";

function variant(patch: Partial<CardVariant> = {}): CardVariant {
  return {
    label: "Pluie",
    prompt_doc: { segments: [{ type: "text", text: "Arthur under the rain" }] },
    spec: { operator: "generate" } as CardVariant["spec"],
    estimated_usd: 0.4,
    problems: [],
    generation_id: null,
    references: [],
    ...patch,
  } as CardVariant;
}

function card(patch: Partial<GenerationCard> = {}): GenerationCard {
  return {
    kind: "generation",
    rationale: "",
    media: "image",
    backend_id: "fake.image",
    model: "fake-image",
    exploration_id: "exp-1",
    variants: [variant()],
    launched_at: null,
    launched_by: null,
    ...patch,
  } as GenerationCard;
}

describe("chat stream", () => {
  it("reads complete events and keeps the one still arriving", () => {
    const { events, rest } = parseEvents(
      'event: message\ndata: {"id":"m1"}\n\nevent: status\ndata: {"state":"thinking"}\n\nevent: mess',
    );
    expect(events).toEqual([
      { event: "message", data: { id: "m1" } },
      { event: "status", data: { state: "thinking" } },
    ]);
    expect(rest).toBe("event: mess");
  });

  it("joins data lines, skips comments, reads CRLF and colons in values", () => {
    const { events, rest } = parseEvents(
      ': keep-alive\r\nevent: error\r\ndata: {"title":"a: b",\r\ndata: "status":409}\r\n\r\n',
    );
    expect(events).toEqual([{ event: "error", data: { title: "a: b", status: 409 } }]);
    expect(rest).toBe("");
  });

  it("an event without a name is a message; a block without data is dropped", () => {
    expect(parseEvents('data: {"a":1}\n\n: ping\n\n').events).toEqual([
      { event: "message", data: { a: 1 } },
    ]);
  });

  it("an error event becomes an error with the problem's status", () => {
    const error = streamError({ status: 422, title: "Réponse invalide", code: "x" });
    expect(error.status).toBe(422);
    expect(streamError("boom").status).toBe(500);
  });
});

describe("chat scope", () => {
  it("answers in the Lab, and in production beside an episode", () => {
    expect(chatAvailable("lab", null)).toBe(true);
    expect(chatAvailable("production", null)).toBe(false);
    expect(chatAvailable("production", "ep")).toBe(true);
    expect(chatAvailable(null, null)).toBe(false);
  });

  it("keeps one conversation per exploration and per episode", () => {
    const lab = { universeId: "u", workspace: "lab" as const, explorationId: "e", episodeId: null };
    expect(chatKey(lab)).toEqual(["chat", "u", "lab", "e", null]);
    const beside = { ...lab, workspace: "production" as const, explorationId: null };
    expect(chatKey({ ...beside, episodeId: "ep" })).toEqual([
      "chat",
      "u",
      "production",
      null,
      "ep",
    ]);
    expect(chatKey(null)).toEqual(["chat", null, null, null, null]);
  });

  it("sends the selection as kinds and ids, in the order picked", () => {
    expect(
      selectionRefs([
        { kind: "output", id: "o2", label: "Image 2/4", thumbUrl: null, ratio: 1 },
        { kind: "entity", id: "e1", label: "Arthur", thumbUrl: null, ratio: null },
      ]),
    ).toEqual([
      { kind: "output", id: "o2" },
      { kind: "entity", id: "e1" },
    ]);
  });
});

describe("generation card", () => {
  it("a variant leaves only with a spec and no blocking problem", () => {
    expect(launchable(variant())).toBe(true);
    expect(launchable(variant({ spec: null }))).toBe(false);
    expect(launchable(variant({ problems: [{ code: "c", message: "m", blocking: false }] }))).toBe(
      true,
    );
    expect(launchable(variant({ problems: [{ code: "c", message: "m", blocking: true }] }))).toBe(
      false,
    );
  });

  it("says why it cannot be launched", () => {
    expect(cardBlockedReason(card())).toBeNull();
    // Asked in the library: launching opens an exploration (ST-22).
    expect(cardBlockedReason(card({ exploration_id: null }))).toBeNull();
    expect(cardBlockedReason(card({ variants: [variant({ spec: null })] }))).toMatch(
      /Aucune variante/,
    );
    // Launched already: nothing blocks it, the button is gone.
    expect(
      cardBlockedReason(card({ exploration_id: null, launched_at: "2026-12-20T10:00:00Z" })),
    ).toBeNull();
  });
});
