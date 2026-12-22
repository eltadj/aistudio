/** How close images are to an entity's official references (L2-04, `lab/identity.py`). */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { components } from "@studio/ts-types/api";
import { browserApi, unwrap } from "./browser-api";

export type IdentityCheck = components["schemas"]["IdentityOut"];

const checkKey = (entityId: string | null, ids: readonly string[]) => ["identity", entityId, ids];

/** What measuring these images would cost: nothing for those already measured. */
export function useIdentityEstimate(entityId: string | null, assetIds: readonly string[]) {
  return useQuery({
    queryKey: [...checkKey(entityId, assetIds), "estimate"],
    enabled: entityId !== null && assetIds.length > 0,
    retry: false,
    queryFn: async () =>
      unwrap(
        await browserApi.POST("/api/v1/entities/{entity_id}/identity/estimate", {
          params: { path: { entity_id: entityId! } },
          body: { asset_ids: [...assetIds], confirm_usd: null },
        }),
      ),
  });
}

async function measure(entityId: string, assetIds: readonly string[], usd: number | null) {
  return unwrap(
    await browserApi.POST("/api/v1/entities/{entity_id}/identity", {
      params: { path: { entity_id: entityId } },
      body: { asset_ids: [...assetIds], confirm_usd: usd },
    }),
  );
}

/** The scores, read by themselves once they cost nothing. */
export function useIdentityCheck(
  entityId: string | null,
  assetIds: readonly string[],
  free: boolean,
) {
  return useQuery<IdentityCheck>({
    queryKey: checkKey(entityId, assetIds),
    enabled: free && entityId !== null,
    retry: false,
    queryFn: () => measure(entityId!, assetIds, null),
  });
}

/** « Mesurer » : a person pays for the images not measured yet. */
export function useMeasureIdentity(entityId: string | null, assetIds: readonly string[]) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (usd: number | null) => measure(entityId!, assetIds, usd),
    onSuccess: (check) => queryClient.setQueryData(checkKey(entityId, assetIds), check),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["budget"] }),
  });
}
