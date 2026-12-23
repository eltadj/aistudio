"use client";
/** Hooks of S18 « Qualité » (ADR 0019): what the studio learned, and learning at once. */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { browserApi, unwrap } from "./browser-api";

const KEY = ["learning"] as const;

export function useLearning() {
  return useQuery({
    queryKey: KEY,
    queryFn: async () => unwrap(await browserApi.GET("/api/v1/learning")),
  });
}

export function useLearnNow() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async () => unwrap(await browserApi.POST("/api/v1/learning/run")),
    onSuccess: (learned) => queryClient.setQueryData(KEY, learned),
  });
}
