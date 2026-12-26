"use client";
/**
 * Server data of the episodes (S13, S14; M5-08). Every key starts with "episodes", which the
 * notices of the workflow, of the takes and of the generations refresh (lib/stream.ts). A
 * decision answers with the episode as it is now, shown at once.
 */
import {
  type QueryClient,
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import type { components } from "@studio/ts-types/api";
import { browserApi, unwrap } from "./browser-api";
import type { SheetChanges } from "./continuity";
import type { Episode, Gate, LaunchableStep, ShotChanges, Story } from "./episode";
import type { ReferenceOverride } from "./lab";
import { key } from "./lab-queries";
import type { RepairOption } from "./quality";

type Schemas = components["schemas"];
const one = (episodeId: string) => ["episodes", "one", episodeId] as const;

export function useEpisodes(universeId: string | null | undefined) {
  return useQuery({
    queryKey: ["episodes", "list", universeId],
    enabled: Boolean(universeId),
    queryFn: async () =>
      unwrap(
        await browserApi.GET("/api/v1/universes/{universe_id}/episodes", {
          params: { path: { universe_id: universeId! } },
        }),
      ),
  });
}

export function useEpisode(episodeId: string) {
  return useQuery({
    queryKey: one(episodeId),
    retry: false,
    queryFn: async () =>
      unwrap(
        await browserApi.GET("/api/v1/episodes/{episode_id}", {
          params: { path: { episode_id: episodeId } },
        }),
      ),
  });
}

export function useStoryboard(episodeId: string, enabled: boolean) {
  return useQuery({
    queryKey: [...one(episodeId), "storyboard"],
    enabled,
    queryFn: async () =>
      unwrap(
        await browserApi.GET("/api/v1/episodes/{episode_id}/storyboard", {
          params: { path: { episode_id: episodeId } },
        }),
      ),
  });
}

/** Who wears what, where the furniture stands, and what does not follow (ST-44). */
export function useContinuity(episodeId: string, enabled = true) {
  return useQuery({
    queryKey: [...one(episodeId), "continuity"],
    enabled,
    queryFn: async () =>
      unwrap(
        await browserApi.GET("/api/v1/episodes/{episode_id}/continuity", {
          params: { path: { episode_id: episodeId } },
        }),
      ),
  });
}

/** A person's hand in the sheet: other words, an answer to a remark, or no sheet at all. */
export function useContinuityEdit(episodeId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (
      change: { sheet: SheetChanges } | { note: string; intended: boolean } | { without: true },
    ) => {
      const path = { episode_id: episodeId };
      if ("sheet" in change) {
        return unwrap(
          await browserApi.PATCH("/api/v1/episodes/{episode_id}/continuity", {
            params: { path },
            body: { looks: [], rooms: [], shots: [], ...change.sheet },
          }),
        );
      }
      if ("note" in change) {
        return unwrap(
          await browserApi.PUT("/api/v1/episodes/{episode_id}/continuity/notes/{note_id}", {
            params: { path: { ...path, note_id: change.note } },
            body: { intended: change.intended },
          }),
        );
      }
      return unwrap(
        await browserApi.DELETE("/api/v1/episodes/{episode_id}/continuity", { params: { path } }),
      );
    },
    onSuccess: (now) => {
      queryClient.setQueryData([...one(episodeId), "continuity"], now);
      void queryClient.invalidateQueries({
        queryKey: ["episodes"],
        predicate: (q) => q.queryKey.at(-1) !== "continuity",
      });
    },
  });
}

export function useClips(episodeId: string, enabled: boolean) {
  return useQuery({
    queryKey: [...one(episodeId), "clips"],
    enabled,
    queryFn: async () =>
      unwrap(
        await browserApi.GET("/api/v1/episodes/{episode_id}/clips", {
          params: { path: { episode_id: episodeId } },
        }),
      ),
  });
}

