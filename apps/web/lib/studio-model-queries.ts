/** The studio's models, the one that draws and the one that films, read and changed (`GET` and
 * `PUT /image-model`, `/video-model`; ST-35, ST-51). */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo } from "react";
import { browserApi, unwrap } from "./browser-api";
import type { Model, Operator, ParamValue } from "./lab";
import {
  type Manner,
  type ModelChoice,
  type StudioMedia,
  ableModels,
  mannerOf,
  modelInForce,
} from "./studio-model";
import { toast } from "./toast";

interface Change {
  /** null: the studio picks by itself again (videos). */
  backend_id: string | null;
  params: Manner;
}

const READ: Record<StudioMedia, () => Promise<ModelChoice>> = {
  image: async () => unwrap(await browserApi.GET("/api/v1/image-model")),
  video: async () => unwrap(await browserApi.GET("/api/v1/video-model")),
};
const WRITE: Record<StudioMedia, (body: Change) => Promise<ModelChoice>> = {
  image: async ({ backend_id, params }) =>
    unwrap(
      await browserApi.PUT("/api/v1/image-model", { body: { backend_id: backend_id!, params } }),
    ),
  video: async (body) => unwrap(await browserApi.PUT("/api/v1/video-model", { body })),
};
const keyOf = (media: StudioMedia) => [`${media}-model`];

export function useModelChoice(media: StudioMedia) {
  return useQuery({
    queryKey: keyOf(media),
    // Another tab, or another person, may have changed it.
    refetchOnWindowFocus: true,
    retry: false,
    queryFn: READ[media],
  });
}

export interface StudioModelUse {
  /** The models that can do it here. */
  models: Model[];
  /** The one that will: null until the choice is read, or when none can. */
  model: Model | null;
  /** How it works: its quality, its resolution, how much it thinks. */
  manner: Manner;
  /** A person picked it; false: « Au choix du studio ». */
  chosen: boolean;
  /** The one a person picked, when it cannot do this: `model` does it instead. */
  unable: Model | null;
  choose: (backendId: string | null) => void;
  set: (name: string, value: ParamValue) => void;
}

/** The model that makes the next images, or videos, and its settings, among the ones `models` that
 * can do `operator`; changing them changes them for the whole studio. */
export function useStudioModel(
  media: StudioMedia,
  models: readonly Model[],
  operator: Operator = "generate",
): StudioModelUse {
  const queryClient = useQueryClient();
  const choice = useModelChoice(media);
  const queryKey = useMemo(() => keyOf(media), [media]);
  const change = useMutation({
    mutationKey: queryKey,
    // One after the other: the last thing chosen is what stays.
    scope: { id: queryKey[0]! },
    mutationFn: WRITE[media],
    onMutate: async ({ backend_id, params }) => {
      await queryClient.cancelQueries({ queryKey });
      queryClient.setQueryData<ModelChoice>(queryKey, (was) => ({
        backend_id,
        chosen: backend_id !== null,
        params: backend_id
          ? { ...was?.params, [backend_id]: { ...was?.params[backend_id], ...params } }
          : { ...was?.params },
      }));
    },
    onSuccess: (now) => {
      if (queryClient.isMutating({ mutationKey: queryKey }) === 1) {
        queryClient.setQueryData<ModelChoice>(queryKey, now);
      }
    },
    onError: (error) => {
      toast(`Le modèle n’a pas changé : ${error.message}`, "info");
      void queryClient.invalidateQueries({ queryKey });
    },
    // The last of them, kept or not: one before it may have changed something.
    onSettled: () => {
      if (queryClient.isMutating({ mutationKey: queryKey }) > 1) return;
      // What the server prices with its own choice: the Autopilot, the movements of a sheet, the
      // storyboard and the clips of an episode.
      void queryClient.invalidateQueries({ queryKey: ["budget", "autopilot"] });
      void queryClient.invalidateQueries({ queryKey: ["budget", "sheet"] });
      void queryClient.invalidateQueries({ queryKey: ["episodes"] });
    },
  });
  const { mutate } = change;
  const said = choice.data;
  const known = !choice.isPending;
  return useMemo(() => {
    const able = ableModels(models, media, operator);
    const model = known ? modelInForce(able, said) : null;
    const chosen = said?.chosen ?? media === "image";
    const picked = chosen ? models.find((m) => m.backend_id === said?.backend_id) : undefined;
    return {
      models: able,
      model,
      manner: model ? mannerOf(model, said, operator) : {},
      chosen,
      unable: picked && picked.backend_id !== model?.backend_id ? picked : null,
      choose: (backendId) => mutate({ backend_id: backendId, params: {} }),
      set: (name, value) =>
        model && mutate({ backend_id: model.backend_id, params: { [name]: value } }),
    };
  }, [media, models, operator, said, known, mutate]);
}

export const useImageModel = (models: readonly Model[], operator?: Operator) =>
  useStudioModel("image", models, operator);
export const useVideoModel = (models: readonly Model[], operator?: Operator) =>
  useStudioModel("video", models, operator);
