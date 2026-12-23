/** The stage of a place: read, built, saved as it is edited, and shown to a shot (M9-01, M9-02). */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";
import { browserApi, unwrap } from "./browser-api";
import type { StageCamera, StageContent, StageShot, StageView } from "./stage";
import { standing } from "./stage";
import { uploadFile } from "./upload";

const stageKey = (entityId: string | undefined) => ["stage", entityId] as const;
const SAVE_AFTER_MS = 700;
const whole = (answer: unknown) => answer as StageView;

export function useStage(entityId: string | undefined) {
  return useQuery({
    queryKey: stageKey(entityId),
    enabled: Boolean(entityId),
    queryFn: async () =>
      whole(
        unwrap(
          await browserApi.GET("/api/v1/entities/{entity_id}/stage", {
            params: { path: { entity_id: entityId! } },
          }),
        ),
      ),
  });
}

export function useCreateStage(entityId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async () =>
      whole(
        unwrap(
          await browserApi.POST("/api/v1/entities/{entity_id}/stage", {
            params: { path: { entity_id: entityId } },
          }),
        ),
      ),
    onSuccess: (view) => queryClient.setQueryData(stageKey(entityId), view),
  });
}

async function save(stageId: string, content: StageContent): Promise<StageView> {
  return whole(
    unwrap(
      await browserApi.PUT("/api/v1/stages/{stage_id}", {
        params: { path: { stage_id: stageId } },
        body: {
          scenery: content.scenery,
          marks: content.marks,
          // The view of a camera is the server's to say.
          cameras: content.cameras.map((c) => ({ ...c, plate: null })),
        },
      }),
    ),
  );
}

export type StageDraft = {
  content: StageContent;
  state: "saved" | "saving" | "failed";
  error: Error | null;
  canUndo: boolean;
  /** `together`: part of the same gesture as the change before it, undone with it. */
  change: (next: (content: StageContent) => StageContent, together?: boolean) => void;
  undo: () => void;
  retry: () => void;
  /** Saves now, when something is not. */
  flush: () => Promise<void>;
};

const contentOf = (view: StageView): StageContent => ({
  scenery: view.stage!.scenery,
  marks: view.stage!.marks,
  cameras: view.stage!.cameras,
});

/** The stage as a person edits it: every change is kept, then saved by itself. */
export function useStageDraft(entityId: string, view: StageView): StageDraft {
  const queryClient = useQueryClient();
  const stageId = view.stage!.id;
  const [content, setContent] = useState(() => contentOf(view));
  const [past, setPast] = useState<StageContent[]>([]);
  const [state, setState] = useState<StageDraft["state"]>("saved");
  const [error, setError] = useState<Error | null>(null);
  const latest = useRef(content);
  const saved = useRef(content);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const saving = useRef<Promise<void> | null>(null);

  const flush = useCallback(async () => {
    if (timer.current) clearTimeout(timer.current);
    timer.current = null;
    while (saving.current) await saving.current;
    if (latest.current === saved.current) return setState("saved"); // undone before it was sent
    const sent = latest.current;
    const run = async () => {
      setState("saving");
      try {
        const answer = await save(stageId, sent);
        saved.current = sent;
        setError(null);
        queryClient.setQueryData(stageKey(entityId), answer);
        if (latest.current === sent) setState("saved");
      } catch (e) {
        setError(e as Error);
        setState("failed");
        throw e;
      }
    };
    saving.current = run().finally(() => {
      saving.current = null;
    });
    await saving.current;
  }, [entityId, queryClient, stageId]);

  const keep = useCallback(
    (next: StageContent) => {
      latest.current = next;
      setContent(next);
      setState("saving");
      if (timer.current) clearTimeout(timer.current);
      timer.current = setTimeout(() => void flush().catch(() => undefined), SAVE_AFTER_MS);
    },
    [flush],
  );

  const change = useCallback<StageDraft["change"]>(
    (next, together = false) => {
      const before = latest.current;
      const after = next(before);
      if (after === before) return;
      if (!together) setPast((p) => [...p.slice(-49), before]);
      keep(after);
    },
    [keep],
  );

  const undo = useCallback(() => {
    const before = past.at(-1);
    if (!before) return;
    setPast(past.slice(0, -1));
    keep(before);
  }, [past, keep]);

  // Leaving the screen saves what waits.
  useEffect(
    () => () => {
      if (timer.current) void flush().catch(() => undefined);
    },
    [flush],
  );

  return {
    content,
    state,
    error,
    canUndo: past.length > 0,
    change,
    undo,
    retry: () => void flush().catch(() => undefined),
    flush,
  };
}

/** « Utiliser cette vue »: draws what the camera of the shot sees, and gives it to the shot. */
export function useShowToShot(entityId: string, draft: StageDraft, view: StageView) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({ shot, camera }: { shot: StageShot; camera: StageCamera }) => {
      const { renderView, standingOf } = await import("./stage-3d");
      const people = standing(shot, draft.content.marks).map(({ figure, mark }) =>
        standingOf(figure, mark, camera),
      );
      const picture = await renderView(draft.content.scenery, people, camera, shot.aspect);
      draft.change((content) =>
        content.cameras.some((c) => c.id === camera.id)
          ? content
          : { ...content, cameras: [...content.cameras, camera] },
      );
      await draft.flush();
      const asset = await uploadFile(new File([picture], `${shot.key}.png`, { type: "image/png" }));
      return whole(
        unwrap(
          await browserApi.POST("/api/v1/stages/{stage_id}/plates", {
            params: { path: { stage_id: view.stage!.id } },
            body: { camera_id: camera.id, asset_id: asset.id },
          }),
        ),
      );
    },
    onSuccess: (answer) => {
      queryClient.setQueryData(stageKey(entityId), answer);
      void queryClient.invalidateQueries({ queryKey: ["episodes"] });
    },
  });
}

/** Where somebody of a shot stands: a mark of the stage, or none. */
export function usePlaceSomebody(entityId: string, draft: Pick<StageDraft, "flush">) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({
      shotId,
      who,
      mark,
    }: {
      shotId: string;
      who: string;
      mark: string | null;
    }) => {
      await draft.flush(); // the server knows the marks it is told about
      return unwrap(
        await browserApi.PATCH("/api/v1/shots/{shot_id}", {
          params: { path: { shot_id: shotId } },
          body: { marks: { [who]: mark } },
        }),
      );
    },
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: stageKey(entityId) });
      void queryClient.invalidateQueries({ queryKey: ["episodes"] });
    },
  });
}
