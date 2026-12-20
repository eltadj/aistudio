/**
 * Mentions (docs/plan.md 17.13, U1-06): what the `@` picker, the ⌘K palette and the pills
 * read. `GET /mentions` answers both a typed query and a lookup by id; a pill always asks
 * for the entity's current name, so a rename shows everywhere without touching prompts.
 */
import type { components } from "@studio/ts-types/api";
import type { MentionEntity } from "@/components/studio/mention-pill";
import { assetContentUrl } from "./browser-api";

export type MentionOut = components["schemas"]["MentionOut"];

export function toMentionEntity(m: MentionOut): MentionEntity {
  return {
    id: m.id,
    slug: m.slug,
    name: m.name,
    kind: m.kind,
    lifecycle: m.lifecycle,
    capsuleVersion: m.capsule_version ?? null,
    thumbnailUrl: m.thumbnail_asset_id ? assetContentUrl(m.thumbnail_asset_id) : null,
    summary: m.summary || null,
  };
}

/** Query keys: every mention query sits under ["mentions"], invalidated by `entity.updated`. */
export const mentionKeys = {
  all: ["mentions"] as const,
  search: (universeId: string, query: string) =>
    ["mentions", universeId, "search", query.trim().toLowerCase()] as const,
  entity: (universeId: string, id: string) => ["mentions", universeId, "entity", id] as const,
};

/** The text after the trigger: "@mi" → "mi" (the palette's mention mode). */
export function mentionQuery(input: string): string | null {
  const trimmed = input.trimStart();
  return trimmed.startsWith("@") ? trimmed.slice(1) : null;
}