/** The film, its openings and its files. */
export function useMontage(episodeId: string, enabled: boolean) {
  return useQuery({
    queryKey: [...one(episodeId), "montage"],
    enabled,
    queryFn: async () =>
      unwrap(
        await browserApi.GET("/api/v1/episodes/{episode_id}/montage", {
          params: { path: { episode_id: episodeId } },
        }),
      ),
  });
}

export function useEpisodeCosts(episodeId: string, enabled: boolean) {
  return useQuery({
    queryKey: [...one(episodeId), "costs"],
    enabled,
    queryFn: async () =>
      unwrap(
        await browserApi.GET("/api/v1/episodes/{episode_id}/costs", {
          params: { path: { episode_id: episodeId } },
        }),
      ),
  });
}

export interface StepRequest {
  step: LaunchableStep;
  note?: string;
  shots?: string[];
  /** Also the images the comparison says are wrong, each with its remark. */
  mend?: boolean;
}

/** What launching a step would make and cost. */
export function useStepEstimate(episodeId: string, request: StepRequest | null) {
  const body = {
    note: request?.note ?? "",
    shots: request?.shots ?? [],
    mend: request?.mend ?? false,
  };
  return useQuery({
    queryKey: [...one(episodeId), "estimate", request?.step, body],
    enabled: request !== null,
    retry: false,
    placeholderData: keepPreviousData,
    queryFn: async () =>
      unwrap(
        await browserApi.POST("/api/v1/episodes/{episode_id}/steps/{step}/estimate", {
          params: { path: { episode_id: episodeId, step: request!.step } },
          body,
        }),
      ),
  });
}

/** The episode a decision answered with, on screen at once; what it holds is read again. */
function show(queryClient: QueryClient, episode: Episode): void {
  queryClient.setQueryData(one(episode.id), episode);
  void queryClient.invalidateQueries({
    queryKey: ["episodes"],
    predicate: (q) => !(q.queryKey[1] === "one" && q.queryKey.length === 3),
  });
  void queryClient.invalidateQueries({ queryKey: ["budget"] });
}

export function useCreateEpisode(universeId: string | null | undefined) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (body: { intent: string; target_seconds: number }) =>
      unwrap(
        await browserApi.POST("/api/v1/universes/{universe_id}/episodes", {
          params: { path: { universe_id: universeId! }, header: key() },
          body: { title: "", ...body },
        }),
      ),
    onSuccess: (episode) => show(queryClient, episode),
  });
}

export function useUpdateEpisode(episodeId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (body: Schemas["EpisodePatch"]) =>
      unwrap(
        await browserApi.PATCH("/api/v1/episodes/{episode_id}", {
          params: { path: { episode_id: episodeId } },
          body,
        }),
      ),
    onSuccess: (episode) => show(queryClient, episode),
  });
}

/** Launches a step at the price agreed to. */
export function useLaunchStep(episodeId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({ step, note, shots, mend, usd }: StepRequest & { usd: number | null }) =>
      unwrap(
        await browserApi.POST("/api/v1/episodes/{episode_id}/steps/{step}", {
          params: { path: { episode_id: episodeId, step }, header: key() },
          body: { note: note ?? "", shots: shots ?? [], mend: mend ?? false, confirm_usd: usd },
        }),
      ),
    onSuccess: (episode) => show(queryClient, episode),
  });
}

/** A person's word at a gate: approve, or say what to change (which launches it again). */
export function useDecideGate(episodeId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({
      gate,
      note,
      shots,
      usd,
    }: {
      gate: Gate;
      /** What to change; none: approved. */
      note?: string;
      shots?: string[];
      usd?: number | null;
    }) =>
      unwrap(
        await browserApi.POST("/api/v1/episodes/{episode_id}/gates/{gate}", {
          params: { path: { episode_id: episodeId, gate }, header: key() },
          body: {
            decision: note ? "changes" : "approve",
            note: note ?? "",
            shots: shots ?? [],
            mend: false,
            confirm_usd: usd ?? null,
          },
        }),
      ),
    onSuccess: (episode) => {
      show(queryClient, episode);
      void queryClient.invalidateQueries({ queryKey: ["change-sets"] });
      void queryClient.invalidateQueries({ queryKey: ["universes"] });
    },
  });
}

