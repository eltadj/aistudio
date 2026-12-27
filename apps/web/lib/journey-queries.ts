"use client";
/**
 * Server data of the guided journey (docs/plan.md 17.7, S5; L1-07): the draft's profile and
 * Claude's proposal, the chosen concept, the character sheet, tags and metadata. Keys start
 * with "entities", "explorations", "generations" or "budget", so the event stream's notices
 * refresh them (lib/stream.ts).
 */
import {
  keepPreviousData,
  type QueryClient,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { ApiError, browserApi, unwrap } from "./browser-api";
import type { CapsuleItem } from "./capsule";
import type { Direction, DirectionsBody } from "./directions";
import {
  type OutputAttrs,
  type Profile,
  type SheetChoice,
  type SheetSetRequest,
  slugify,
} from "./journey";
import type { Manner } from "./studio-model";
import { key, showLaunched } from "./lab-queries";
import type { ApiPromptDoc } from "./prompt-doc";
import type { VoiceDialogueBody } from "./voice-queries";

// ------------------------------------------------------------------ profile (step 3)
/** The draft's profile revisions, latest first. */
export function useProfiles(entityId: string | null | undefined) {
  return useQuery({
    queryKey: ["entities", entityId, "profile"],
    enabled: Boolean(entityId),
    queryFn: async () =>
      unwrap(
        await browserApi.GET("/api/v1/entities/{entity_id}/profile", {
          params: { path: { entity_id: entityId! }, query: { limit: 1 } },
        }),
      ),
  });
}

export interface StructureBody {
  action: "structure_profile";
  entity_id: string;
  description: ApiPromptDoc;
  asset_ids: string[];
  mode: "director" | "copilot" | "autopilot";
}

export interface VoiceBriefBody {
  action: "voice_brief";
  entity_id: string;
  notes: string;
  mode: "director" | "copilot" | "autopilot";
}

/** The guide of the images about to become the universe's style (L2-06). */
export interface StyleGuideBody {
  action: "style_guide";
  universe_id: string;
  asset_ids: string[];
  mode: "director" | "copilot" | "autopilot";
}

export interface CompareIdentityBody {
  action: "compare_identity";
  entity_id: string;
  asset_id: string;
  mode: "director" | "copilot" | "autopilot";
}

/** What a Claude action would reserve (`POST /assist/estimate`); nothing is called. */
export function useAssistEstimate(
  body:
    | StructureBody
    | { action: "suggest_tags"; output_ids: string[] }
    | VoiceBriefBody
    | CompareIdentityBody
    | DirectionsBody
    | StyleGuideBody
    | VoiceDialogueBody
    | null,
) {
  return useQuery({
    queryKey: ["budget", "assist", body],
    enabled: body !== null,
    placeholderData: keepPreviousData,
    retry: false,
    queryFn: async () => unwrap(await browserApi.POST("/api/v1/assist/estimate", { body: body! })),
  });
}

/** Claude structures the description into a profile: a proposal, nothing is saved. */
export function useStructureProfile() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({ confirm_usd, ...body }: StructureBody & { confirm_usd: number | null }) =>
      unwrap(
        await browserApi.POST("/api/v1/assist/structure-profile", {
          params: { header: key() },
          body: { ...body, confirm_usd },
        }),
      ),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["budget"] }),
  });
}

/** Applying a profile: a new revision, the draft renamed (the slug follows when it is free)
 * and the exploration titled after it. */
export function useApplyProfile(entityId: string | null | undefined, explorationId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (profile: Profile) => {
      const id = entityId!;
      const revision = unwrap(
        await browserApi.POST("/api/v1/entities/{entity_id}/profile", {
          params: { path: { entity_id: id }, header: key() },
          body: { profile },
        }),
      );
      const slug = slugify(profile.name);
      let renamed = await browserApi.PATCH("/api/v1/entities/{entity_id}", {
        params: { path: { entity_id: id }, header: key() },
        body: slug ? { name: profile.name, slug } : { name: profile.name },
      });
      // The slug is taken in this universe: the name changes, the slug stays provisional.
      const slugKept = renamed.response.status === 409;
      if (slugKept) {
        renamed = await browserApi.PATCH("/api/v1/entities/{entity_id}", {
          params: { path: { entity_id: id }, header: key() },
          body: { name: profile.name },
        });
      }
      unwrap(renamed);
      unwrap(
        await browserApi.PATCH("/api/v1/explorations/{exploration_id}", {
          params: { path: { exploration_id: explorationId }, header: key() },
          body: { title: profile.name },
        }),
      );
      return { revision, slugKept };
    },
    onSuccess: () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: ["entities"] }),
        queryClient.invalidateQueries({ queryKey: ["explorations"] }),
        queryClient.invalidateQueries({ queryKey: ["universes"] }),
      ]),
  });
}

