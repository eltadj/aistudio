"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, createContext, useContext, useMemo } from "react";
import type { MentionEntity } from "@/components/studio/mention-pill";
import { browserApi, unwrap } from "@/lib/browser-api";
import { mentionKeys, toMentionEntity } from "@/lib/mentions";

/**
 * Where mentions come from: the API for the console, a fixed list for /dev/ui. `suggest`
 * answers the `@` picker; `useCurrent` gives a mentioned entity as it is now (its name may
 * have changed since it was typed), or null while unknown.
 */
export interface MentionSource {
  /** Null when no universe is open: nothing to mention. */
  universeId: string | null;
  /** True while the universe is being found (its id comes with the universes list). */
  pending?: boolean;
  suggest: (query: string, signal?: AbortSignal) => Promise<MentionEntity[]>;
  useCurrent: (entityId: string) => MentionEntity | null;
}

const NONE: MentionSource = {
  universeId: null,
  suggest: async () => [],
  useCurrent: () => null,
};

const Context = createContext<MentionSource>(NONE);

export function useMentionSource(): MentionSource {
  return useContext(Context);
}

export function MentionSourceProvider({
  source,
  children,
}: {
  source: MentionSource;
  children: ReactNode;
}) {
  return <Context.Provider value={source}>{children}</Context.Provider>;
}

const STALE_MS = 30_000;

function useCurrentFromApi(universeId: string | null, entityId: string): MentionEntity | null {
  const { data } = useQuery({
    queryKey: mentionKeys.entity(universeId ?? "", entityId),
    enabled: Boolean(universeId),
    staleTime: STALE_MS,
    queryFn: async () => {
      const found = unwrap(
        await browserApi.GET("/api/v1/mentions", {
          params: { query: { universe_id: universeId!, ids: [entityId] } },
        }),
      );
      return found[0] ? toMentionEntity(found[0]) : null;
    },
  });
  return data ?? null;
}

/** Mentions of a universe through `GET /mentions`, cached by TanStack Query. */
export function ApiMentionSource({
  universeId,
  pending = false,
  children,
}: {
  universeId: string | null;
  pending?: boolean;
  children: ReactNode;
}) {
  const queryClient = useQueryClient();
  const source = useMemo<MentionSource>(
    () => ({
      universeId,
      pending,
      suggest: async (query, signal) => {
        if (!universeId) return [];
        return queryClient.fetchQuery({
          queryKey: mentionKeys.search(universeId, query),
          staleTime: STALE_MS,
          queryFn: async () =>
            unwrap(
              await browserApi.GET("/api/v1/mentions", {
                params: { query: { universe_id: universeId, q: query } },
                signal,
              }),
            ).map(toMentionEntity),
        });
      },
      useCurrent: (entityId) => useCurrentFromApi(universeId, entityId),
    }),
    [universeId, pending, queryClient],
  );
  return <MentionSourceProvider source={source}>{children}</MentionSourceProvider>;
}

/** A fixed list (component gallery, tests): prefix match on the name, accents ignored. */
export function staticMentionSource(entities: readonly MentionEntity[]): MentionSource {
  const fold = (s: string) =>
    s
      .normalize("NFKD")
      .replace(/\p{Diacritic}/gu, "")
      .toLowerCase();
  return {
    universeId: "static",
    suggest: async (query) => {
      const q = fold(query.trim());
      return entities.filter((e) =>
        fold(e.name)
          .split(/\s+/)
          .some((w) => w.startsWith(q)),
      );
    },
    useCurrent: (entityId) => entities.find((e) => e.id === entityId) ?? null,
  };
}
