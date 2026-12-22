"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { BoxSelect, Eraser, Lasso, X } from "lucide-react";
import { useFrame } from "@/components/frame/frame-provider";
import { LaunchButton } from "@/components/lab/launch-button";
import { PromptEditor } from "@/components/prompt/prompt-editor";
import { Button } from "@/components/ui/button";
import { framedLike } from "@/lib/animate";
import { type Model, defaultValues, modelsOf, specDraft, uploadOverride } from "@/lib/lab";
import {
  useDebounced,
  useEstimate,
  useLaunch,
  useCapabilities,
  useReferencePlan,
} from "@/lib/lab-queries";
import { type MediaItem, formatDuration } from "@/lib/media";
import { emptyPromptDoc, isEmptyPrompt, toApiPromptDoc } from "@/lib/prompt-doc";
import type { PromptDoc } from "@studio/ts-types/ir";
import { toast } from "@/lib/toast";
import { useUniverses } from "@/lib/queries";
import { cn } from "@/lib/utils";
import { type Zone, type ZoneShape, regionOf } from "@/lib/zone";
import { useZoneExploration, useZoneFiles } from "@/lib/zone-queries";

const SHAPES: { value: ZoneShape; label: string; Icon: typeof Lasso }[] = [
  { value: "rect", label: "Rectangle", Icon: BoxSelect },
  { value: "lasso", label: "Lasso", Icon: Lasso },
];

/** The models that can change a picture or a clip, the ones that take a mask first. */
export function editModels(models: readonly Model[], kind: "image" | "video"): Model[] {
  const able = modelsOf(models, kind).filter((m) => m.operators.includes("edit"));
  return [...able].sort((a, b) => Number(b.supports.mask_edit) - Number(a.supports.mask_edit));
}

/**
 * Change part of an image or a video (docs/plan.md S6, L2-03): the zone drawn on it, for a
 * video the moment too, or all of it (someone else making the movement of a motion reference,
 * L2-08), what to put there, and the price. The result is a new version next to
 * the source, which is never modified.
 */
