"use client";
/** TanStack Query hooks over the generated client (docs/plan.md, section 17). */
import { keepPreviousData, useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { browserApi, unwrap } from "@/lib/browser-api";
import { type LibraryFilters, libraryQuery } from "@/lib/library";
import { mentionKeys, toMentionEntity } from "@/lib/mentions";

const PAGE = 200; // the API's maximum page size
const LIBRARY_PAGE = 60; // cards per page in the library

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

/** The commit the API runs (ST-04), checked every minute against the console's own. */
export function useApiVersion() {
  return useQuery({
    queryKey: ["version"],
    queryFn: async () => unwrap(await browserApi.GET("/api/v1/version")),
    refetchInterval: 60_000,
    retry: false,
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

/**
 * The library's cards for the filters, page by page; facets come with every page. Under
 * ["universes", id, "entities"], so an `entity.updated` notice refreshes them.
 */
export function useLibrary(universeId: string | undefined, filters: LibraryFilters) {
  return useInfiniteQuery({
    queryKey: ["universes", universeId, "entities", "library", libraryQuery(filters)],
    // No lifecycle ticked: nothing to show, nothing to ask.
    enabled: Boolean(universeId) && filters.lifecycles.length > 0,
    placeholderData: keepPreviousData,
    initialPageParam: null as string | null,
    queryFn: async ({ pageParam }) =>
      unwrap(
        await browserApi.GET("/api/v1/universes/{universe_id}/entities", {
          params: {
            path: { universe_id: universeId! },
            query: {
              ...libraryQuery(filters),
              limit: LIBRARY_PAGE,
              ...(pageParam ? { cursor: pageParam } : {}),
            },
          },
        }),
      ),
    getNextPageParam: (page) => page.next_cursor ?? null,
  });
}

/** One entity as a card (lifecycle, main image, tags, references), by slug; null if none. */
export function useLibraryEntity(universeId: string | undefined, slug: string) {
  return useQuery({
    queryKey: ["universes", universeId, "entities", "slug", slug],
    enabled: Boolean(universeId),
    queryFn: async () => {
      const page = unwrap(
        await browserApi.GET("/api/v1/universes/{universe_id}/entities", {
          params: {
            path: { universe_id: universeId! },
            query: { slug, lifecycle: ["draft", "candidate", "approved", "canonical", "archived"] },
          },
        }),
      );
      return page.items[0] ?? null;
    },
  });
}
