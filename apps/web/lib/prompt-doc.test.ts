import type { JSONContent } from "@tiptap/core";
import type { PromptDoc } from "@studio/ts-types/ir";
import { describe, expect, it } from "vitest";
import {
  fromPromptDoc,
  isEmptyPrompt,
  mentionedIds,
  normalizeSegments,
  toApiPromptDoc,
  toPromptDoc,
} from "./prompt-doc";

const MIRA = "00000000-0000-4000-8000-000000000001";
const GUS = "00000000-0000-4000-8000-000000000002";
const IMAGE = "11111111-1111-4111-8111-111111111111";

const PROMPT: PromptDoc = {
  language: "fr",
  segments: [
    { kind: "text", text: "le frère de " },
    { kind: "mention", entity: { entity_id: MIRA, slug: "mira" }, label: "Mira" },
    { kind: "text", text: " pose comme " },
    { kind: "ref", asset_id: IMAGE },
    { kind: "text", text: "\n\navec " },
    { kind: "mention", entity: { entity_id: GUS, slug: "gus" }, label: "Gus" },
  ],
};

const EDITOR: JSONContent = {
  type: "doc",
  content: [
    {
      type: "paragraph",
      content: [
        { type: "text", text: "le frère de " },
        { type: "mention", attrs: { id: MIRA, label: "Mira", slug: "mira" } },
        { type: "text", text: " pose comme " },
        { type: "promptRef", attrs: { assetId: IMAGE } },
      ],
    },
    { type: "paragraph" },
    {
      type: "paragraph",
      content: [
        { type: "text", text: "avec " },
        { type: "mention", attrs: { id: GUS, label: "Gus", slug: "gus" } },
      ],
    },
  ],
};

describe("PromptDoc ↔ editor", () => {
  it("turns the editor's document into a PromptDoc bound to entity ids", () => {
    expect(toPromptDoc(EDITOR, "fr")).toEqual(PROMPT);
  });

  it("turns a PromptDoc into the editor's document", () => {
    expect(fromPromptDoc(PROMPT)).toEqual(EDITOR);
  });

  it("round-trips both ways", () => {
    expect(toPromptDoc(fromPromptDoc(PROMPT), "fr")).toEqual(PROMPT);
    expect(fromPromptDoc(toPromptDoc(EDITOR))).toEqual(EDITOR);
  });

  it("keeps a mention as a mention, never as @Name text", () => {
    const doc = toPromptDoc(EDITOR);
    const json = JSON.stringify(doc);
    expect(json).not.toContain("@Mira");
    expect(mentionedIds(doc)).toEqual([MIRA, GUS]);
  });

  it("merges texts, drops empty ones and fills in kinds", () => {
    expect(
      normalizeSegments([
        { text: "a" },
        { kind: "text", text: "" },
        { kind: "text", text: "b" },
        { kind: "mention", entity: { entity_id: MIRA, slug: "mira", ir_version: "1" }, label: "M" },
      ]),
    ).toEqual([
      { kind: "text", text: "ab" },
      { kind: "mention", entity: { entity_id: MIRA, slug: "mira" }, label: "M" },
    ]);
  });

  it("gives a blank prompt no segment", () => {
    const blank = toPromptDoc({
      type: "doc",
      content: [
        { type: "paragraph", content: [{ type: "text", text: "  " }] },
        { type: "paragraph" },
      ],
    });
    expect(blank).toEqual({ segments: [], language: "en" });
    expect(isEmptyPrompt(blank)).toBe(true);
    expect(fromPromptDoc(blank)).toEqual({ type: "doc", content: [{ type: "paragraph" }] });
  });

  it("stamps every object with the IR version for the API", () => {
    const api = toApiPromptDoc(PROMPT);
    expect(api.ir_version).toBe("1");
    expect(api.segments.every((s) => s.ir_version === "1")).toBe(true);
    expect(api.segments[1]).toEqual({
      ir_version: "1",
      kind: "mention",
      entity: { ir_version: "1", entity_id: MIRA, slug: "mira" },
      label: "Mira",
    });
    expect(toApiPromptDoc({ segments: [] }).language).toBe("en");
  });
});
