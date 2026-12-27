"use client";
/** Hooks of the distribution (ADR 0025): the accounts, the cards of an episode, what leaves. */
import {
  type QueryClient,
  useIsMutating,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { browserApi, unwrap } from "./browser-api";
import {
  type EpisodeDistribution,
  type Publication,
  type PublicationChanges,
  type SentFile,
  changed,
} from "./distribution";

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
    onSuccess: (read) => {
      queryClient.setQueryData(DISTRIBUTION, read);
      // Where an episode can go depends on them: its tab, read before, must not say « aucun compte ».
      void queryClient.invalidateQueries({ predicate: ({ queryKey }) => isCards(queryKey) });
    },
  });
}

// ------------------------------------------------------------------ the cards of an episode
/** Under "episodes": what refreshes an episode refreshes its cards too. */
export const cardsKey = (episodeId: string) =>
  ["episodes", "one", episodeId, "distribution"] as const;
const isCards = (key: readonly unknown[]) => key[0] === "episodes" && key[3] === "distribution";

export function useEpisodeDistribution(episodeId: string, enabled = true) {
  return useQuery({
    queryKey: cardsKey(episodeId),
    enabled,
    // The horizontal version sends no notice: it is there after a minute or two.
    refetchInterval: ({ state }) => (state.data?.files.some((f) => f.making) ? 3_000 : false),
    queryFn: async () =>
      unwrap(
        await browserApi.GET("/api/v1/episodes/{episode_id}/distribution", {
          params: { path: { episode_id: episodeId } },
        }),
      ),
  });
}

function put(queryClient: QueryClient, card: Publication): void {
  queryClient.setQueryData<EpisodeDistribution>(
    cardsKey(card.episode_id),
    (d) => d && { ...d, cards: d.cards.map((c) => (c.id === card.id ? card : c)) },
  );
}

/** Whatever answers with every card of the episode. */
function useWhole<V>(episodeId: string, ask: (value: V) => Promise<EpisodeDistribution>) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ask,
    onSuccess: (read) => queryClient.setQueryData(cardsKey(episodeId), read),
    // Refused because the cards on screen are no longer the ones that are there.
    onError: () => queryClient.invalidateQueries({ queryKey: cardsKey(episodeId) }),
  });
}
const of = (episodeId: string) => ({ params: { path: { episode_id: episodeId } } });

export function usePrepareCards(episodeId: string) {
  return useWhole(episodeId, async () =>
    unwrap(await browserApi.POST("/api/v1/episodes/{episode_id}/distribution", of(episodeId))),
  );
}

export function useAddCard(episodeId: string) {
  return useWhole(
    episodeId,
    async (body: { account_id: string; file_key: SentFile["key"]; again?: boolean }) =>
      unwrap(
        await browserApi.POST("/api/v1/episodes/{episode_id}/publications", {
          ...of(episodeId),
          body: { again: false, ...body },
        }),
      ),
  );
}

export function useMakeWide(episodeId: string) {
  return useWhole(episodeId, async () =>
    unwrap(await browserApi.POST("/api/v1/episodes/{episode_id}/distribution/wide", of(episodeId))),
  );
}

/** « Diffuser »: these cards, exactly as they are on screen. */
export function useSendCards(episodeId: string) {
  return useWhole(episodeId, async (cards: readonly Publication[]) =>
    unwrap(
      await browserApi.POST("/api/v1/episodes/{episode_id}/distribution/send", {
        ...of(episodeId),
        body: { cards: cards.map(({ id, fingerprint }) => ({ id, fingerprint })) },
      }),
    ),
  );
}

const editing = (episodeId: string) => ["edit-publication", episodeId] as const;

/** The changes of an episode's cards go one after the other: a late answer never shows an older
 * card than the one before it. */
