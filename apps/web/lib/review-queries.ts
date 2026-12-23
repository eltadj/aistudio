"use client";
/**
 * Server data of « À valider » (M7-01). Every key starts with "review". Any decision taken
 * anywhere may change what waits: `Providers` reads the queue again after each mutation, and the
 * live notices do the same (lib/stream.ts).
 */
import { type QueryClient, useQuery, useQueryClient } from "@tanstack/react-query";
import { browserApi, unwrap } from "./browser-api";
import type { ReviewCounts, ReviewKind, ReviewQueue } from "./review";

const queue = ["review", "queue"] as const;

export function useReviewCounts(universeId: string | null | undefined, enabled = true) {
  return useQuery({
    queryKey: ["review", "counts", universeId ?? "all"],
    enabled,
    queryFn: async (): Promise<ReviewCounts> =>
      unwrap(
        await browserApi.GET("/api/v1/review-queue/counts", {
          params: { query: universeId ? { universe_id: universeId } : {} },
        }),
      ),
  });
}

/** What waits, in the order to decide it; `item` first, when a link names it. */
export function useReviewQueue({
  universeId,
  kind,
  item,
  enabled = true,
}: {
  universeId: string | null;
  kind: ReviewKind | null;
  item: string | null;
  enabled?: boolean;
}) {
  return useQuery({
    queryKey: [...queue, universeId ?? "all", kind ?? "all", item ?? ""],
    enabled,
    staleTime: 0,
    queryFn: async (): Promise<ReviewQueue> =>
      unwrap(
        await browserApi.GET("/api/v1/review-queue", {
          params: {
            query: {
              ...(universeId ? { universe_id: universeId } : {}),
              ...(kind ? { kind } : {}),
              ...(item ? { item } : {}),
            },
          },
        }),
      ),
  });
}

function without(data: ReviewQueue | undefined, id: string): ReviewQueue | undefined {
  const gone = data?.items.find((i) => i.id === id);
  if (!data || !gone) return data;
  return {
    ...data,
    items: data.items.filter((i) => i.id !== id),
    counts: { ...data.counts, [gone.kind]: Math.max(0, data.counts[gone.kind] - 1) },
  };
}

/** A decided item leaves the screen at once; the server's queue is read again behind. */
export function useLeaveQueue(): (id: string) => void {
  const queryClient: QueryClient = useQueryClient();
  return (id) => {
    void queryClient.cancelQueries({ queryKey: queue }).then(() => {
      queryClient.setQueriesData<ReviewQueue>({ queryKey: queue }, (data) => without(data, id));
      void queryClient.invalidateQueries({ queryKey: ["review"] });
    });
  };
}