export function ZonePanel({
  item,
  zone,
  onZone,
  onClose,
  onLaunched,
}: {
  item: MediaItem;
  zone: Zone;
  onZone: (zone: Zone) => void;
  onClose: () => void;
  onLaunched: () => void;
}) {
  const router = useRouter();
  const { universeId, modeContext } = useFrame();
  const slug = useUniverses().data?.find((u) => u.id === universeId)?.slug ?? null;
  const video = item.kind === "video";
  const catalog = useCapabilities();
  const models = editModels(catalog.data ?? [], video ? "video" : "image");
  const [picked, setPicked] = useState<string | null>(null);
  const model = models.find((m) => m.backend_id === picked) ?? models[0] ?? null;
  const [prompt, setPrompt] = useState<PromptDoc>(() => emptyPromptDoc("en"));
  const [confirming, setConfirming] = useState(false);

  const masked = model?.supports.mask_edit ?? false;
  const drawn = zone.points.length > 0;
  const files = useZoneFiles(item, zone.points, { crop: !masked, atMs: zone.atMs });
  const region = regionOf(zone.points, files.data?.mask.id ?? null, zone.range);
  const written = !isEmptyPrompt(prompt);
  // A video may change as a whole: the movement stays, what is written changes (L2-08).
  const ready = Boolean(model && written && (region || video) && (!drawn || files.data));
  const settled = useDebounced(prompt);
  const crop = files.data?.crop;
  const explorationId = modeContext?.kind === "exploration" ? modeContext.id : null;
  const plan = useReferencePlan(
    ready && model && universeId
      ? {
          universe_id: universeId,
          backend_id: model.backend_id,
          outfits: {},
          operator: "edit",
          prompt_doc: toApiPromptDoc(settled),
          overrides: crop
            ? [
                {
                  ...uploadOverride(crop, "image", "the area to change, close-up"),
                },
              ]
            : [],
          ...(explorationId ? { exploration_id: explorationId } : {}),
        }
      : null,
  );
  const spec =
    ready && model && plan.data
      ? {
          ...specDraft({
            model,
            plan: plan.data,
            values: {
              ...defaultValues(model, "edit"),
              ...framedLike(model.params, item),
              n_outputs: 1,
            },
            operator: "edit",
            source: { assetId: item.assetId! },
          }),
          region,
        }
      : null;
  const estimate = useEstimate(spec);
  const launch = useLaunch();
  const open = useZoneExploration(universeId);

  const send = async (confirmUsd: number | null) => {
    if (!spec) return;
    try {
      const target = explorationId ?? (await open.mutateAsync(`Modification · ${item.label}`)).id;
      await launch.mutateAsync({
        exploration_id: target,
        spec_draft: spec,
        prompt_doc: toApiPromptDoc(prompt),
        confirm_usd: confirmUsd,
        source_output_id: item.outputId ?? null,
      });
      toast("Modification lancée : la nouvelle version arrive à côté de l’originale.", "info");
      onLaunched();
      if (!explorationId && slug) router.push(`/u/${slug}/lab/${target}`);
    } catch {
      // Said below, from the mutation.
    } finally {
      setConfirming(false);
    }
  };

  const title = video ? "Modifier la vidéo" : "Modifier une zone";
  const failure = files.error ?? plan.error ?? estimate.error ?? open.error ?? launch.error;
  const reason = !catalog.data
    ? "Chargement…"
    : !model
      ? video
        ? "Aucun modèle disponible ne modifie une vidéo."
        : "Aucun modèle disponible ne modifie une image."
      : !region && !video
        ? "Dessinez la zone à changer."
        : !written
          ? "Écrivez ce qui doit changer."
          : (plan.data?.problems.find((p) => p.blocking)?.message ?? null);
  const busy = files.isFetching || plan.isFetching || estimate.isFetching || settled !== prompt;

  return (
    <aside
      aria-label={title}
      data-testid="zone-panel"
      data-zone={files.data ? "ready" : drawn ? "preparing" : "empty"}
      className="flex w-80 shrink-0 flex-col gap-4 overflow-y-auto border-l border-line bg-panel p-4 text-sm"
    >
      <header className="flex items-center gap-2">
        <h2 className="mr-auto font-semibold">{title}</h2>
        <Button
          variant="ghost"
          size="icon-xs"
          aria-label="Fermer l’outil de zone"
          onClick={onClose}
        >
          <X aria-hidden="true" />
        </Button>
      </header>

      <section className="flex flex-col gap-2">
        <h3 className="text-xs text-ink-muted">
          {video ? "1. Dessinez une zone, ou gardez toute la vidéo" : "1. Dessinez sur l’image"}
        </h3>
        <div className="flex items-center gap-1" role="group" aria-label="Forme de la zone">
          {SHAPES.map(({ value, label, Icon }) => (
            <button
              key={value}
              type="button"
              aria-pressed={zone.shape === value}
              onClick={() => onZone({ ...zone, shape: value, points: [] })}
              className="flex h-8 items-center gap-1.5 rounded-chip border border-line px-2 text-xs text-ink-muted aria-pressed:border-ink aria-pressed:bg-raised aria-pressed:text-ink [&_svg]:size-4"
            >
              <Icon aria-hidden="true" />
              {label}
            </button>
          ))}
          <Button
            variant="ghost"
            size="sm"
            className="ml-auto"
            disabled={!drawn}
            onClick={() => onZone({ ...zone, points: [] })}
          >
            <Eraser aria-hidden="true" />
            Effacer
          </Button>
        </div>
        {video && (
          <p className="flex items-center justify-between gap-2 text-xs" data-testid="zone-range">
            {zone.range ? (
              <>
                <span className="tabular-nums">
                  De {formatDuration(zone.range.startMs)} à {formatDuration(zone.range.endMs)}
                </span>
                <Button variant="ghost" size="sm" onClick={() => onZone({ ...zone, range: null })}>
                  Toute la vidéo
                </Button>
              </>
            ) : (
              <span className="text-ink-muted">
                Toute la durée. Pour un passage : « Début ici » et « Fin ici » sous la vidéo.
              </span>
            )}
          </p>
        )}
      </section>

      <section className="flex flex-col gap-2">
        <h3 className="text-xs text-ink-muted">2. Dites ce qui change</h3>
        <PromptEditor
          label={video ? "Ce qui change dans la vidéo" : "Ce qui change dans la zone"}
          placeholder={
            video
              ? "Le même mouvement, avec @…, en imperméable jaune…"
              : "Remplace le chapeau par un bonnet rouge…"
          }
          onChange={setPrompt}
        />
      </section>

      {models.length > 1 && (
        <label className="flex flex-col gap-1 text-xs text-ink-muted">
          Modèle
          <select
            value={model?.backend_id ?? ""}
            onChange={(e) => setPicked(e.target.value)}
            data-testid="zone-model"
            className="h-8 rounded-chip border border-line bg-raised px-2 text-sm text-ink"
          >
            {models.map((m) => (
              <option key={m.backend_id} value={m.backend_id}>
                {m.label ?? m.model}
              </option>
            ))}
          </select>
        </label>
      )}
      {model && drawn && (
        <p className="text-xs text-ink-muted" data-testid="zone-precision">
          {masked
            ? "Ce modèle suit exactement le contour dessiné."
            : "Ce modèle ne lit pas les contours : la zone lui est décrite et montrée de près, le résultat peut déborder un peu."}
        </p>
      )}

      <div className={cn("mt-auto flex flex-col gap-2 border-t border-line pt-3")}>
        <LaunchButton
          label="Modifier"
          testId="zone-launch"
          estimate={spec ? estimate.data : undefined}
          estimating={!reason && busy}
          disabledReason={failure ? "La modification ne peut pas partir." : reason}
          launching={launch.isPending || open.isPending}
          confirming={confirming}
          onRequest={() =>
            estimate.data?.requires_confirmation ? setConfirming(true) : void send(null)
          }
          onConfirm={(usd) => void send(usd)}
          onCancel={() => setConfirming(false)}
        />
        {failure && (
          <p role="alert" className="text-xs text-danger">
            {failure.message}
          </p>
        )}
        <p className="text-xs text-ink-muted">
          {video ? "La vidéo" : "L’image"} d’origine reste intacte : le résultat est une nouvelle
          version.
        </p>
      </div>
    </aside>
  );
}
