"use client";
/**
 * Creative Lab server data (docs/plan.md 16 and 17.5): explorations, the model catalog, the
 * reference plan, estimates, launches and the gallery feed. Keys start with "explorations",
 * "generations" or "budget", so the event stream's notices refresh them (lib/stream.ts).
 */
import {
  type InfiniteData,
  type QueryClient,
  keepPreviousData,
  useInfiniteQuery,
  useMutation,
  useQueries,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { browserApi, unwrap } from "./browser-api";
import {
  type ExplorationFilters,
  type ExplorationKind,
  type GalleryFilter,
  type GenerationOutput,
  type GenerationSpec,
  type ReferenceOverride,
  filterStates,
} from "./lab";
import type { Generation } from "./lab";
import type { FirstFrame } from "./opening";
import type { ApiPromptDoc } from "./prompt-doc";

const EXPLORATIONS_PAGE = 48;
const FEED_PAGE = 20;
/** A journey's steps read the whole exploration (the API's largest page): with one page of the
 * gallery, a sheet lost its validated images after a few « Refaire » (ST-25). */
const WHOLE_PAGE = 200;
/** Pause before a changed composition asks for a new plan or estimate. */
export const COMPOSE_DELAY_MS = 300;

export function key(): { "Idempotency-Key": string } {
  return { "Idempotency-Key": crypto.randomUUID() };
}

/** `value` once it has stopped changing for `ms` (compared as JSON). */
export function useDebounced<T>(value: T, ms = COMPOSE_DELAY_MS): T {
  const json = JSON.stringify(value);
  const [settled, setSettled] = useState(json);
  useEffect(() => {
    if (json === settled) return;
    const timer = setTimeout(() => setSettled(json), ms);
    return () => clearTimeout(timer);
  }, [json, settled, ms]);
  return (json === settled ? value : JSON.parse(settled)) as T;
}

// ------------------------------------------------------------------ explorations
export function useExplorations(universeId: string | undefined, filters: ExplorationFilters) {
  return useInfiniteQuery({
    queryKey: ["explorations", universeId, filters],
    enabled: Boolean(universeId),
    placeholderData: keepPreviousData,
    initialPageParam: null as string | null,
    queryFn: async ({ pageParam }) =>
      unwrap(
        await browserApi.GET("/api/v1/universes/{universe_id}/explorations", {
          params: {
            path: { universe_id: universeId! },
            query: {
              ...(filters.kind ? { kind: [filters.kind] } : {}),
              status: filters.archived ? "archived" : "active",
              limit: EXPLORATIONS_PAGE,
              ...(pageParam ? { cursor: pageParam } : {}),
            },
          },
        }),
      ),
    getNextPageParam: (page) => page.next_cursor ?? null,
  });
}

/** Stored files by id, in the order asked; undefined until they are all read. */
export function useAssets(ids: readonly string[]) {
  return useQueries({
    queries: ids.map((id) => ({
      queryKey: ["assets", id],
      staleTime: Infinity, // content-addressed: an asset never changes
      queryFn: async () =>
        unwrap(
          await browserApi.GET("/api/v1/assets/{asset_id}", { params: { path: { asset_id: id } } }),
        ),
    })),
    combine: (all) => {
      const data = all.flatMap((q) => (q.data ? [q.data] : []));
      return { pending: all.some((q) => q.isPending), data };
    },
  });
}

export function useExploration(explorationId: string) {
  return useQuery({
    queryKey: ["explorations", "one", explorationId],
    queryFn: async () =>
      unwrap(
        await browserApi.GET("/api/v1/explorations/{exploration_id}", {
          params: { path: { exploration_id: explorationId } },
        }),
      ),
  });
}

export function useCreateExploration(universeId: string | undefined) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (kind: ExplorationKind) =>
      unwrap(
        await browserApi.POST("/api/v1/universes/{universe_id}/explorations", {
          params: { path: { universe_id: universeId! }, header: key() },
          body: { kind },
        }),
      ),
    // Its page opens at once: the list behind it is read again meanwhile (ST-29).
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["explorations"] }),
  });
}

export function useUpdateExploration(explorationId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (patch: {
      mode?: "director" | "copilot" | "autopilot";
      status?: "active" | "archived";
      title?: string;
      /** The journey step to reopen (S5). */
      step?: number;
      /** What the creator wrote and imported (step 2). */
      brief?: { prompt: ApiPromptDoc; asset_ids: string[]; wearer_id?: string | null };
    }) =>
      unwrap(
        await browserApi.PATCH("/api/v1/explorations/{exploration_id}", {
          params: { path: { exploration_id: explorationId }, header: key() },
          body: patch,
        }),
      ),
    onSuccess: (exploration) => {
      queryClient.setQueryData(["explorations", "one", explorationId], exploration);
      // Another mode takes the exploration back from the Autopilot (L2-09).
      void queryClient.invalidateQueries({ queryKey: ["autopilot"] });
      return queryClient.invalidateQueries({ queryKey: ["explorations"] });
    },
  });
}

// ------------------------------------------------------------------ composer
export function useCapabilities() {
  return useQuery({
    queryKey: ["capabilities"],
    staleTime: Infinity,
    queryFn: async () => unwrap(await browserApi.GET("/api/v1/capabilities")),
  });
}

export function useCameraPresets() {
  return useQuery({
    queryKey: ["references", "camera-presets"],
    staleTime: Infinity,
    queryFn: async () => unwrap(await browserApi.GET("/api/v1/references/camera-presets")),
  });
}

