"use client";
/** Hooks of the distribution (ADR 0025): the accounts, the cards of an episode, what leaves. */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { browserApi, unwrap } from "./browser-api";

export const DISTRIBUTION = ["distribution"] as const;

export function useDistribution() {
  return useQuery({
    queryKey: DISTRIBUTION,
    queryFn: async () => unwrap(await browserApi.GET("/api/v1/distribution")),
  });
}

/** Ask the services which accounts are connected, now. */
export function useCheckAccounts() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (service: string | null) =>
      unwrap(await browserApi.POST("/api/v1/distribution/accounts/check", { body: { service } })),
    onSuccess: (read) => queryClient.setQueryData(DISTRIBUTION, read),
  });
}