/** Cancel, retry, catch up with the canon, or put the episode away. */
export function useEpisodeAction(episodeId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (action: "cancel" | "retry" | "catch-up" | "abandon") => {
      const params = { params: { path: { episode_id: episodeId } } };
      switch (action) {
        case "cancel":
          return unwrap(await browserApi.POST("/api/v1/episodes/{episode_id}/cancel", params));
        case "retry":
          return unwrap(await browserApi.POST("/api/v1/episodes/{episode_id}/retry", params));
        case "catch-up":
          return unwrap(await browserApi.POST("/api/v1/episodes/{episode_id}/catch-up", params));
        case "abandon":
          return unwrap(await browserApi.POST("/api/v1/episodes/{episode_id}/abandon", params));
      }
    },
    onSuccess: (episode) => show(queryClient, episode),
  });
}

export function useSaveScript(episodeId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (story: Story) =>
      unwrap(
        await browserApi.PUT("/api/v1/episodes/{episode_id}/script", {
          params: { path: { episode_id: episodeId } },
          body: { story },
        }),
      ),
    onSuccess: (episode) => {
      show(queryClient, episode);
      void queryClient.invalidateQueries({ queryKey: ["change-sets"] });
    },
  });
}

// ------------------------------------------------------------------ shots
export function useEditShot() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({ shotId, changes }: { shotId: string; changes: ShotChanges }) =>
      unwrap(
        await browserApi.PATCH("/api/v1/shots/{shot_id}", {
          params: { path: { shot_id: shotId } },
          body: changes,
        }),
      ),
    onSuccess: (episode) => show(queryClient, episode),
  });
}

/** Another key image for a shot; null: the last one made. */
export function useChooseImage() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({ shotId, assetId }: { shotId: string; assetId: string | null }) =>
      unwrap(
        await browserApi.PUT("/api/v1/shots/{shot_id}/image", {
          params: { path: { shot_id: shotId } },
          body: { asset_id: assetId },
        }),
      ),
    onSuccess: (episode) => show(queryClient, episode),
  });
}

/** The references of the clip that films a shot, and of its key image. */
export function useSetReferences() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({ unitId, overrides }: { unitId: string; overrides: ReferenceOverride[] }) =>
      unwrap(
        await browserApi.PUT("/api/v1/generation-units/{unit_id}/reference-overrides", {
          params: { path: { unit_id: unitId } },
          body: { overrides },
        }),
      ),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["episodes"] }),
  });
}

/** « Ouvrir dans le Lab »: an exploration that starts from the shot. */
export function useShotToLab() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (shotId: string) =>
      unwrap(
        await browserApi.POST("/api/v1/shots/{shot_id}/lab", {
          params: { path: { shot_id: shotId } },
        }),
      ),
    // Its page opens at once: the list behind it is read again meanwhile (ST-29).
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["explorations"] }),
  });
}

// ------------------------------------------------------------------ the montage
/** The shot the « moment fort » opening shows first; null: the studio's choice. */
export function useSetMoment(episodeId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (shotId: string | null) =>
      unwrap(
        await browserApi.PATCH("/api/v1/episodes/{episode_id}/montage", {
          params: { path: { episode_id: episodeId } },
          body: { moment_shot_id: shotId },
        }),
      ),
    onSuccess: (episode) => show(queryClient, episode),
  });
}

// ------------------------------------------------------------------ takes
/** The ways to repair a take, each with its price; null: not asked yet. */
export function useRepairs(episodeId: string, takeId: string | null, defects?: string[]) {
  return useQuery({
    queryKey: [...one(episodeId), "repairs", takeId, defects ?? null],
    enabled: takeId !== null,
    retry: false,
    queryFn: async () =>
      unwrap(
        await browserApi.GET("/api/v1/takes/{take_id}/repairs", {
          params: { path: { take_id: takeId! }, query: { defects } },
        }),
      ),
  });
}

