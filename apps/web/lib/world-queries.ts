"use client";
/** Hooks of the World Engine (S12, ST-21): the canon as it stands, read-only. */
import { useQuery } from "@tanstack/react-query";
import { browserApi, unwrap } from "./browser-api";

/** Events shown: the opening of the published canon, in story order. */
const EVENTS = 50;

export function useCanonEvents(universeId: string | undefined) {
  return useQuery({
    queryKey: ["universes", universeId, "events"],
    enabled: Boolean(universeId),
    queryFn: async () =>
      unwrap(
        await browserApi.GET("/api/v1/universes/{universe_id}/events", {
          params: { path: { universe_id: universeId! }, query: { limit: EVENTS } },
        }),
      ).items,
  });
}

export function useRules(universeId: string | undefined) {
  return useQuery({
    queryKey: ["universes", universeId, "rules"],
    enabled: Boolean(universeId),
    queryFn: async () =>
      unwrap(
        await browserApi.GET("/api/v1/universes/{universe_id}/rules", {
          params: { path: { universe_id: universeId! } },
        }),
      ).rules,
  });
}