export interface PlanBody {
  universe_id: string;
  prompt_doc: ApiPromptDoc;
  backend_id: string;
  operator: GenerationSpec["operator"];
  camera_preset?: string | null;
  /** The look of each mentioned character, when not their usual one (L2-02). */
  outfits: Record<string, string>;
  /** None when asked outside an exploration (a zone edited from the library). */
  exploration_id?: string;
  overrides: ReferenceOverride[];
  /** A video: the image it starts from, when the person says it (ST-38). */
  first_frame?: FirstFrame;
  /** A video that starts from an image: also send the references of whoever is mentioned. */
  bring_references?: boolean;
}

/** The references the planner proposes for the composition (`POST /references/plan`). */
export function useReferencePlan(body: PlanBody | null) {
  return useQuery({
    queryKey: ["references", "plan", body],
    enabled: body !== null,
    placeholderData: keepPreviousData,
    retry: false,
    queryFn: async () =>
      unwrap(
        await browserApi.POST("/api/v1/references/plan", {
          body: { ...body!, bring_references: body!.bring_references ?? false },
        }),
      ),
  });
}

/** What launching `spec` would cost; refreshed whenever spending changes ("budget"). */
export function useEstimate(spec: GenerationSpec | null) {
  return useQuery({
    queryKey: ["budget", "estimate", spec],
    enabled: spec !== null,
    placeholderData: keepPreviousData,
    retry: false,
    queryFn: async () =>
      unwrap(
        await browserApi.POST("/api/v1/generations/estimate", { body: { spec_draft: spec! } }),
      ),
  });
}

/** The estimates of several specs, in their order (directions of a place, ST-20). */
export function useEstimates(specs: readonly GenerationSpec[]) {
  return useQueries({
    queries: specs.map((spec) => ({
      queryKey: ["budget", "estimate", spec],
      retry: false,
      queryFn: async () =>
        unwrap(
          await browserApi.POST("/api/v1/generations/estimate", { body: { spec_draft: spec } }),
        ),
    })),
  });
}

export interface LaunchInput {
  exploration_id: string;
  spec_draft: GenerationSpec;
  prompt_doc: ApiPromptDoc | null;
  confirm_usd: number | null;
  parent_generation_id?: string | null;
  source_output_id?: string | null;
}

/**
 * What a launch the server accepted changes on screen: its generations lead the gallery at
 * once, and the lists refresh in the background. Not awaited: a mutation is pending until its
 * `onSuccess` settles, so a slow list would leave « Lancement… » on a launch already gone.
 */
export function showLaunched(
  queryClient: QueryClient,
  explorationId: string,
  generations: readonly Generation[],
): void {
  type Feed = InfiniteData<{ items: Generation[]; next_cursor?: string | null }>;
  queryClient.setQueriesData<Feed>(
    { queryKey: ["generations", "feed", explorationId, "all"] },
    (feed) => {
      const [first, ...rest] = feed?.pages ?? [];
      if (!feed || !first) return feed;
      const known = new Set(feed.pages.flatMap((p) => p.items.map((g) => g.id)));
      const fresh = generations.filter((g) => !known.has(g.id));
      return { ...feed, pages: [{ ...first, items: [...fresh, ...first.items] }, ...rest] };
    },
  );
  for (const key of ["generations", "budget", "explorations"]) {
    void queryClient.invalidateQueries({ queryKey: [key] });
  }
}

export function useLaunch() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (input: LaunchInput) =>
      unwrap(
        await browserApi.POST("/api/v1/generations", {
          params: { header: key() },
          body: input,
        }),
      ),
    onSuccess: (generation, input) => showLaunched(queryClient, input.exploration_id, [generation]),
  });
}

// ------------------------------------------------------------------ gallery and inspector
/** `whole`: every generation of the exploration is wanted, not the newest ones. */
export function useGenerationFeed(explorationId: string, filter: GalleryFilter, whole = false) {
  return useInfiniteQuery({
    queryKey: ["generations", "feed", explorationId, filter, ...(whole ? ["whole"] : [])],
    placeholderData: keepPreviousData,
    initialPageParam: null as string | null,
    queryFn: async ({ pageParam }) =>
      unwrap(
        await browserApi.GET("/api/v1/generations", {
          params: {
            query: {
              exploration_id: explorationId,
              ...(filter === "all" ? {} : { state: filterStates(filter) }),
              limit: whole ? WHOLE_PAGE : FEED_PAGE,
              ...(pageParam ? { cursor: pageParam } : {}),
            },
          },
        }),
      ),
    getNextPageParam: (page) => page.next_cursor ?? null,
  });
}

/** Spec, exact request and hash, every output, lineage (`GET /generations/{id}`). */
export function useGeneration(generationId: string | null) {
  return useQuery({
    queryKey: ["generations", "one", generationId],
    enabled: generationId !== null,
    placeholderData: keepPreviousData,
    queryFn: async () =>
      unwrap(
        await browserApi.GET("/api/v1/generations/{generation_id}", {
          params: { path: { generation_id: generationId! } },
        }),
      ),
  });
}

/** A generation as `GET /generations/{id}` returns it (the client reads tuples as arrays). */
export type GenerationDetailData = NonNullable<ReturnType<typeof useGeneration>["data"]>;

export function useUpdateOutput() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({
      outputId,
      ...patch
    }: {
      outputId: string;
      state?: "kept" | "rejected";
      rating?: number | null;
      tags?: string[];
      suggested_tags?: string[];
      /** Only the fields given change; a null clears that field. */
      attrs?: Partial<GenerationOutput["attrs"]>;
    }) =>
      unwrap(
        await browserApi.PATCH("/api/v1/generation-outputs/{output_id}", {
          params: { path: { output_id: outputId }, header: key() },
          body: { ...patch, attrs: patch.attrs ? { ...patch.attrs, ir_version: "1" } : undefined },
        }),
      ),
    onSuccess: () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: ["generations"] }),
        queryClient.invalidateQueries({ queryKey: ["explorations"] }),
      ]),
  });
}