// ------------------------------------------------------------------ concept (step 6)
export function useChooseConcept(explorationId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (outputId: string) =>
      unwrap(
        await browserApi.POST("/api/v1/explorations/{exploration_id}/concept", {
          params: { path: { exploration_id: explorationId }, header: key() },
          body: { output_id: outputId },
        }),
      ),
    onSuccess: (result) => {
      queryClient.setQueryData(["explorations", "one", explorationId], result.exploration);
      return Promise.all([
        queryClient.invalidateQueries({ queryKey: ["explorations"] }),
        queryClient.invalidateQueries({ queryKey: ["generations"] }),
        queryClient.invalidateQueries({ queryKey: ["entities"] }),
        queryClient.invalidateQueries({ queryKey: ["autopilot"] }),
      ]);
    },
  });
}

// ------------------------------------------------------------------ sheet (step 7)
/** Every set of the kind with its cells, the sets asked priced, and their total. */
export function useSheetEstimate(
  explorationId: string,
  body: { backend_id: string; params: Manner; sets: SheetSetRequest[] } | null,
) {
  return useQuery({
    queryKey: ["budget", "sheet", explorationId, body],
    enabled: body !== null,
    placeholderData: keepPreviousData,
    retry: false,
    queryFn: async () =>
      unwrap(
        await browserApi.POST("/api/v1/explorations/{exploration_id}/character-sheet/estimate", {
          params: { path: { exploration_id: explorationId } },
          body: body!,
        }),
      ),
  });
}

export function useLaunchSheet(explorationId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (body: {
      backend_id: string;
      /** How the model works (its quality…); the sheet sets the frame. */
      params: Manner;
      sets: SheetSetRequest[];
      confirm_usd: number | null;
    }) =>
      unwrap(
        await browserApi.POST("/api/v1/explorations/{exploration_id}/character-sheet", {
          params: { path: { exploration_id: explorationId }, header: key() },
          body,
        }),
      ),
    onSuccess: (sheet) => showLaunched(queryClient, explorationId, sheet.generations),
  });
}

export type SheetSignal = "pause" | "resume" | "cancel";

export function useSheetSignal() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({ sheetId, signal }: { sheetId: string; signal: SheetSignal }) =>
      unwrap(
        await browserApi.POST("/api/v1/character-sheets/{sheet_id}/{signal}", {
          params: { path: { sheet_id: sheetId, signal } },
        }),
      ),
    onSuccess: (_, { sheetId, signal }) =>
      queryClient.setQueryData(
        ["workflows", `character-sheet-${sheetId}`],
        (was: { paused: boolean } | undefined) => was && { ...was, paused: signal === "pause" },
      ),
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: ["workflows"] });
      return queryClient.invalidateQueries({ queryKey: ["generations"] });
    },
  });
}

/** The image kept for each cell of the exploration's sheets (ADR 0008). */
export function useSheetChoices(explorationId: string) {
  return useQuery({
    queryKey: ["explorations", explorationId, "sheet-cells"],
    queryFn: async () =>
      unwrap(
        await browserApi.GET("/api/v1/explorations/{exploration_id}/character-sheet/cells", {
          params: { path: { exploration_id: explorationId } },
        }),
      ).items,
  });
}

export interface CellTarget {
  set: string;
  cell: string;
}

/** Shows a cell's answer at once, from the server's own response: the lists follow by
 * themselves, and nobody waits for them before validating the next image (ST-25). */