export function useEditCard(episodeId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationKey: editing(episodeId),
    scope: { id: editing(episodeId).join("/") },
    mutationFn: async ({ id, changes }: { id: string; changes: PublicationChanges }) =>
      unwrap(
        await browserApi.PATCH("/api/v1/publications/{publication_id}", {
          params: { path: { publication_id: id } },
          body: changes,
        }),
      ),
    onMutate: ({ id, changes }) =>
      queryClient.setQueryData<EpisodeDistribution>(
        cardsKey(episodeId),
        (d) =>
          d && {
            ...d,
            cards: d.cards.map((c) => (c.id === id ? changed(c, changes, d.files) : c)),
          },
      ),
    onSuccess: (card) => {
      // The answer to one change must not take back, for an instant, the one made since.
      const pending = queryClient.isMutating({
        mutationKey: editing(episodeId),
        predicate: (m) => (m.state.variables as { id: string } | undefined)?.id === card.id,
      });
      if (pending <= 1) put(queryClient, card);
    },
    onError: () => queryClient.invalidateQueries({ queryKey: cardsKey(episodeId) }),
  });
}

/** How many changes are not saved yet: nothing is confirmed meanwhile. */
export function useSavingCards(episodeId: string): number {
  return useIsMutating({ mutationKey: editing(episodeId) });
}

export function useRemoveCard(episodeId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (id: string) => {
      const { error, response } = await browserApi.DELETE("/api/v1/publications/{publication_id}", {
        params: { path: { publication_id: id } },
      });
      if (error !== undefined) unwrap({ error, response });
    },
    onSettled: () => queryClient.invalidateQueries({ queryKey: cardsKey(episodeId) }),
  });
}

export type CardDecision =
  | { kind: "cancel"; id: string }
  | { kind: "retry"; id: string }
  | { kind: "resolve"; id: string; online: boolean; url?: string | null };

/** What only a person says of a post that is under way or stopped. */
export function useDecideCard() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (d: CardDecision) => {
      const params = { path: { publication_id: d.id } };
      if (d.kind === "cancel")
        return unwrap(
          await browserApi.POST("/api/v1/publications/{publication_id}/cancel", { params }),
        );
      if (d.kind === "retry")
        return unwrap(
          await browserApi.POST("/api/v1/publications/{publication_id}/retry", { params }),
        );
      return unwrap(
        await browserApi.POST("/api/v1/publications/{publication_id}/resolve", {
          params,
          body: { online: d.online, url: d.url ?? null },
        }),
      );
    },
    onSuccess: (card) => put(queryClient, card),
    onError: () => queryClient.invalidateQueries({ queryKey: ["episodes"] }),
  });
}

export function usePublicationEvents(id: string, enabled: boolean) {
  return useQuery({
    queryKey: ["publication-events", id],
    enabled,
    staleTime: 0,
    queryFn: async () =>
      unwrap(
        await browserApi.GET("/api/v1/publications/{publication_id}/events", {
          params: { path: { publication_id: id } },
        }),
      ),
  });
}

// ------------------------------------------------------------------ the words, by Claude
/** What writing the words of these cards costs; asked again when the cards change. */
export function useWordsEstimate(episodeId: string, cards: readonly string[]) {
  return useQuery({
    queryKey: ["words-estimate", episodeId, cards],
    enabled: cards.length > 0,
    queryFn: async () =>
      unwrap(
        await browserApi.POST("/api/v1/episodes/{episode_id}/distribution/texts/estimate", {
          ...of(episodeId),
          body: { cards: [...cards] },
        }),
      ),
  });
}

export function useWriteWords(episodeId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({ cards, usd }: { cards: readonly string[]; usd: number | null }) =>
      unwrap(
        await browserApi.POST("/api/v1/episodes/{episode_id}/distribution/texts", {
          params: {
            path: { episode_id: episodeId },
            header: { "Idempotency-Key": crypto.randomUUID() },
          },
          body: { cards: [...cards], confirm_usd: usd },
        }),
      ),
    onSuccess: (read) => queryClient.setQueryData(cardsKey(episodeId), read),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["budget"] }),
  });
}
