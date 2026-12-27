/**
 * Claude's panel (docs/plan.md 14 and 17.3, revision 2; L1-12): the conversation of the
 * screen's exploration, a turn sent as `POST /chat` and read as Server-Sent Events, and the
 * cards Claude proposes (comparison, generation to launch).
 */
import type { components } from "@studio/ts-types/api";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useState } from "react";
import { ApiError, browserApi, unwrap } from "./browser-api";
import type { Manner } from "./studio-model";
import { key } from "./lab-queries";
import type { SelectedItem, Workspace } from "./selection";

/** A message as the client reads it (tuples read as arrays, see `GenerationDetailData`). */
export type ChatMessage = Awaited<ReturnType<typeof fetchHistory>>[number];
export type ChatCard = ChatMessage["cards"][number];
export type ComparisonCard = Extract<ChatCard, { kind: "comparison" }>;
export type GenerationCard = Extract<ChatCard, { kind: "generation" }>;
/** The cards of the showrunner beside an episode (M5-06). */
export type ScriptCard = Extract<ChatCard, { kind: "script" }>;
export type ConflictCard = Extract<ChatCard, { kind: "conflict" }>;
export type RedoCard = Extract<ChatCard, { kind: "redo" }>;
export type CardDecision = components["schemas"]["ChatDecisionIn"]["decision"];
export type CardVariant = GenerationCard["variants"][number];
export type ChatIn = components["schemas"]["ChatIn"];

/** Whose conversation it is: a universe's workspace, and the exploration or the episode on screen. */
export interface ChatScope {
  universeId: string;
  workspace: Workspace;
  explorationId: string | null;
  episodeId: string | null;
}

/** Claude answers in the Lab, in the library and beside an episode (its showrunner). */
export function chatAvailable(workspace: Workspace | null, episodeId: string | null): boolean {
  return workspace === "lab" || (workspace === "production" && episodeId !== null);
}

/** Who a turn is about, as the API reads it. */
export function scopeBody(scope: ChatScope) {
  return {
    universe_id: scope.universeId,
    workspace: scope.workspace,
    exploration_id: scope.explorationId,
    episode_id: scope.episodeId,
  };
}

export function selectionRefs(items: readonly SelectedItem[]): ChatIn["selection"] {
  return items.map((i) => ({ kind: i.kind, id: i.id }));
}

// ------------------------------------------------------------------ Server-Sent Events
export interface ChatEvent {
  event: string;
  data: unknown;
}

/** The complete events of `buffer` and what is left of it (an event still arriving). */
export function parseEvents(buffer: string): { events: ChatEvent[]; rest: string } {
  const blocks = buffer.replace(/\r\n/g, "\n").split("\n\n");
  const rest = blocks.pop() ?? "";
  const events: ChatEvent[] = [];
  for (const block of blocks) {
    let event = "message";
    const data: string[] = [];
    for (const line of block.split("\n")) {
      if (line.startsWith(":")) continue; // comment
      const [field, ...value] = line.split(":");
      const text = value.join(":").replace(/^ /, "");
      if (field === "event") event = text;
      else if (field === "data") data.push(text);
    }
    if (data.length) events.push({ event, data: JSON.parse(data.join("\n")) });
  }
  return { events, rest };
}

/** A problem received on the stream (an `error` event), as an Error. */
export function streamError(problem: unknown): ApiError {
  const status =
    problem && typeof problem === "object" && "status" in problem
      ? Number((problem as { status: unknown }).status)
      : 500;
  return new ApiError(status, problem);
}

// ------------------------------------------------------------------ queries
export function chatKey(scope: ChatScope | null) {
  return [
    "chat",
    scope?.universeId ?? null,
    scope?.workspace ?? null,
    scope?.explorationId ?? null,
    scope?.episodeId ?? null,
  ];
}

async function fetchHistory(scope: ChatScope) {
  return unwrap(
    await browserApi.GET("/api/v1/chat/messages", {
      params: {
        query: {
          universe_id: scope.universeId,
          workspace: scope.workspace,
          ...(scope.explorationId ? { exploration_id: scope.explorationId } : {}),
          ...(scope.episodeId ? { episode_id: scope.episodeId } : {}),
        },
      },
    }),
  );
}

/** The conversation, oldest first. */
export function useChatHistory(scope: ChatScope | null) {
  return useQuery({
    queryKey: chatKey(scope),
    enabled: scope !== null && chatAvailable(scope.workspace, scope.episodeId),
    queryFn: () => fetchHistory(scope!),
  });
}

/** What a turn with this selection would reserve; refreshed whenever spending changes. */
export function useChatEstimate(body: Omit<ChatIn, "message"> | null) {
  return useQuery({
    queryKey: ["budget", "chat-estimate", body],
    enabled: body !== null,
    retry: false,
    queryFn: async () => unwrap(await browserApi.POST("/api/v1/chat/estimate", { body: body! })),
  });
}

function withMessage(all: ChatMessage[] | undefined, message: ChatMessage): ChatMessage[] {
  const list = all ?? [];
  return list.some((m) => m.id === message.id)
    ? list.map((m) => (m.id === message.id ? message : m))
    : [...list, message];
}

