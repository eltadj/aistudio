"use client";
/**
 * Server data of the canon entry (steps 13 and 14; L1-10). The proposal is read back with
 * GET /entities/{id}/canonize; approving or rejecting goes through the change set routes.
 * Every decision refreshes the entity, its mentions and the library (lifecycle and seal).
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { browserApi, unwrap } from "./browser-api";
import type { CanonEntry } from "./canon-entry";
import { key } from "./lab-queries";
import { mentionKeys } from "./mentions";
import { toApiPromptDoc } from "./prompt-doc";

const entryKey = (entityId: string | null | undefined) => ["entities", entityId, "canon-entry"];

/** The last canon-entry change set of the entity (null before any proposal). */
export function useCanonEntry(entityId: string | null | undefined) {
  return useQuery({
    queryKey: entryKey(entityId),
    enabled: Boolean(entityId),
    queryFn: async () =>
      unwrap(
        await browserApi.GET("/api/v1/entities/{entity_id}/canonize", {
          params: { path: { entity_id: entityId! } },
        }),
      ) as CanonEntry | null,
  });
}

export function useRefreshCanon() {
  const queryClient = useQueryClient();
  return () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: ["entities"] }),
      queryClient.invalidateQueries({ queryKey: ["universes"] }),
      queryClient.invalidateQueries({ queryKey: mentionKeys.all }),
      queryClient.invalidateQueries({ queryKey: ["explorations"] }),
      queryClient.invalidateQueries({ queryKey: ["change-sets"] }),
    ]);
}

/** « Proposer au canon »: from `episode` (0, the founding facts, by default), on `branch`. */
export function useCanonize(entityId: string | null | undefined) {
  const queryClient = useQueryClient();
  const refresh = useRefreshCanon();
  return useMutation({
    mutationFn: async ({
      branch,
      episode,
      wear = false,
    }: {
      branch: string;
      episode: number;
      /** An outfit: its wearer puts it on from that episode (L2-02). */
      wear?: boolean;
    }) =>
      unwrap(
        await browserApi.POST("/api/v1/entities/{entity_id}/canonize", {
          params: { path: { entity_id: entityId! }, header: key() },
          body: { branch, at: { ir_version: "1", episode, scene: 0, beat: 0, shot: 0 }, wear },
        }),
      ),
    onSuccess: (entry) => {
      queryClient.setQueryData(entryKey(entityId), entry);
      return refresh();
    },
  });
}

/** What a change set changes in the canon, beside what was true until then (M7-04). */
export function useCanonDiff(changeSetId: string | null | undefined) {
  return useQuery({
    queryKey: ["change-sets", changeSetId, "diff"],
    enabled: Boolean(changeSetId),
    queryFn: async () =>
      unwrap(
        await browserApi.GET("/api/v1/change-sets/{change_set_id}/diff", {
          params: { path: { change_set_id: changeSetId! } },
        }),
      ),
  });
}

/** A person's approval: the change set applies (or becomes conflicted). */
export function useApproveChangeSet() {
  const refresh = useRefreshCanon();
  return useMutation({
    mutationFn: async (changeSetId: string) =>
      unwrap(
        await browserApi.POST("/api/v1/change-sets/{change_set_id}/approve", {
          params: { path: { change_set_id: changeSetId }, header: key() },
          body: {},
        }),
      ),
    onSuccess: refresh,
  });
}

/** Reject the proposal, with its reason: the entity is a draft again. */
export function useRejectChangeSet() {
  const refresh = useRefreshCanon();
  return useMutation({
    mutationFn: async ({ changeSetId, reason }: { changeSetId: string; reason: string }) =>
      unwrap(
        await browserApi.POST("/api/v1/change-sets/{change_set_id}/reject", {
          params: { path: { change_set_id: changeSetId }, header: key() },
          body: { reason },
        }),
      ),
    onSuccess: refresh,
  });
}

/** « Expérimenter avec Arthur »: a free exploration whose prompt mentions the entity. */
/** The outfits of a character: in progress in the Lab, or in the story and since when. */
export function useOutfits(entityId: string | null | undefined) {
  return useQuery({
    queryKey: ["entities", entityId, "outfits"],
    enabled: Boolean(entityId),
    queryFn: async () =>
      unwrap(
        await browserApi.GET("/api/v1/entities/{entity_id}/outfits", {
          params: { path: { entity_id: entityId! } },
        }),
      ),
  });
}

/** « Nouvelle tenue »: a guided journey whose images are drawn on the character (L2-02). */
export function useNewOutfit(universeId: string | undefined) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (wearer: { id: string; name: string }) =>
      unwrap(
        await browserApi.POST("/api/v1/universes/{universe_id}/explorations", {
          params: { path: { universe_id: universeId! }, header: key() },
          body: {
            kind: "outfit",
            title: `Tenue de ${wearer.name}`,
            brief: { wearer_id: wearer.id },
          },
        }),
      ),
    // Its page opens at once: the list behind it is read again meanwhile (ST-29).
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["explorations"] }),
  });
}

export function useExperimentWith(universeId: string | undefined) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (entity: {
      id: string;
      slug: string;
      name: string;
      title?: string;
      /** What follows the mention, to finish (« wearing »). */
      then?: string;
    }) =>
      unwrap(
        await browserApi.POST("/api/v1/universes/{universe_id}/explorations", {
          params: { path: { universe_id: universeId! }, header: key() },
          body: {
            kind: "free",
            title: entity.title ?? `Expérimenter avec ${entity.name}`,
            brief: {
              prompt: toApiPromptDoc({
                segments: [
                  {
                    kind: "mention",
                    entity: { entity_id: entity.id, slug: entity.slug },
                    label: entity.name,
                  },
                  { kind: "text", text: entity.then ? ` ${entity.then} ` : " " },
                ],
                language: "en",
              }),
              asset_ids: [],
            },
          },
        }),
      ),
    // Its page opens at once: the list behind it is read again meanwhile (ST-29).
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["explorations"] }),
  });
}
