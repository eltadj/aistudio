/**
 * `PromptDoc` (docs/plan.md 9, ADR 0004) and the prompt editor's document (TipTap JSON).
 *
 * A mention is a node bound to an entity id, never "@Name" text; its `label` is the name at
 * the time of typing (the pill shows the current name). Paragraphs become "\n" in text
 * segments, and back. Both directions are pure, so the round trip is tested without a DOM.
 */
import type { components } from "@studio/ts-types/api";
import type { JSONContent } from "@tiptap/core";
import type { MentionSegment, PromptDoc, RefSegment, TextSegment } from "@studio/ts-types/ir";

/** The API's `PromptDoc`: openapi-typescript makes every defaulted field required. */
export type ApiPromptDoc = components["schemas"]["PromptDoc"];

export type Segment = TextSegment | MentionSegment | RefSegment;
/** A segment whose `kind` is set (optional in the generated types: Pydantic fills it in). */
export type KindedSegment =
  | (TextSegment & { kind: "text" })
  | (MentionSegment & { kind: "mention" })
  | (RefSegment & { kind: "ref" });

/** Node names of the editor schema. */
export const MENTION_NODE = "mention";
export const REF_NODE = "promptRef";

export interface MentionAttrs {
  id: string;
  label: string;
  slug: string;
}

function pushText(segments: KindedSegment[], text: string) {
  if (!text) return;
  const last = segments[segments.length - 1];
  if (last && last.kind === "text") {
    segments[segments.length - 1] = { kind: "text", text: last.text + text };
  } else {
    segments.push({ kind: "text", text });
  }
}

/** Same document, adjacent texts merged, empty texts dropped, `kind` always set. */
export function normalizeSegments(segments: readonly Segment[]): KindedSegment[] {
  const out: KindedSegment[] = [];
  for (const segment of segments) {
    switch (segment.kind ?? "text") {
      case "text":
        pushText(out, (segment as TextSegment).text);
        break;
      case "mention": {
        const m = segment as MentionSegment;
        out.push({
          kind: "mention",
          entity: { entity_id: m.entity.entity_id, slug: m.entity.slug },
          label: m.label,
        });
        break;
      }
      case "ref":
        out.push({ kind: "ref", asset_id: (segment as RefSegment).asset_id });
        break;
    }
  }
  // A prompt of blanks only has no segment (studio_core.ir.PromptDoc refuses it).
  return out.every((s) => s.kind === "text" && !s.text.trim()) ? [] : out;
}

export function emptyPromptDoc(language = "en"): PromptDoc {
  return { segments: [], language };
}

/** The editor's document as a `PromptDoc`. */
export function toPromptDoc(doc: JSONContent, language = "en"): PromptDoc {
  const segments: KindedSegment[] = [];
  (doc.content ?? []).forEach((block, index) => {
    if (index > 0) pushText(segments, "\n");
    for (const node of block.content ?? []) {
      if (node.type === "text") {
        pushText(segments, node.text ?? "");
      } else if (node.type === MENTION_NODE) {
        const attrs = node.attrs as MentionAttrs;
        segments.push({
          kind: "mention",
          entity: { entity_id: attrs.id, slug: attrs.slug },
          label: attrs.label,
        });
      } else if (node.type === REF_NODE) {
        segments.push({ kind: "ref", asset_id: String(node.attrs?.assetId) });
      }
    }
  });
  return { segments: normalizeSegments(segments), language };
}

/** A `PromptDoc` as the editor's document. */
export function fromPromptDoc(prompt: PromptDoc): JSONContent {
  const paragraphs: JSONContent[][] = [[]];
  for (const segment of normalizeSegments(prompt.segments ?? [])) {
    const current = () => paragraphs[paragraphs.length - 1]!;
    if (segment.kind === "text") {
      segment.text.split("\n").forEach((part, i) => {
        if (i > 0) paragraphs.push([]);
        if (part) current().push({ type: "text", text: part });
      });
    } else if (segment.kind === "mention") {
      const attrs: MentionAttrs = {
        id: segment.entity.entity_id,
        label: segment.label,
        slug: segment.entity.slug,
      };
      current().push({ type: MENTION_NODE, attrs });
    } else {
      current().push({ type: REF_NODE, attrs: { assetId: segment.asset_id } });
    }
  }
  return {
    type: "doc",
    content: paragraphs.map((content) =>
      content.length ? { type: "paragraph", content } : { type: "paragraph" },
    ),
  };
}

/** Mentioned entity ids, first mention first, without duplicates. */
export function mentionedIds(prompt: PromptDoc): string[] {
  const ids = (prompt.segments ?? [])
    .filter((s): s is MentionSegment => s.kind === "mention")
    .map((s) => s.entity.entity_id);
  return [...new Set(ids)];
}

export function isEmptyPrompt(prompt: PromptDoc): boolean {
  return normalizeSegments(prompt.segments ?? []).length === 0;
}

/** A `PromptDoc` with every default written out, as the API's request types want it. */
export function toApiPromptDoc(prompt: PromptDoc): ApiPromptDoc {
  const v = "1" as const;
  return {
    ir_version: v,
    language: prompt.language ?? "en",
    segments: normalizeSegments(prompt.segments ?? []).map((s) => {
      switch (s.kind) {
        case "text":
          return { ir_version: v, kind: "text", text: s.text };
        case "mention":
          return {
            ir_version: v,
            kind: "mention",
            entity: { ir_version: v, entity_id: s.entity.entity_id, slug: s.entity.slug },
            label: s.label,
          };
        case "ref":
          return { ir_version: v, kind: "ref", asset_id: s.asset_id };
      }
    }),
  };
}
