"use client";
/** Server data of the editing table (ADR 0026, TM-03). None of it costs anything. */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { browserApi, unwrap } from "./browser-api";
import { type FilmEdit, type FilmTable } from "./film";

const one = (episodeId: string) => ["episodes", "one", episodeId, "film-edit"] as const;
const path = (episodeId: string) => ({ episode_id: episodeId });

/** What is on the table: the draft, else the film of the episode. */
export function useFilmTable(episodeId: string) {
  return useQuery({
    queryKey: one(episodeId),
    retry: false,
    // Always the last copy: the draft goes on being changed after it was read.
    refetchOnMount: "always",
    queryFn: async () =>
      unwrap(
        await browserApi.GET("/api/v1/episodes/{episode_id}/film-edit", {
          params: { path: path(episodeId) },
        }),
      ),
  });
}

export async function readVersion(episodeId: string, number: number): Promise<FilmTable> {
  return unwrap(
    await browserApi.GET("/api/v1/episodes/{episode_id}/film-edit/versions/{number}", {
      params: { path: { ...path(episodeId), number } },
    }),
  );
}

/** Keeps the draft; its new revision. */
export async function saveDraft(
  episodeId: string,
  edit: FilmEdit,
  revision: number,
): Promise<number> {
  const saved = unwrap(
    await browserApi.PUT("/api/v1/episodes/{episode_id}/film-edit", {
      params: { path: path(episodeId) },
      body: { edit, revision },
    }),
  );
  return saved.revision;
}

function useDecision(episodeId: string, send: (revision: number) => Promise<FilmTable>) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: send,
    onSuccess: (table) => {
      queryClient.setQueryData(one(episodeId), table);
      void queryClient.invalidateQueries({
        queryKey: ["episodes"],
        predicate: (q) => q.queryKey.at(-1) !== "film-edit",
      });
    },
  });
}

/** The draft becomes the film of the episode. */
export function useUseEdit(episodeId: string) {
  return useDecision(episodeId, async (revision) =>
    unwrap(
      await browserApi.POST("/api/v1/episodes/{episode_id}/film-edit/use", {
        params: { path: path(episodeId) },
        body: { revision },
      }),
    ),
  );
}

/** The draft is thrown away: the film of the episode is on the table again. */
export async function clearDraft(episodeId: string, revision: number): Promise<number> {
  const table = unwrap(
    await browserApi.POST("/api/v1/episodes/{episode_id}/film-edit/clear", {
      params: { path: path(episodeId) },
      body: { revision },
    }),
  );
  return table.revision;
}
