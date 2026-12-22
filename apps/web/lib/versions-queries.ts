"use client";
/** Server data of versions and lineage (L2-05). */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { browserApi, unwrap } from "./browser-api";
import { useRefreshCanon } from "./canon-queries";
import type { Profile } from "./journey";
import { key } from "./lab-queries";

export function useCapsuleVersions(entityId: string | null | undefined) {
  return useQuery({
    queryKey: ["entities", entityId, "versions"],
    enabled: Boolean(entityId),
    queryFn: async () =>
      unwrap(
        await browserApi.GET("/api/v1/entities/{entity_id}/capsule/versions", {
          params: { path: { entity_id: entityId! } },
        }),
      ),
  });
}

/** « Publier la version »: the person reads what changes before the click, so the proposal is
 * approved at once. One already waiting (Claude's) goes through useApproveChangeSet. */
export function usePublishVersion(entityId: string) {
  const refresh = useRefreshCanon();
  return useMutation({
    mutationFn: async (episode: number) => {
      const proposal = unwrap(
        await browserApi.POST("/api/v1/entities/{entity_id}/capsule/versions", {
          params: { path: { entity_id: entityId }, header: key() },
          body: {
            branch: "main",
            at: { ir_version: "1", episode, scene: 0, beat: 0, shot: 0 },
          },
        }),
      );
      const done = unwrap(
        await browserApi.POST("/api/v1/change-sets/{change_set_id}/approve", {
          params: { path: { change_set_id: proposal.id }, header: key() },
          body: {},
        }),
      );
      if (done.status !== "applied") {
        throw new Error("La version n’a pas pu entrer dans l’histoire : une autre la précède.");
      }
      return done;
    },
    onSettled: refresh,
  });
}

/** « Restaurer comme brouillon »: the references as they were in that version. */
export function useRestoreVersion(entityId: string) {
  const refresh = useRefreshCanon();
  return useMutation({
    mutationFn: async (version: number) =>
      unwrap(
        await browserApi.POST("/api/v1/entities/{entity_id}/capsule/versions/{version}/restore", {
          params: { path: { entity_id: entityId, version }, header: key() },
        }),
      ),
    onSuccess: refresh,
  });
}

/** The revisions of a profile, latest first. */
export function useProfileRevisions(entityId: string | null | undefined) {
  return useQuery({
    queryKey: ["entities", entityId, "profile", "revisions"],
    enabled: Boolean(entityId),
    queryFn: async () =>
      unwrap(
        await browserApi.GET("/api/v1/entities/{entity_id}/profile", {
          params: { path: { entity_id: entityId! }, query: { limit: 50 } },
        }),
      ).items,
  });
}

/** An earlier profile as the new revision of a draft: nothing is erased. */
export function useRestoreProfile(entityId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (profile: Profile) =>
      unwrap(
        await browserApi.POST("/api/v1/entities/{entity_id}/profile", {
          params: { path: { entity_id: entityId }, header: key() },
          body: { profile },
        }),
      ),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["entities"] }),
  });
}

/** Where a media comes from and what came of it. */
export function useLineage(outputId: string | null) {
  return useQuery({
    queryKey: ["generations", "lineage", outputId],
    enabled: Boolean(outputId),
    queryFn: async () =>
      unwrap(
        await browserApi.GET("/api/v1/generation-outputs/{output_id}/lineage", {
          params: { path: { output_id: outputId! } },
        }),
      ),
  });
}