/**
 * Send a turn: the person's message and Claude's answer join the conversation as the stream
 * delivers them; `onAccepted` runs once the person's message is stored, `thinking` is true
 * while Claude works, `error` holds a refusal or a failure.
 */
export function useSendChat(scope: ChatScope | null) {
  const queryClient = useQueryClient();
  const [thinking, setThinking] = useState(false);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<Error | null>(null);

  const send = useCallback(
    async (body: ChatIn, options: { onAccepted?: () => void } = {}): Promise<boolean> => {
      if (!scope) return false;
      const cacheKey = chatKey(scope);
      setSending(true);
      setError(null);
      try {
        const result = await browserApi.POST("/api/v1/chat", { body, parseAs: "stream" });
        if (!result.response.ok || !result.data) {
          throw new ApiError(result.response.status, result.error);
        }
        const reader = (result.data as ReadableStream<Uint8Array>).getReader();
        const decoder = new TextDecoder();
        let buffer = "";
        let failure: Error | null = null;
        for (;;) {
          const { done, value } = await reader.read();
          if (value) buffer += decoder.decode(value, { stream: true });
          const parsed = parseEvents(done ? `${buffer}\n\n` : buffer);
          buffer = parsed.rest;
          for (const { event, data } of parsed.events) {
            if (event === "message") {
              const message = data as ChatMessage;
              queryClient.setQueryData<ChatMessage[]>(cacheKey, (all) => withMessage(all, message));
              // The person's message is stored: the box can take the next one meanwhile.
              if (message.role === "user") options.onAccepted?.();
              else setThinking(false);
            } else if (event === "status") {
              setThinking(true);
            } else if (event === "error") {
              failure = streamError(data);
              setThinking(false);
            }
          }
          if (done) break;
        }
        if (failure) throw failure;
        return true;
      } catch (exc) {
        setError(exc instanceof Error ? exc : new Error(String(exc)));
        return false;
      } finally {
        setThinking(false);
        setSending(false);
        void queryClient.invalidateQueries({ queryKey: ["budget"] });
      }
    },
    [queryClient, scope],
  );
  return { send, sending, thinking, error, clearError: () => setError(null) };
}

/** « Lancer »: the card's variants become generations of the conversation's exploration. */
export function useLaunchCard(scope: ChatScope | null) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({
      messageId,
      cardIndex,
      confirmUsd,
    }: {
      messageId: string;
      cardIndex: number;
      confirmUsd: number | null;
    }) =>
      unwrap(
        await browserApi.POST("/api/v1/chat/messages/{message_id}/cards/{card_index}/launch", {
          params: { path: { message_id: messageId, card_index: cardIndex }, header: key() },
          body: { confirm_usd: confirmUsd },
        }),
      ),
    onSuccess: (out) => {
      queryClient.setQueryData<ChatMessage[]>(chatKey(scope), (all) =>
        withMessage(all, out.message),
      );
      // Not awaited, as for any launch (`showLaunched`).
      for (const name of ["generations", "budget", "explorations"]) {
        void queryClient.invalidateQueries({ queryKey: [name] });
      }
    },
  });
}

/** The images of a card by another model, or working otherwise: planned and priced again. */
export function useCardModel(scope: ChatScope | null) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({
      messageId,
      cardIndex,
      backendId,
      manner,
    }: {
      messageId: string;
      cardIndex: number;
      backendId: string;
      manner: Manner;
    }) =>
      unwrap(
        await browserApi.PUT("/api/v1/chat/messages/{message_id}/cards/{card_index}/model", {
          params: { path: { message_id: messageId, card_index: cardIndex } },
          body: { backend_id: backendId, params: manner },
        }),
      ),
    onSuccess: (message) =>
      queryClient.setQueryData<ChatMessage[]>(chatKey(scope), (all) => withMessage(all, message)),
  });
}

/** The person's word on a card of the showrunner; the episode it changes is read again. */
export function useDecideCard(scope: ChatScope | null) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({
      messageId,
      cardIndex,
      decision,
      confirmUsd,
    }: {
      messageId: string;
      cardIndex: number;
      decision: CardDecision;
      confirmUsd: number | null;
    }) =>
      unwrap(
        await browserApi.POST("/api/v1/chat/messages/{message_id}/cards/{card_index}/decision", {
          params: { path: { message_id: messageId, card_index: cardIndex }, header: key() },
          body: { decision, confirm_usd: confirmUsd },
        }),
      ),
    onSuccess: (message) => {
      queryClient.setQueryData<ChatMessage[]>(chatKey(scope), (all) => withMessage(all, message));
    },
    // A refusal too: the card was proposed for an episode that has changed since.
    onSettled: () => {
      for (const name of ["episodes", "budget", "change-sets", "chat"]) {
        void queryClient.invalidateQueries({ queryKey: [name] });
      }
    },
  });
}

/** Why a generation card cannot be launched, else null. */
export function cardBlockedReason(card: GenerationCard): string | null {
  if (card.launched_at) return null;
  if (!card.variants.some(launchable))
    return "Aucune variante ne peut partir (voir les problèmes).";
  return null;
}

export function launchable(variant: CardVariant): boolean {
  return variant.spec !== null && !variant.problems.some((p) => p.blocking);
}
