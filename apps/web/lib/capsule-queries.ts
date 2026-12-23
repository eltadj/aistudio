"use client";
/**
 * Server data of references and the capsule (steps 10 and 12, S9, S16; L1-08). Keys start
 * with "entities" so the event stream's notices and every decision refresh them; the last build
 * is kept apart ("capsule-build"), only a new build replaces it.
 */
import {
  keepPreviousData,
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { browserApi, unwrap } from "./browser-api";
import {
  type AddReferenceChoice,
  type CapsuleBuild,
  type CapsuleItem,
  addReferenceRequest,
} from "./capsule";
import { key } from "./lab-queries";

/** The most references a board loads (the API's largest page). */
const BOARD_LIMIT = 200;
const INBOX_PAGE = 20;

/** Every reference of the entity, retired ones included (their outputs are not proposed
 * again). */
export function useCapsuleBoard(entityId: string | null | undefined) {
  return useQuery({
    queryKey: ["entities", entityId, "capsule", "board"],
    enabled: Boolean(entityId),
    queryFn: async () =>
      unwrap(
        await browserApi.GET("/api/v1/entities/{entity_id}/capsule", {
          params: {
            path: { entity_id: entityId! },
            query: { status: ["candidate", "approved", "retired"], limit: BOARD_LIMIT },
          },
        }),
      ).items,
  });
}

function useRefresh() {
  const queryClient = useQueryClient();
  return () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: ["entities"] }),
      queryClient.invalidateQueries({ queryKey: ["generations"] }),
      queryClient.invalidateQueries({ queryKey: ["autopilot"] }),
      queryClient.invalidateQueries({ queryKey: ["episodes"] }), // the images it proposes
    ]);
}

/** A decision refreshes in the background: the board moves on to the next reference at
 * once, instead of showing the decided one until the lists come back. */
function useRefreshLater() {
  const refresh = useRefresh();
  return () => {
    void refresh();
  };
}

/** Sheet outputs become candidate references, each with its set's role. */
export function usePromoteOutputs(entityId: string | null | undefined) {
  const refresh = useRefresh();
  return useMutation({
    mutationFn: async (outputIds: string[]) =>
      unwrap(
        await browserApi.POST("/api/v1/entities/{entity_id}/capsule/promote", {
          params: { path: { entity_id: entityId! }, header: key() },
          body: { output_ids: outputIds },
        }),
      ),
    onSuccess: refresh,
  });
}

/** The approved references of an entity: what « Ajouter aux références » shows before
 * adding, and what the next generation with it may use. */
export function useActiveReferences(entityId: string | null | undefined) {
  return useQuery({
    queryKey: ["entities", entityId, "capsule", "approved"],
    enabled: Boolean(entityId),
    queryFn: async () =>
      unwrap(
        await browserApi.GET("/api/v1/entities/{entity_id}/capsule", {
          params: {
            path: { entity_id: entityId! },
            query: { status: ["approved"], limit: BOARD_LIMIT },
          },
        }),
      ).items,
  });
}

/** The entities an image can become a reference of: drafts of the Lab included, archived ones
 * left out; those with a body (characters, creatures, places, props, outfits). */
export function useReferenceTargets(universeId: string | null | undefined) {
  return useQuery({
    queryKey: ["universes", universeId, "entities", "reference-targets"],
    enabled: Boolean(universeId),
    queryFn: async () =>
      unwrap(
        await browserApi.GET("/api/v1/universes/{universe_id}/entities", {
          params: {
            path: { universe_id: universeId! },
            query: {
              kind: ["character", "creature", "location", "prop", "outfit"],
              lifecycle: ["draft", "candidate", "approved", "canonical"],
              limit: BOARD_LIMIT,
            },
          },
        }),
      ).items,
  });
}

/** « Ajouter aux références » (ST-19): any image onto an entity, in a role, approved by the
 * person in the same gesture. */