async function showChoice(
  queryClient: QueryClient,
  explorationId: string,
  cell: CellTarget,
  choice: SheetChoice | null,
) {
  const queryKey = ["explorations", explorationId, "sheet-cells"];
  await queryClient.cancelQueries({ queryKey }); // a read under way would bring the old one back
  queryClient.setQueryData<SheetChoice[]>(queryKey, (items) => [
    ...(items ?? []).filter((c) => c.set !== cell.set || c.cell !== cell.cell),
    ...(choice ? [choice] : []),
  ]);
}

function refreshCells(queryClient: QueryClient, explorationId: string) {
  for (const queryKey of [
    ["explorations", explorationId, "sheet-cells"],
    ["generations"],
    ["entities"],
    ["autopilot"], // it may have waited for this decision (L2-09)
  ]) {
    void queryClient.invalidateQueries({ queryKey });
  }
}

/** Keep an image for a cell; a suspicious one answers 409 `cell_check_required` unless
 * `confirm` (the person saw the warnings). */
export function useChooseCell(explorationId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({
      set,
      cell,
      outputId,
      confirm,
    }: CellTarget & { outputId: string; confirm: boolean }) =>
      unwrap(
        await browserApi.PUT(
          "/api/v1/explorations/{exploration_id}/character-sheet/cells/{set_key}/{cell_key}",
          {
            params: { path: { exploration_id: explorationId, set_key: set, cell_key: cell } },
            body: { output_id: outputId, confirm },
          },
        ),
      ),
    onSuccess: (choice, cell) => showChoice(queryClient, explorationId, cell, choice),
    onSettled: () => refreshCells(queryClient, explorationId),
  });
}

/** Keep an image for a cell and approve it as a reference of the character, in one gesture
 * (ST-15); the cell's former reference retires unless it is an anchor. */
export function useApproveCell(explorationId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({
      set,
      cell,
      outputId,
      confirm,
    }: CellTarget & { outputId: string; confirm: boolean }) =>
      unwrap(
        await browserApi.POST(
          "/api/v1/explorations/{exploration_id}/character-sheet/cells/{set_key}/{cell_key}/approve",
          {
            params: { path: { exploration_id: explorationId, set_key: set, cell_key: cell } },
            body: { output_id: outputId, confirm },
          },
        ),
      ),
    onSuccess: async ({ choice, item, retired }, cell) => {
      const board = ["entities", item.entity_id, "capsule", "board"];
      await queryClient.cancelQueries({ queryKey: board });
      queryClient.setQueryData<CapsuleItem[]>(
        board,
        (items) =>
          items && [
            item,
            ...items
              .filter((i) => i.id !== item.id)
              .map((i) => (retired.includes(i.id) ? { ...i, status: "retired" as const } : i)),
          ],
      );
      await showChoice(queryClient, explorationId, cell, choice);
    },
    onSettled: () => refreshCells(queryClient, explorationId),
  });
}

/** « Ne plus valider »: no image is kept any more, and its reference is retired (ST-25). */
export function useClearCell(explorationId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({ set, cell }: CellTarget) => {
      const result = await browserApi.DELETE(
        "/api/v1/explorations/{exploration_id}/character-sheet/cells/{set_key}/{cell_key}",
        { params: { path: { exploration_id: explorationId, set_key: set, cell_key: cell } } },
      );
      if (result.error !== undefined) throw new ApiError(result.response.status, result.error);
    },
    onSuccess: async (_, cell) => {
      // Its reference is retired with it: what is approved comes from the server first.
      await queryClient.invalidateQueries({ queryKey: ["entities"] });
      await showChoice(queryClient, explorationId, cell, null);
    },
    onSettled: () => refreshCells(queryClient, explorationId),
  });
}

/** The warnings a 409 `cell_check_required` carries. */
export function cellCheckIssues(error: unknown): string[] | null {
  if (!(error instanceof ApiError) || error.status !== 409) return null;
  const body = (error.problem ?? {}) as { code?: string; issues?: { message: string }[] };
  return body.code === "cell_check_required" ? (body.issues ?? []).map((i) => i.message) : null;
}

