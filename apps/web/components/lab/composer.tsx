"use client";

import { useMutation } from "@tanstack/react-query";
import type { PromptDoc } from "@studio/ts-types/ir";
import { Shirt, SlidersHorizontal } from "lucide-react";
import { useCallback, useMemo, useState } from "react";
import { PromptEditor } from "@/components/prompt/prompt-editor";
import { Button } from "@/components/ui/button";
import { framedLike } from "@/lib/animate";
import { type Manner, fitting, imageModelSummary } from "@/lib/image-model";
import { useImageModel } from "@/lib/image-model-queries";
import {
  COMPOSER_MEDIA,
  type ComposerMedia,
  type Generation,
  type Model,
  type ParamValue,
  type ReferenceOverride,
  defaultValues,
  lostTags,
  modelLabel,
  modelsOf,
  referenceMedia,
  specDraft,
  uploadOverride,
  videoSummary,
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
import type { FirstFrame } from "@/lib/opening";
import { emptyPromptDoc, isEmptyPrompt, toApiPromptDoc } from "@/lib/prompt-doc";
import { uploadFile } from "@/lib/upload";
import { cn } from "@/lib/utils";
import { type WardrobeChoice, withOutfit } from "@/lib/wardrobe";
import { LaunchButton } from "./launch-button";
import { ModelPicker } from "./model-picker";
import { ReferenceTray } from "./reference-tray";

const OPERATOR = "generate" as const;

/** Image or video: switching changes the models offered, and their parameters. */
export function MediaSwitch({
  media,
  available,
  disabled,
  onChange,
}: {
  media: ComposerMedia;
  available: Readonly<Record<ComposerMedia, boolean>>;
  disabled?: boolean;
  onChange: (media: ComposerMedia) => void;
}) {
  return (
    <div
      role="group"
      aria-label="Média"
      data-testid="media-switch"
      className="flex w-fit rounded-chip border border-line p-0.5"
    >
      {COMPOSER_MEDIA.map((m) => (
        <button
          key={m.value}
          type="button"
          aria-pressed={media === m.value}
          data-media={m.value}
          disabled={disabled || !available[m.value]}
          title={available[m.value] ? undefined : m.noModel}
          onClick={() => onChange(m.value)}
          className={cn(
            "h-7 rounded-[calc(var(--radius-chip)-2px)] px-3 text-xs transition-colors disabled:opacity-50",
            media === m.value
              ? "bg-overlay text-ink"
              : "text-ink-muted hover:bg-raised hover:text-ink",
          )}
        >
          {m.label}
        </button>
      ))}
    </div>
  );
}

/** What a mentioned character wears in this image: the planner sends the images of that look. */
export function OutfitSelect({
  wardrobe,
  value,
  disabled,
  onChange,
}: {
  wardrobe: WardrobeChoice;
  value: string | null;
  disabled?: boolean;
  onChange: (slug: string | null) => void;
}) {
  return (
    <label className="flex items-center gap-1.5 text-xs text-ink-muted">
      <Shirt aria-hidden="true" className="size-3.5" />
      <span className="sr-only">Tenue de {wardrobe.name}</span>
      <select
        data-testid="outfit-select"
        value={value ?? ""}
        disabled={disabled}
        title={`Tenue de ${wardrobe.name}`}
        onChange={(e) => onChange(e.target.value || null)}
        className="h-8 max-w-52 rounded-chip border border-line-strong bg-raised px-2 text-sm text-ink"
      >
        {wardrobe.choices.map((c) => (
          <option key={c.slug ?? ""} value={c.slug ?? ""}>
            {wardrobe.name} · {c.label}
          </option>
        ))}
      </select>
    </label>
  );
}

const NONE: readonly Model[] = [];
const NOTHING: Manner = {};

/**
 * The composer of an exploration (docs/plan.md 17.5, S4): the prompt with its mentions, the
 * references the planner proposes for it (`POST /references/plan`), the medium, the model and
 * its parameters (a video's duration and ratio), the estimate and the launch. The spec
 * launched is the plan's provider text and references with the picker's values; nothing
 * leaves before the plan and the estimate match the composition on screen. It is docked under
 * the images; the model and its settings open from one button that sums them up (ST-21).
 */
export function Composer({
  universeId,
  explorationId,
  disabled = false,
  onLaunched,
  initialPrompt,
  initialMedia = "image",
  initialOutfits,
  initialReferences,
  frameOf = null,
  roomy = false,
  quiet = false,
}: {
  universeId: string;
  explorationId: string;
  /** The prompt it opens with (the journey's profile prompt, step 4). */
  initialPrompt?: PromptDoc;
  /** What it makes when it opens: a video for « Animer cette image » (ST-11). */
  initialMedia?: ComposerMedia;
  /** The look each character opens with (« Utiliser dans une scène » of an outfit). */
  initialOutfits?: Readonly<Record<string, string>>;
  /** References it opens with, beside the ones the mentions bring (« Ouvrir dans le Lab »). */
  initialReferences?: readonly ReferenceOverride[];
  /** The image it starts from: the format opens on the closest one the model offers. */
  frameOf?: { width: number | null; height: number | null } | null;
  /** An archived exploration launches nothing. */
  disabled?: boolean;
  onLaunched?: (generation: Generation) => void;
  /** Nothing made yet: the prompt is the work, it gets more room. */
  roomy?: boolean;
  /** The bar of the journey holds the main action (ST-23). */
  quiet?: boolean;
}) {
  const [prompt, setPrompt] = useState<PromptDoc>(() => initialPrompt ?? emptyPromptDoc());
  const [media, setMedia] = useState<ComposerMedia>(initialMedia);
  const [backendId, setBackendId] = useState<string | null>(null);
  const [changed, setChanged] = useState<Record<string, ParamValue>>({});
  const [camera, setCamera] = useState<string | null>(null);
  const [outfits, setOutfits] = useState<Record<string, string>>(() => ({ ...initialOutfits }));
  const [overrides, setOverrides] = useState<ReferenceOverride[]>(() => [
    ...(initialReferences ?? []),
  ]);
  const [firstFrame, setFirstFrame] = useState<FirstFrame>(null);
  const [brought, setBrought] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [settings, setSettings] = useState(false);

  const capabilities = useCapabilities();
  const presets = useCameraPresets();
  const models = useMemo(
    () => modelsOf(capabilities.data ?? [], media),
    [capabilities.data, media],
  );
  const available = useMemo(
    () => ({
      image: modelsOf(capabilities.data ?? [], "image").length > 0,
      video: modelsOf(capabilities.data ?? [], "video").length > 0,
    }),
    [capabilities.data],
  );
  const wording = COMPOSER_MEDIA.find((m) => m.value === media)!;
  // An image is made by the studio's image model, chosen here or anywhere else (ST-35).
  const images = useImageModel(capabilities.data ?? NONE, OPERATOR);
  const still = media === "image";
  const model = still
    ? images.model
    : (models.find((m) => m.backend_id === backendId) ?? models[0] ?? null);
  const manner = still ? images.manner : NOTHING;
  const values = useMemo(
    () =>
      model
        ? {
            ...defaultValues(model, OPERATOR),
            ...framedLike(model.params, frameOf),
            ...fitting(model, OPERATOR, changed),
            ...manner,
          }
        : {},
    [model, frameOf, changed, manner],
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
          outfits,
          exploration_id: explorationId,
          overrides,
          ...(still ? {} : { first_frame: firstFrame, bring_references: brought }),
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
  const lost = estimateCurrent ? lostTags(estimate.data?.delivery) : [];
  let disabledReason: string | null = null;
  if (disabled) disabledReason = "Exploration archivée : restaurez-la pour générer.";
  else if (capabilities.isSuccess && models.length === 0) disabledReason = wording.noModel;
  else if (empty) disabledReason = "Écrivez un prompt ; @ mentionne une entité.";
  else if (plan.isError) disabledReason = plan.error.message;
  else if (blocking) disabledReason = blocking.message;
  else if (estimate.isError) disabledReason = estimate.error.message;
  else if (lost.length)
    disabledReason =
      lost.length > 1
        ? `${lost.join(", ")} ne partent pas avec la requête : le modèle ne les recevrait pas.`
        : `${lost[0]} ne part pas avec la requête : le modèle ne la recevrait pas.`;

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

  const summary = model
    ? [
        still ? imageModelSummary(model, manner) : modelLabel(model),
        media === "video" ? videoSummary(values) : (values.ratio ?? values.size),
        media === "image" && Number(values.n_outputs) > 1 ? `${values.n_outputs} images` : null,
      ]
        .filter(Boolean)
        .join(" · ")
    : wording.noModel;
  return (
    <section
      aria-label="Compositeur"
      data-testid="composer"
      className="flex shrink-0 flex-col gap-2 border-t border-line bg-panel px-6 py-3"
    >
      {settings && (
        <div data-testid="composer-settings-panel" className="rounded-chip bg-raised p-3">
          <ModelPicker
            models={models}
            model={model}
            operator={OPERATOR}
            values={values}
            cameraPresets={presets.data ?? []}
            cameraPreset={camera}
            disabled={disabled}
            onModel={(id) => {
              if (still) return images.choose(id);
              setBackendId(id);
              setChanged({});
            }}
            onValue={(name, value) =>
              name in manner
                ? images.set(name, value)
                : setChanged((c) => ({ ...c, [name]: value }))
            }
            onCameraPreset={setCamera}
          />
        </div>
      )}
      <PromptEditor
        label="Prompt"
        placeholder={wording.placeholder}
        initial={initialPrompt}
        onChange={setPrompt}
        onSubmit={request}
        disabled={disabled}
        className={cn("overflow-y-auto", roomy ? "max-h-56 min-h-28" : "max-h-28 min-h-11 py-2")}
      />
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2">
          <ReferenceTray
            plan={planData}
            delivery={body && estimateCurrent ? estimate.data?.delivery : undefined}
            pending={body !== null && !planCurrent && !plan.isError}
            error={plan.isError ? plan.error.message : null}
            edited={overrides.length > 0 || (!still && (firstFrame !== null || brought))}
            uploading={upload.isPending}
            uploadError={upload.isError ? upload.error.message : null}
            onRemove={(assetId) => setOverrides((all) => withoutReference(all, assetId))}
            onUpload={(file) => upload.mutate(file)}
            onReset={() => {
              setOverrides([]);
              setFirstFrame(null);
              setBrought(false);
            }}
            opening={still ? undefined : { brought, onStart: setFirstFrame, onBring: setBrought }}
          />
          {(planData?.wardrobes ?? []).map((w) => (
            <OutfitSelect
              key={w.entity_id}
              wardrobe={w}
              value={outfits[w.entity_id] ?? w.choices[0]?.slug ?? null}
              disabled={disabled}
              onChange={(slug) => setOutfits((all) => withOutfit(all, w.entity_id, slug))}
            />
          ))}
          <MediaSwitch
            media={media}
            available={available}
            disabled={disabled}
            onChange={(m) => {
              setMedia(m);
              setBackendId(null);
              setChanged({});
            }}
          />
          <Button
            variant="ghost"
            aria-expanded={settings}
            data-testid="composer-settings"
            onClick={() => setSettings((open) => !open)}
          >
            <SlidersHorizontal aria-hidden="true" />
            <span className="sr-only">Réglages : </span>
            {summary}
          </Button>
        </div>
        <LaunchButton
          label={media === "video" ? "Générer la vidéo" : "Générer"}
          testId="launch"
          quiet={quiet}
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