export function useAddReference() {
  const refresh = useRefresh();
  return useMutation({
    mutationFn: async ({
      media,
      choice,
    }: {
      media: { assetId: string; outputId?: string | null };
      choice: AddReferenceChoice;
    }): Promise<CapsuleItem> => {
      const request = addReferenceRequest(media, choice);
      if (request.kind === "output")
        return unwrap(
          await browserApi.POST("/api/v1/generation-outputs/{output_id}/promote", {
            params: { path: { output_id: request.outputId }, header: key() },
            body: request.body,
          }),
        );
      return unwrap(
        await browserApi.POST("/api/v1/entities/{entity_id}/capsule", {
          params: { path: { entity_id: request.entityId }, header: key() },
          body: request.body,
        }),
      );
    },
    onSuccess: refresh,
  });
}

/** Approve a candidate; with `anchor`, mark it (or an approved reference) as an anchor. */
export function useApproveReference() {
  const refresh = useRefreshLater();
  return useMutation({
    mutationFn: async ({ itemId, anchor }: { itemId: string; anchor: boolean }) =>
      unwrap(
        await browserApi.POST("/api/v1/capsule-items/{item_id}/approve", {
          params: { path: { item_id: itemId }, header: key() },
          body: { anchor },
        }),
      ),
    onSuccess: refresh,
  });
}

/** Reject a candidate, or retire an approved reference, with its reason. */
export function useRetireReference() {
  const refresh = useRefreshLater();
  return useMutation({
    mutationFn: async ({ itemId, reason }: { itemId: string; reason: string }) =>
      unwrap(
        await browserApi.POST("/api/v1/capsule-items/{item_id}/retire", {
          params: { path: { item_id: itemId }, header: key() },
          body: { reason },
        }),
      ),
    onSuccess: refresh,
  });
}

/** What checking the capsule would embed and reserve; nothing is written. */
export function useBuildEstimate(entityId: string | null | undefined) {
  return useQuery({
    queryKey: ["entities", entityId, "capsule", "estimate"],
    enabled: Boolean(entityId),
    placeholderData: keepPreviousData,
    retry: false,
    queryFn: async () =>
      unwrap(
        await browserApi.POST("/api/v1/entities/{entity_id}/capsule/build/estimate", {
          params: { path: { entity_id: entityId! } },
        }),
      ),
  });
}

const buildKey = (entityId: string | null | undefined) => ["capsule-build", entityId];

/** The last build of this session (checklist, coherence, manifest), until the next one. */
export function useLastBuild(entityId: string | null | undefined) {
  return useQuery<CapsuleBuild | null>({
    queryKey: buildKey(entityId),
    enabled: false,
    initialData: null,
    queryFn: () => null,
  });
}

/** Check the capsule: coverage, coherence (embeds what has no vector yet: paid) and the
 * manifest of the next version. */
export function useBuildCapsule(entityId: string | null | undefined) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (confirmUsd: number | null) =>
      unwrap(
        await browserApi.POST("/api/v1/entities/{entity_id}/capsule/build", {
          params: { path: { entity_id: entityId! } },
          body: { confirm_usd: confirmUsd },
        }),
      ),
    onSuccess: (build) => {
      queryClient.setQueryData(buildKey(entityId), build);
      return Promise.all([
        queryClient.invalidateQueries({ queryKey: ["entities", entityId, "capsule"] }),
        queryClient.invalidateQueries({ queryKey: ["budget"] }),
      ]);
    },
  });
}

/** S16, Références: candidates waiting for a decision, oldest first, page by page. */
export function useInboxReferences(universeId?: string, enabled = true) {
  return useInfiniteQuery({
    queryKey: ["entities", "inbox", universeId ?? "all"],
    enabled,
    initialPageParam: null as string | null,
    queryFn: async ({ pageParam }) =>
      unwrap(
        await browserApi.GET("/api/v1/capsule-items", {
          params: {
            query: {
              limit: INBOX_PAGE,
              ...(universeId ? { universe_id: universeId } : {}),
              ...(pageParam ? { cursor: pageParam } : {}),
            },
          },
        }),
      ),
    getNextPageParam: (page) => page.next_cursor ?? null,
  });
}
