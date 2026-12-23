"use client";
/** Hooks of the World Engine (S12, ST-21): the canon as it stands, read-only. */
import { useQuery } from "@tanstack/react-query";
import { browserApi, unwrap } from "./browser-api";
import type { StoredEvent } from "./canon";
import type { MapEpisode } from "./story-map";

/** Events read at a time: an episode rarely has more. */
const EVENTS = 200;

/** The map of the story (M7-04); refreshed with the canon it is read from. */
export function useStoryMap(universeId: string | undefined) {
  return useQuery({
    queryKey: ["universes", universeId, "story"],
    enabled: Boolean(universeId),
    queryFn: async () =>
      unwrap(
        await browserApi.GET("/api/v1/universes/{universe_id}/story", {
          params: { path: { universe_id: universeId! } },
        }),
      ),
  });
}

async function eventsOf(universeId: string, episode: number, branch: string) {
  const found: StoredEvent[] = [];
  let cursor: string | undefined;
  do {
    const page = unwrap(
      await browserApi.GET("/api/v1/universes/{universe_id}/events", {
        params: {
          path: { universe_id: universeId },
          query: { episode, branch, limit: EVENTS, cursor },
        },
      }),
    );
    found.push(...page.items);
    cursor = page.next_cursor ?? undefined;
  } while (cursor);
  return found;
}

/** What an episode does to the world, in story order: the canon's events, and those that wait
 * on its own branch until it is published. */
export function useEpisodeEvents(universeId: string | undefined, episode: MapEpisode | null) {
  const branches = episode ? [...new Set(["main", episode.branch])] : [];
  return useQuery({
    queryKey: ["universes", universeId, "events", episode?.number, ...branches],
    enabled: Boolean(universeId && episode),
    queryFn: async () => {
      const all = await Promise.all(
        branches.map((branch) => eventsOf(universeId!, episode!.number, branch)),
      );
      // The canon seen from a branch is in both.
      const once = new Map(all.flat().map((e) => [e.id, e]));
      return [...once.values()].sort((a, b) => a.story_pos - b.story_pos || a.seq - b.seq);
    },
  });
}
export type EventsOfEpisode = Pick<ReturnType<typeof useEpisodeEvents>, "data" | "error">;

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
