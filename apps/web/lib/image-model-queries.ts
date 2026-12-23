/** The studio's image model, read and changed (`GET` and `PUT /image-model`; ST-35). */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo } from "react";
import { browserApi, unwrap } from "./browser-api";
import { type ImageChoice, type Manner, imageModels, mannerOf, modelInForce } from "./image-model";
import type { Model, Operator, ParamValue } from "./lab";
import { toast } from "./toast";

const KEY = ["image-model"];

export function useImageChoice() {
  return useQuery({
    queryKey: KEY,
    // Another tab, or another person, may have changed it.
    refetchOnWindowFocus: true,
    retry: false,
    queryFn: async () => unwrap(await browserApi.GET("/api/v1/image-model")),
  });
}

export interface ImageModelUse {
  /** The image models that can do it here. */
  models: Model[];
  /** The one that will: null until the choice is read, or when none can. */
  model: Model | null;
  /** How it works: its quality, its resolution, how much it thinks. */
  manner: Manner;
  choose: (backendId: string) => void;
  set: (name: string, value: ParamValue) => void;
}

/** The model that makes the next images and its settings, among the ones `models` that can do
 * `operator`; changing them changes them for the whole studio. */
export function useImageModel(
  models: readonly Model[],
  operator: Operator = "generate",
): ImageModelUse {
  const queryClient = useQueryClient();
  const choice = useImageChoice();
  const change = useMutation({
    mutationKey: KEY,
    // One after the other: the last thing chosen is what stays.
    scope: { id: "image-model" },
    mutationFn: async (body: { backend_id: string; params: Manner }) =>
      unwrap(await browserApi.PUT("/api/v1/image-model", { body })),
    onMutate: async ({ backend_id, params }) => {
      await queryClient.cancelQueries({ queryKey: KEY });
      queryClient.setQueryData<ImageChoice>(KEY, (was) => ({
        backend_id,
        params: {
          ...was?.params,
          [backend_id]: { ...was?.params[backend_id], ...params },
        },
      }));
    },
    onSuccess: (now) => {
      if (queryClient.isMutating({ mutationKey: KEY }) > 1) return;
      queryClient.setQueryData<ImageChoice>(KEY, now);
      // What the server prices with its own choice: the Autopilot, the storyboard of an episode.
      void queryClient.invalidateQueries({ queryKey: ["budget", "autopilot"] });
      void queryClient.invalidateQueries({ queryKey: ["episodes"] });
    },
    onError: (error) => {
      toast(`Le modèle n’a pas changé : ${error.message}`, "info");
      void queryClient.invalidateQueries({ queryKey: KEY });
    },
  });
  const { mutate } = change;
  const said = choice.data;
  const known = !choice.isPending;
  return useMemo(() => {
    const able = imageModels(models, operator);
    const model = known ? modelInForce(able, said) : null;
    return {
      models: able,
      model,
      manner: model ? mannerOf(model, said, operator) : {},
      choose: (backendId) => mutate({ backend_id: backendId, params: {} }),
      set: (name, value) =>
        model && mutate({ backend_id: model.backend_id, params: { [name]: value } }),
    };
  }, [models, operator, said, known, mutate]);
}