// ------------------------------------------------------------------ tags (steps 8 and 9)
/** One change applied to a selection: tags added and removed, metadata set. */
export function useBulkOutputs() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (body: {
      output_ids: string[];
      add_tags?: string[];
      remove_tags?: string[];
      attrs?: Partial<OutputAttrs>;
      state?: "new" | "kept" | "rejected";
    }) =>
      unwrap(
        await browserApi.POST("/api/v1/generation-outputs/bulk", {
          params: { header: key() },
          body: {
            output_ids: body.output_ids,
            add_tags: body.add_tags ?? [],
            remove_tags: body.remove_tags ?? [],
            attrs: body.attrs ? { ...body.attrs, ir_version: "1" } : undefined,
            state: body.state,
          },
        }),
      ),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["generations"] }),
  });
}

/** The archivist suggests tags and reads the metadata of outputs; stored as suggestions. */
export function useSuggestTags() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (body: { output_ids: string[]; confirm_usd: number | null }) =>
      unwrap(
        await browserApi.POST("/api/v1/assist/suggest-tags", {
          params: { header: key() },
          body: { action: "suggest_tags", ...body },
        }),
      ),
    onSettled: () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: ["generations"] }),
        queryClient.invalidateQueries({ queryKey: ["budget"] }),
      ]),
  });
}

// ------------------------------------------------------------------ voice (step 11)
/** Claude writes a voice description and a test line: a proposal, nothing is saved. */
export function useVoiceBrief() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (body: VoiceBriefBody & { confirm_usd: number | null }) =>
      unwrap(
        await browserApi.POST("/api/v1/assist/voice-brief", {
          params: { header: key() },
          body,
        }),
      ),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["budget"] }),
  });
}

// ------------------------------------------------------------------ identity (ST-17)
/** Claude compares an image with the approved references, aspect by aspect: a description,
 * no score; nothing is saved and the decision stays a person's. */
export function useCompareIdentity() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (body: CompareIdentityBody & { confirm_usd: number | null }) =>
      unwrap(
        await browserApi.POST("/api/v1/assist/compare-identity", {
          params: { header: key() },
          body,
        }),
      ),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["budget"] }),
  });
}

/** « Choisir cette voix »: the preview becomes the entity's voice (approved, role voice). */
export function useChooseVoice(explorationId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({ outputId, entityId }: { outputId: string; entityId?: string }) =>
      unwrap(
        await browserApi.POST("/api/v1/explorations/{exploration_id}/voice", {
          params: { path: { exploration_id: explorationId }, header: key() },
          body: { output_id: outputId, ...(entityId ? { entity_id: entityId } : {}) },
        }),
      ),
    onSuccess: () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: ["entities"] }),
        queryClient.invalidateQueries({ queryKey: ["generations"] }),
        queryClient.invalidateQueries({ queryKey: ["explorations"] }),
      ]),
  });
}

/** Whether an error is the API refusing because something is missing (409). */
export function isConflict(error: unknown): boolean {
  return error instanceof ApiError && error.status === 409;
}

// ------------------------------------------------------------------ directions (ST-20, L2-06)
/** Claude proposes directions for a place or looks for the universe: a proposal, nothing is
 * generated or saved. */
export function useDirections() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (
      body: DirectionsBody & { confirm_usd: number | null },
    ): Promise<{ directions: Direction[] }> =>
      body.action === "style_directions"
        ? unwrap(
            await browserApi.POST("/api/v1/assist/style-directions", {
              params: { header: key() },
              body,
            }),
          )
        : unwrap(
            await browserApi.POST("/api/v1/assist/location-directions", {
              params: { header: key() },
              body,
            }),
          ),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["budget"] }),
  });
}

// ------------------------------------------------------------------ style (L2-06)
/** Claude writes the guide of the images given: a proposal, edited then adopted by hand. */
export function useStyleGuide() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (body: StyleGuideBody & { confirm_usd: number | null }) =>
      unwrap(
        await browserApi.POST("/api/v1/assist/style-guide", { params: { header: key() }, body }),
      ),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["budget"] }),
  });
}

/** The universe's official art direction: a person's decision. */
export function useAdoptStyle(universeId: string | undefined) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (body: { anchors: string[]; guide: string }) =>
      unwrap(
        await browserApi.PUT("/api/v1/universes/{universe_id}/style", {
          params: { path: { universe_id: universeId! }, header: key() },
          body,
        }),
      ),
    // Every composer's references follow the new style.
    onSuccess: () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: ["universes"] }),
        queryClient.invalidateQueries({ queryKey: ["references"] }),
      ]),
  });
}
