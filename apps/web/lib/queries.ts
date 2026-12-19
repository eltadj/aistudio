"use client";
/** TanStack Query hooks over the generated client (docs/plan.md, section 17). */
import { keepPreviousData, useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { browserApi, unwrap } from "@/lib/browser-api";
import { mentionKeys, toMentionEntity } from "@/lib/mentions";

const PAGE = 200; // the API's maximum page size

export function useUniverses() {
  return useQuery({
    queryKey: ["universes"],
    queryFn: async () =>
      unwrap(await browserApi.GET("/api/v1/universes", { params: { query: { limit: PAGE } } }))
        .items,
  });
}

export function useUniverseBySlug(slug: string) {
  return useQuery({
    queryKey: ["universes", "slug", slug],
    queryFn: async () => {
      const page = unwrap(
        await browserApi.GET("/api/v1/universes", { params: { query: { slug } } }),
      );
      return page.items[0] ?? null;
    },
  });
}

export function useEntities(universeId: string | undefined) {
  return useQuery({
    queryKey: ["universes", universeId, "entities"],
    enabled: Boolean(universeId),
    queryFn: async () =>
      unwrap(
        await browserApi.GET("/api/v1/universes/{universe_id}/entities", {
          params: { path: { universe_id: universeId! }, query: { limit: PAGE } },
        }),
      ).items,
  });
}

export function useGoldenRecord(entityId: string | undefined) {
  return useQuery({
    queryKey: ["entities", entityId],
    enabled: Boolean(entityId),
    queryFn: async () =>
      unwrap(
        await browserApi.GET("/api/v1/entities/{entity_id}", {
          params: { path: { entity_id: entityId! } },
        }),
      ),
  });
}

/** State at the end of `episode` (omitted levels mean "end of the enclosing level"). */
export function useEntityState(entityId: string | undefined, episode: number | undefined) {
  return useQuery({
    queryKey: ["entities", entityId, "state", episode],
    enabled: Boolean(entityId) && episode !== undefined,
    placeholderData: keepPreviousData,
    queryFn: async () =>
      unwrap(
        await browserApi.GET("/api/v1/entities/{entity_id}/state", {
          params: { path: { entity_id: entityId! }, query: { episode: episode! } },
        }),
      ),
  });
}

export function useEntityHistory(entityId: string | undefined) {
  return useQuery({
    queryKey: ["entities", entityId, "history"],
    enabled: Boolean(entityId),
    queryFn: async () =>
      unwrap(
        await browserApi.GET("/api/v1/entities/{entity_id}/history", {
          params: { path: { entity_id: entityId! }, query: { limit: PAGE } },
        }),
      ).items,
  });
}

/** An entity's capsule, page by page (cursor), for its gallery. */
export function useCapsule(entityId: string | undefined) {
  return useInfiniteQuery({
    queryKey: ["entities", entityId, "capsule"],
    enabled: Boolean(entityId),
    initialPageParam: null as string | null,
    queryFn: async ({ pageParam }) =>
      unwrap(
        await browserApi.GET("/api/v1/entities/{entity_id}/capsule", {
          params: {
            path: { entity_id: entityId! },
            query: { limit: PAGE, ...(pageParam ? { cursor: pageParam } : {}) },
          },
        }),
      ),
    getNextPageParam: (page) => page.next_cursor ?? null,
  });
}

/** Spent and reserved today (Lab and all scopes), for the budget pill. */
export function useBudget() {
  return useQuery({
    queryKey: ["budget"],
    queryFn: async () => unwrap(await browserApi.GET("/api/v1/budget")),
  });
}

/** Entities answering a typed query (`GET /mentions`), for the ⌘K palette. */
export function useMentionSearch(universeId: string | null, query: string, enabled = true) {
  return useQuery({
    queryKey: mentionKeys.search(universeId ?? "", query),
    enabled: enabled && Boolean(universeId),
    placeholderData: keepPreviousData,
    staleTime: 30_000,
    queryFn: async () =>
      unwrap(
        await browserApi.GET("/api/v1/mentions", {
          params: { query: { universe_id: universeId!, q: query } },
        }),
      ).map(toMentionEntity),
  });
}