/** What a person sees wrong at a moment of a take: a defect like the studio's (M7-02). */
export function useNoteTake() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({ takeId, ...body }: { takeId: string } & Schemas["NoteIn"]) =>
      unwrap(
        await browserApi.POST("/api/v1/takes/{take_id}/notes", {
          params: { path: { take_id: takeId }, header: key() },
          body,
        }),
      ),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["episodes"] }),
  });
}

/** Says that a defect is none, or that it counts again. */
export function useJudgeDefect() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({ id, status }: { id: string; status: "open" | "wontfix" }) =>
      unwrap(
        await browserApi.PATCH("/api/v1/defects/{defect_id}", {
          params: { path: { defect_id: id } },
          body: { status },
        }),
      ),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["episodes"] }),
  });
}

/** Launches a repair at the price agreed to: another take, checked as any clip. */
export function useRepairTake() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (r: {
      takeId: string;
      option: RepairOption;
      /** Only these defects; by default those that count. */
      defects?: string[];
      note: string;
      usd: number | null;
    }) =>
      unwrap(
        await browserApi.POST("/api/v1/takes/{take_id}/repairs", {
          params: { path: { take_id: r.takeId }, header: key() },
          body: {
            operator: r.option.operator,
            shot: r.option.shot,
            line: r.option.line,
            defects: r.defects ?? null,
            note: r.note,
            confirm_usd: r.usd,
          },
        }),
      ),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["episodes"] });
      void queryClient.invalidateQueries({ queryKey: ["budget"] });
    },
  });
}

/** Keeps takes (they become the clips of their shots), or sets one aside. */
export function useReviewTakes() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({
      takeIds,
      verdict,
      reasons = [],
    }: {
      takeIds: string[];
      verdict: "accept" | "reject";
      reasons?: string[];
    }) => {
      for (const id of takeIds) {
        unwrap(
          await browserApi.POST("/api/v1/reviews", {
            body: { item_type: "take", item_id: id, verdict, reasons, note: null },
          }),
        );
      }
    },
    // Even after a failure: the ones before it are kept.
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["episodes"] }),
  });
}

// ------------------------------------------------------------------ a shot and its takes (S15)
/** What the studio read in a take, on the time of the clip; null: nothing to read yet. */
export function useTakeReading(episodeId: string, takeId: string | null) {
  return useQuery({
    queryKey: [...one(episodeId), "reading", takeId],
    enabled: takeId !== null,
    queryFn: async () =>
      unwrap(
        await browserApi.GET("/api/v1/takes/{take_id}/reading", {
          params: { path: { take_id: takeId! } },
        }),
      ),
  });
}

/** The videos of the Lab, seen from a clip: those that fit it first. */
export function useLabVideos(episodeId: string, unitId: string | null) {
  return useQuery({
    queryKey: [...one(episodeId), "lab-videos", unitId],
    enabled: unitId !== null,
    // The Lab films without telling the episode.
    refetchOnMount: "always",
    queryFn: async () =>
      unwrap(
        await browserApi.GET("/api/v1/generation-units/{unit_id}/lab-videos", {
          params: { path: { unit_id: unitId! } },
        }),
      ),
  });
}

/** A video of the Lab becomes a take of the clip, checked like the others. */
export function useAdoptVideo() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (a: { unitId: string; generationId: string; usd: number | null }) =>
      unwrap(
        await browserApi.POST("/api/v1/takes/adopt", {
          params: { header: key() },
          body: { unit_id: a.unitId, generation_id: a.generationId, confirm_usd: a.usd },
        }),
      ),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["episodes"] });
      void queryClient.invalidateQueries({ queryKey: ["budget"] });
    },
  });
}
