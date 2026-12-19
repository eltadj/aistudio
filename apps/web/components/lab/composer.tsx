"use client";

import { useMutation } from "@tanstack/react-query";
import type { PromptDoc } from "@studio/ts-types/ir";
import { useCallback, useMemo, useState } from "react";
import { PromptEditor } from "@/components/prompt/prompt-editor";
import {
  type Generation,
  type ParamValue,
  type ReferenceOverride,
  defaultValues,
  modelsOf,
  referenceMedia,
  specDraft,
  uploadOverride,
  withoutReference,
} from "@/lib/lab";
import {
  type PlanBody,
  useCameraPresets,
  useCapabilities,
  useDebounced,
  useEstimate,
  useLaunch,
  useReferencePlan,
} from "@/lib/lab-queries";
import { emptyPromptDoc, isEmptyPrompt, toApiPromptDoc } from "@/lib/prompt-doc";
import { uploadFile } from "@/lib/upload";
import { LaunchButton } from "./launch-button";
import { ModelPicker } from "./model-picker";
import { ReferenceTray } from "./reference-tray";

const OPERATOR = "generate" as const;

/**
 * The composer of an exploration (docs/plan.md 17.5, S4): the prompt with its mentions, the
 * references the planner proposes for it (`POST /references/plan`), the model and its
 * parameters, the estimate and the launch. The spec launched is the plan's provider text and
 * references with the picker's values; nothing leaves before the plan and the estimate match
 * the composition on screen.
 */
export function Composer({
  universeId,
  explorationId,
  disabled = false,
  onLaunched,
  initialPrompt,
}: {
  universeId: string;
  explorationId: string;
  /** The prompt it opens with (the journey's profile prompt, step 4). */
  initialPrompt?: PromptDoc;
  /** An archived exploration launches nothing. */
  disabled?: boolean;
  onLaunched?: (generation: Generation) => void;
}) {
  const [prompt, setPrompt] = useState<PromptDoc>(() => initialPrompt ?? emptyPromptDoc());
  const [backendId, setBackendId] = useState<string | null>(null);
  const [changed, setChanged] = useState<Record<string, ParamValue>>({});
  const [camera, setCamera] = useState<string | null>(null);
  const [overrides, setOverrides] = useState<ReferenceOverride[]>([]);
  const [confirming, setConfirming] = useState(false);

  const capabilities = useCapabilities();
  const presets = useCameraPresets();
  const models = useMemo(() => modelsOf(capabilities.data ?? [], "image"), [capabilities.data]);
  const model = models.find((m) => m.backend_id === backendId) ?? models[0] ?? null;
  const values = useMemo(
    () => (model ? { ...defaultValues(model, OPERATOR), ...changed } : {}),
    [model, changed],
  );

  const empty = isEmptyPrompt(prompt);
  const body: PlanBody | null =
    model && !empty
      ? {
          universe_id: universeId,
          prompt_doc: toApiPromptDoc(prompt),
          backend_id: model.backend_id,
          operator: OPERATOR,
          camera_preset: camera,
          exploration_id: explorationId,
          overrides,
        }
      : null;
  const settledBody = useDebounced(body);
  const plan = useReferencePlan(settledBody);
  const planData = body ? plan.data : undefined;
  const planCurrent =
    body !== null &&
    JSON.stringify(body) === JSON.stringify(settledBody) &&
    plan.isSuccess &&
    !plan.isPlaceholderData &&
    !plan.isFetching;

  const spec = model && planData ? specDraft({ model, plan: planData, values }) : null;
  const settledSpec = useDebounced(spec);
  const estimate = useEstimate(planCurrent ? settledSpec : null);
  const estimateCurrent =
    planCurrent &&
    JSON.stringify(spec) === JSON.stringify(settledSpec) &&
    estimate.isSuccess &&
    !estimate.isPlaceholderData &&
    !estimate.isFetching;

  const launch = useLaunch();
  const upload = useMutation({
    mutationFn: uploadFile,
    onSuccess: (asset, file) => {
      const media = referenceMedia(asset.kind);
      if (!media) throw new Error("ce fichier ne peut pas servir de référence");
      setOverrides((all) => [...all, uploadOverride(asset, media, file.name)]);
    },
  });

  const blocking = planData?.problems.find((p) => p.blocking);
  let disabledReason: string | null = null;
  if (disabled) disabledReason = "Exploration archivée : restaurez-la pour générer.";
  else if (capabilities.isSuccess && !model)
    disabledReason = "Aucun modèle d’image n’est disponible ici.";
  else if (empty) disabledReason = "Écrivez un prompt ; @ mentionne une entité.";
  else if (plan.isError) disabledReason = plan.error.message;
  else if (blocking) disabledReason = blocking.message;
  else if (estimate.isError) disabledReason = estimate.error.message;

  const send = (confirmUsd: number | null) => {
    if (!spec) return;
    launch.mutate(
      {
        exploration_id: explorationId,
        spec_draft: spec,
        prompt_doc: toApiPromptDoc(prompt),
        confirm_usd: confirmUsd,
      },
      { onSettled: () => setConfirming(false), onSuccess: (g) => onLaunched?.(g) },
    );
  };
  const ready = !disabledReason && estimateCurrent && !launch.isPending;
  const request = useCallback(() => {
    if (!ready || !estimate.data) return;
    if (estimate.data.requires_confirmation) setConfirming(true);
    else send(null);
    // `send` reads the composition of this render, like `ready`.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ready, estimate.data, spec, prompt]);

  return (
    <section
      aria-label="Compositeur"
      data-testid="composer"
      className="flex flex-col gap-3 rounded-card border border-line bg-panel p-4"
    >
      <PromptEditor
        label="Prompt"
        placeholder="Décrivez l’image ; @ pour mentionner un personnage, un lieu, un accessoire…"
        initial={initialPrompt}
        onChange={setPrompt}
        onSubmit={request}
        disabled={disabled}
      />
      <ReferenceTray
        plan={planData}
        pending={body !== null && !planCurrent && !plan.isError}
        error={plan.isError ? plan.error.message : null}
        edited={overrides.length > 0}
        uploading={upload.isPending}
        uploadError={upload.isError ? upload.error.message : null}
        onRemove={(assetId) => setOverrides((all) => withoutReference(all, assetId))}
        onUpload={(file) => upload.mutate(file)}
        onReset={() => setOverrides([])}
      />
      <div className="flex flex-wrap items-end justify-between gap-3 border-t border-line pt-3">
        <ModelPicker
          models={models}
          model={model}
          operator={OPERATOR}
          values={values}
          cameraPresets={presets.data ?? []}
          cameraPreset={camera}
          disabled={disabled}
          onModel={(id) => {
            setBackendId(id);
            setChanged({});
          }}
          onValue={(name, value) => setChanged((c) => ({ ...c, [name]: value }))}
          onCameraPreset={setCamera}
        />
        <LaunchButton
          label="Générer"
          testId="launch"
          estimate={body ? estimate.data : undefined}
          estimating={body !== null && !estimateCurrent && !estimate.isError}
          disabledReason={disabledReason}
          launching={launch.isPending}
          confirming={confirming}
          onRequest={request}
          onConfirm={(usd) => send(usd)}
          onCancel={() => setConfirming(false)}
        />
      </div>
      {launch.isError && (
        <p role="alert" className="text-xs text-danger">
          La génération n’est pas partie : {launch.error.message}
        </p>
      )}
    </section>
  );
}
