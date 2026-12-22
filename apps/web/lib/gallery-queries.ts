/** Hooks of the universe's gallery (S11, L2-11). */
import {
  keepPreviousData,
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { browserApi, unwrap } from "./browser-api";
import { type GalleryFilters, galleryQuery, toSaved } from "./gallery";
import { key } from "./lab-queries";

const PAGE = 60;

/** Under `generations`: what refreshes an exploration's images refreshes the gallery too. */
export function useUniverseGallery(
  universeId: string | undefined,
  filters: GalleryFilters,
  enabled = true,
) {
  return useInfiniteQuery({
    queryKey: ["generations", "gallery", universeId, filters],
    enabled: Boolean(universeId) && enabled,
    placeholderData: keepPreviousData,
    initialPageParam: null as string | null,
    queryFn: async ({ pageParam }) =>
      unwrap(
        await browserApi.GET("/api/v1/universes/{universe_id}/gallery", {
          params: {
            path: { universe_id: universeId! },
            query: {
              ...galleryQuery(filters, new Date()),
              limit: PAGE,
              ...(pageParam ? { cursor: pageParam } : {}),
            },
          },
        }),
      ),
    getNextPageParam: (page) => page.next_cursor ?? null,
  });
}

/** How « Plus comme celle-ci » would compare, and its price. */
export function useSimilarEstimate(outputId: string | null) {
  return useQuery({
    queryKey: ["generations", "similar-estimate", outputId],
    enabled: outputId !== null,
    queryFn: async () =>
      unwrap(
        await browserApi.POST("/api/v1/gallery/similar/estimate", {
          body: { output_id: outputId! },
        }),
      ),
  });
}

/**
 * The outputs most like this one. Asked for by itself only when it costs nothing
 * (`free`); otherwise `useReadSimilar` pays for the reading first, once.
 */
export function useSimilar(outputId: string | null, free: boolean) {
  return useQuery({
    queryKey: ["generations", "similar", outputId],
    enabled: outputId !== null && free,
    queryFn: async () =>
      unwrap(await browserApi.POST("/api/v1/gallery/similar", { body: { output_id: outputId! } })),
  });
}

export function useReadSimilar(outputId: string | null) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (confirmUsd: number | null) =>
      unwrap(
        await browserApi.POST("/api/v1/gallery/similar", {
          body: { output_id: outputId!, confirm_usd: confirmUsd },
        }),
      ),
    onSuccess: async (found) => {
      queryClient.setQueryData(["generations", "similar", outputId], found);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["generations", "similar-estimate"] }),
        queryClient.invalidateQueries({ queryKey: ["budget"] }),
      ]);
    },
  });
}

// ------------------------------------------------------------------ saved filters
export function useSavedFilters(universeId: string | undefined) {
  return useQuery({
    queryKey: ["universes", universeId, "saved-filters"],
    enabled: Boolean(universeId),
    queryFn: async () =>
      unwrap(
        await browserApi.GET("/api/v1/universes/{universe_id}/saved-filters", {
          params: { path: { universe_id: universeId! } },
        }),
      ).items,
  });
}

export function useSaveFilters(universeId: string | undefined) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({ name, filters }: { name: string; filters: GalleryFilters }) =>
      unwrap(
        await browserApi.POST("/api/v1/universes/{universe_id}/saved-filters", {
          params: { path: { universe_id: universeId! }, header: key() },
          body: { name, filters: toSaved(filters) },
        }),
      ),
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: ["universes", universeId, "saved-filters"] }),
  });
}

export function useForgetFilters(universeId: string | undefined) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (id: string) => {
      const { error, response } = await browserApi.DELETE("/api/v1/saved-filters/{filter_id}", {
        params: { path: { filter_id: id } },
      });
      if (error) throw new Error(`HTTP ${response.status}`);
    },
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: ["universes", universeId, "saved-filters"] }),
  });
}
