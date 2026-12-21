"use client";
/** Hooks of S17 Costs (ST-12): the report, the price check, corrections of the ledger. */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { browserApi, unwrap } from "./browser-api";

const DAY_MS = 86_400_000;

/** The start of a period, rounded to the minute so the query key stays stable. */
export function sinceOf(days: number, now = Date.now()): string {
  return new Date(Math.floor((now - days * DAY_MS) / 60_000) * 60_000).toISOString();
}

export function useCostReport(universeId: string | null | undefined, days: number) {
  const since = sinceOf(days);
  return useQuery({
    queryKey: ["costs", universeId ?? "all", days],
    queryFn: async () =>
      unwrap(
        await browserApi.GET("/api/v1/costs", {
          params: { query: { since, ...(universeId ? { universe_id: universeId } : {}) } },
        }),
      ),
  });
}

export function useCostCorrections() {
  return useQuery({
    queryKey: ["costs", "corrections"],
    queryFn: async () => unwrap(await browserApi.GET("/api/v1/costs/corrections")),
  });
}

function useInvalidateCosts() {
  const queryClient = useQueryClient();
  return () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: ["costs"] }),
      queryClient.invalidateQueries({ queryKey: ["budget"] }),
    ]);
}

export function useApplyCorrections() {
  const invalidate = useInvalidateCosts();
  return useMutation({
    mutationFn: async () => unwrap(await browserApi.POST("/api/v1/costs/corrections")),
    onSuccess: invalidate,
  });
}

export function usePriceCheck() {
  return useMutation({
    mutationFn: async () => unwrap(await browserApi.POST("/api/v1/costs/price-check")),
  });
}

export function useReconcile() {
  const invalidate = useInvalidateCosts();
  return useMutation({
    mutationFn: async (days: number) =>
      unwrap(await browserApi.POST("/api/v1/costs/reconcile", { body: { since: sinceOf(days) } })),
    onSuccess: invalidate,
  });
}
