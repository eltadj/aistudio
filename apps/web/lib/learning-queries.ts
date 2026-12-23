"use client";
/** Hooks of S18 « Qualité » (ADR 0019): what the studio learned, and learning at once. */
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { browserApi, unwrap } from "./browser-api";
import { key } from "./lab-queries";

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

const TRIALS = ["model-trials"] as const;
const FILMING_MS = 4_000;

/** What each video model is worth (M9-07); read again while trial clips are being filmed. */
export function useModelTrials() {
  return useQuery({
    queryKey: TRIALS,
    queryFn: async () => unwrap(await browserApi.GET("/api/v1/model-trials")),
    refetchInterval: (query) => (query.state.data?.running ? FILMING_MS : false),
  });
}

export function useTrialsEstimate(models: string[], enabled: boolean) {
  return useQuery({
    queryKey: [...TRIALS, "estimate", models],
    enabled: enabled && models.length > 0,
    retry: false,
    placeholderData: keepPreviousData,
    queryFn: async () =>
      unwrap(await browserApi.POST("/api/v1/model-trials/estimate", { body: { models } })),
  });
}

export function useLaunchTrials() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (body: { models: string[]; confirm_usd: number | null }) =>
      unwrap(await browserApi.POST("/api/v1/model-trials", { body, headers: key() })),
    onSuccess: (now) => queryClient.setQueryData(TRIALS, now),
  });
}

/** What the night may spend on models it never tried; null: nothing. */
export function useNightBudget() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (usd: number | null) =>
      unwrap(await browserApi.PUT("/api/v1/model-trials/night", { body: { usd } })),
    onSuccess: (now) => queryClient.setQueryData(TRIALS, now),
  });
}
