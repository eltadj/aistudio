"use client";
/**
 * Server data of the voice studio (L2-07): the ready voices, the characters' voices, lines
 * priced then said, a dialogue Claude writes, a voice given to a character. Keys start with
 * "entities", "generations" or "budget", so the event stream's notices refresh them.
 */
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { components } from "@studio/ts-types/api";
import { browserApi, unwrap } from "./browser-api";
import { key, showLaunched } from "./lab-queries";
import type { LineIn, LinesKind } from "./voices";

export function useReadyVoices() {
  return useQuery({
    queryKey: ["voices", "ready"],
    staleTime: Infinity, // a configuration file of the server
    queryFn: async () => unwrap(await browserApi.GET("/api/v1/voices", {})),
  });
}

export function useUniverseVoices(universeId: string | undefined) {
  return useQuery({
    queryKey: ["entities", "voices", universeId],
    enabled: Boolean(universeId),
    queryFn: async () =>
      unwrap(
        await browserApi.GET("/api/v1/universes/{universe_id}/voices", {
          params: { path: { universe_id: universeId! } },
        }),
      ),
  });
}

export interface LinesBody {
  set: LinesKind;
  lines: LineIn[];
}

export function useLinesEstimate(explorationId: string, body: LinesBody | null) {
  return useQuery({
    queryKey: ["budget", "lines", explorationId, body],
    enabled: body !== null,
    placeholderData: keepPreviousData,
    retry: false,
    queryFn: async () =>
      unwrap(
        await browserApi.POST("/api/v1/explorations/{exploration_id}/lines/estimate", {
          params: { path: { exploration_id: explorationId } },
          body: body!,
        }),
      ),
  });
}

export function useSpeakLines(explorationId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (
      body: LinesBody & { confirm_usd: number | null; group_id?: string | null },
    ) =>
      unwrap(
        await browserApi.POST("/api/v1/explorations/{exploration_id}/lines", {
          params: { path: { exploration_id: explorationId }, header: key() },
          body,
        }),
      ),
    onSuccess: (out) => showLaunched(queryClient, explorationId, out.generations),
  });
}

export type VoiceDialogueBody = Omit<components["schemas"]["VoiceDialogueIn"], "confirm_usd">;

/** Claude writes the lines: a proposal in the editor, nothing is said or saved. */
export function useVoiceDialogue() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (body: VoiceDialogueBody & { confirm_usd: number | null }) =>
      unwrap(
        await browserApi.POST("/api/v1/assist/voice-dialogue", { params: { header: key() }, body }),
      ),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["budget"] }),
  });
}

/** The active voice explorations of a character, latest first (their sheet, tab « Voix »). */
export function useVoiceExploration(universeId: string | undefined, entityId: string | undefined) {
  return useQuery({
    queryKey: ["explorations", universeId, "voice-of", entityId],
    enabled: Boolean(universeId && entityId),
    queryFn: async () =>
      unwrap(
        await browserApi.GET("/api/v1/universes/{universe_id}/explorations", {
          params: {
            path: { universe_id: universeId! },
            query: { entity_id: entityId!, kind: ["voice", "character"], limit: 10 },
          },
        }),
      ).items,
  });
}

/** Opens a voice studio for a character who has none in progress. */
export function useNewVoiceExploration(universeId: string | undefined) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (entity: { id: string; name: string }) =>
      unwrap(
        await browserApi.POST("/api/v1/universes/{universe_id}/explorations", {
          params: { path: { universe_id: universeId! }, header: key() },
          body: { kind: "voice", title: `Voix de ${entity.name}`, entity_id: entity.id },
        }),
      ),
    // Its page opens at once: the list behind it is read again meanwhile (ST-29).
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["explorations"] }),
  });
}
