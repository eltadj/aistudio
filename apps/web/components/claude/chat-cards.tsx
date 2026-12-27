"use client";

import type { PromptDoc } from "@studio/ts-types/ir";
import { Check, Minus, Star } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { StudioModelMenu } from "@/components/lab/studio-model";
import { LaunchButton } from "@/components/lab/launch-button";
import { PromptView } from "@/components/prompt/prompt-view";
import { CostChip } from "@/components/studio/cost-chip";
import { Zoomable } from "@/components/media/zoomable";
import { Thumb } from "@/components/studio/thumb";
import { assetContentUrl } from "@/lib/browser-api";
import {
  type CardVariant,
  type ComparisonCard,
  type GenerationCard,
  cardBlockedReason,
  launchable,
} from "@/lib/chat";
import { type Manner, ableModels, fitting } from "@/lib/studio-model";
import { type Model, assetMedia, outputMedia } from "@/lib/lab";
import { type GenerationDetailData, useGeneration } from "@/lib/lab-queries";
import { startsFromItsImage } from "@/lib/opening";
import { cn } from "@/lib/utils";
import { useViewer } from "@/lib/viewer";

/** URL of an image shown in a card; the /dev/ui gallery draws placeholders instead. */
export type SrcFor = (assetId: string) => string | null;
const NO_MODELS: readonly Model[] = [];
const DEFAULT_SRC: SrcFor = (assetId) => assetContentUrl(assetId);

function ratioOf(width?: number | null, height?: number | null): string {
  return width && height ? `${width} / ${height}` : "1 / 1";
}

/** compare_outputs: each image Claude looked at, by its number, with its verdict. */
export function ComparisonCardView({
  card,
  srcFor = DEFAULT_SRC,
}: {
  card: ComparisonCard;
  srcFor?: SrcFor;
}) {
  // Claude's comparison opens in the viewer, image by image or side by side (C).
  const openViewer = useViewer(
    card.items.map((i) => {
      const media = assetMedia(i.asset, i.label);
      const own = srcFor(i.asset.id);
      return own
        ? { ...media, src: own, thumbSrc: srcFor(i.asset.thumbnail_asset_id ?? i.asset.id) }
        : media;
    }),
  );
  const open = (assetId: string) => openViewer(card.items.findIndex((i) => i.asset_id === assetId));

  return (
    <section
      aria-label="Comparaison"
      data-testid="chat-card"
      data-kind="comparison"
      className="space-y-2 rounded-card border border-line bg-canvas p-2"
    >
      {card.criteria.length > 0 && (
        <p className="text-xs text-ink-muted">Critères : {card.criteria.join(", ")}</p>
      )}
      <ul className="space-y-2">
        {card.items.map((item) => {
          const preferred = item.asset_id === card.preferred_asset_id;
          const thumb = item.asset.thumbnail_asset_id ?? item.asset.id;
          return (
            <li
              key={item.asset_id}
              data-testid="compared-image"
              data-asset-id={item.asset_id}
              data-item-id={item.item_id}
              data-preferred={preferred}
              className={cn(
                "flex gap-2 rounded-chip p-1",
                preferred && "outline-1 outline-approved/60 outline",
              )}
            >
              <Zoomable
                label={item.label}
                onOpen={() => open(item.asset_id)}
                className="self-start"
              >
                <Thumb
                  src={srcFor(thumb)}
                  alt={item.label}
                  seed={item.asset_id}
                  ratio={ratioOf(item.asset.width, item.asset.height)}
                  className="w-14 shrink-0"
                />
              </Zoomable>
              <div className="min-w-0 flex-1 space-y-0.5 text-xs">
                <p className="flex items-center gap-1 font-medium text-ink">
                  {item.label}
                  {preferred && (
                    <span className="inline-flex items-center gap-0.5 text-approved">
                      <Star aria-hidden="true" className="size-3 fill-current" />
                      Préférée
                    </span>
                  )}
                </p>
                <p className="flex gap-1 text-ink">
                  <Check aria-label="Forces" className="mt-0.5 size-3 shrink-0 text-approved" />
                  {item.strengths}
                </p>
                <p className="flex gap-1 text-ink-muted">
                  <Minus aria-label="Faiblesses" className="mt-0.5 size-3 shrink-0" />
                  {item.weaknesses}
                </p>
              </div>
            </li>
          );
        })}
      </ul>
      <p className="text-sm text-ink" data-testid="comparison-verdict">
        {card.verdict}
      </p>
    </section>
  );
}

/** What a launched variant gave, as far as the card needs to know. */
export type VariantResult = Pick<GenerationDetailData, "status" | "media" | "n_outputs"> & {
  outputs: GenerationDetailData["outputs"];
  error?: GenerationDetailData["error"];
};
/** Results to show in place of the API's (the /dev/ui gallery). */
export type ResultFor = (generationId: string) => VariantResult | undefined;

/** A launched variant's result as the API has it, live. */
function StoredResult({ generationId, srcFor }: { generationId: string; srcFor: SrcFor }) {
  return <VariantResultView result={useGeneration(generationId).data} srcFor={srcFor} />;
}

/** The result of a launched variant, in its card: the person sees it wherever they are. */
function VariantResultView({ result, srcFor }: { result?: VariantResult; srcFor: SrcFor }) {
  const outputs = result?.outputs ?? [];
  const media = outputs.map((o) => {
    const item = outputMedia(o, result!.n_outputs);
    const own = srcFor(o.asset.id);
    return own
      ? { ...item, src: own, thumbSrc: srcFor(o.asset.thumbnail_asset_id ?? o.asset.id) }
      : item;
  });
  const open = useViewer(media);
  if (!result) return null;
  if (outputs.length === 0) {
    const failed = !["queued", "submitted", "running"].includes(result.status);
    return (
      <p
        role="status"
        data-testid="variant-result"
        data-status={result.status}
        className={cn("text-xs", failed ? "text-danger" : "animate-pulse text-running")}
      >
        {failed
          ? `Pas de résultat : ${result.error?.message ?? "génération arrêtée"}`
          : result.media === "video"
            ? "Vidéo en préparation…"
            : "Image en préparation…"}
      </p>
    );
  }
  return (
    <ul
      aria-label="Résultat"
      data-testid="variant-result"
      data-status={result.status}
      className="flex flex-wrap gap-2"
    >
      {media.map((item, n) => (
        <li key={item.id} data-asset-id={item.assetId}>
          <Zoomable label={item.label} onOpen={() => open(n)}>
            <Thumb
              src={item.thumbSrc ?? (item.kind === "image" ? item.src : null)}
              alt={item.label}
              seed={item.id}
              ratio={ratioOf(item.width, item.height)}
              className="h-36 w-auto max-w-full"
            />
          </Zoomable>
        </li>
      ))}
    </ul>
  );
}

function VariantView({
  variant,
  srcFor,
  resultFor,
}: {
  variant: CardVariant;
  srcFor: SrcFor;
  resultFor?: ResultFor;
}) {
  const refs = variant.spec?.references ?? [];
  const ok = launchable(variant);
  return (
    <li
      data-testid="card-variant"
      data-generation-id={variant.generation_id ?? undefined}
      data-launchable={ok}
      className="space-y-1 rounded-chip border border-line p-2"
    >
      <div className="flex items-center justify-between gap-2">
        <p className="text-xs font-medium text-ink">{variant.label}</p>
        {variant.generation_id ? (
          <span className="text-[0.6875rem] text-approved">Lancée</span>
        ) : (
          ok && <CostChip usd={variant.estimated_usd} state="estimate" />
        )}
      </div>
      <PromptView prompt={variant.prompt_doc as PromptDoc} className="text-xs" />
      {refs.length > 0 && (
        <ul aria-label="Références" className="flex flex-wrap gap-1">
          {refs.map((ref) => (
            <li key={ref.item.asset_id} title={ref.item.label}>
              <Thumb
                src={srcFor(ref.item.asset_id)}
                alt=""
                seed={ref.item.asset_id}
                className="w-10"
              />
            </li>
          ))}
        </ul>
      )}
      {startsFromItsImage(variant.spec) && (
        <p className="text-[0.6875rem] text-ink-muted" data-testid="card-starts">
          La vidéo part exactement de cette image.
        </p>
      )}
      {variant.generation_id &&
        (resultFor ? (
          <VariantResultView result={resultFor(variant.generation_id)} srcFor={srcFor} />
        ) : (
          <StoredResult generationId={variant.generation_id} srcFor={srcFor} />
        ))}
      {variant.problems.map((p) => (
        <p
          key={p.code + p.message}
          className={cn("text-[0.6875rem]", p.blocking ? "text-danger" : "text-ink-muted")}
        >
          {p.message}
        </p>
      ))}
    </li>
  );
}

/** What the card makes, in words. */
function cardTitle(card: GenerationCard): string {
  const several = card.variants.length > 1;
  if (card.operator === "edit")
    return several ? "Modifier cette image, au choix" : "Modifier cette image";
  if (card.media === "video") return several ? "Nouvelles vidéos" : "Nouvelle vidéo";
  return several ? "Nouvelles images" : "Nouvelle image";
}

/**
 * propose_generation: prompts planned and priced as the composer would; nothing leaves
 * before the person's « Lancer » (and, above the threshold, the confirmation of the total).
 */
export function GenerationCardView({
  card,
  launching,
  error,
  onLaunch,
  models = NO_MODELS,
  onModel,
  changing = false,
  srcFor = DEFAULT_SRC,
  resultFor,
  labHref,
}: {
  card: GenerationCard;
  launching: boolean;
  error: string | null;
  onLaunch: (confirmUsd: number | null) => void;
  /** The models that can make them, for « Changer de modèle » before the launch (ST-35). */
  models?: readonly Model[];
  onModel?: (backendId: string, manner: Manner) => void;
  /** Its variants are planned and priced again. */
  changing?: boolean;
  srcFor?: SrcFor;
  resultFor?: ResultFor;
  /** Where its generations are, when it is not the exploration on screen. */
  labHref?: string | null;
}) {
  const [confirming, setConfirming] = useState(false);
  const launched = card.launched_at !== null && card.launched_at !== undefined;
  const count = card.variants.filter((v) => v.generation_id).length;
  const able = ableModels(models, card.media, card.operator);
  const model = able.find((m) => m.backend_id === card.backend_id);
  const pick = launched || !onModel ? undefined : onModel;
  const manner = model
    ? fitting(model, card.operator, card.variants.find((v) => v.spec)?.spec?.params ?? {})
    : {};
  return (
    <section
      aria-label="Générations proposées"
      data-testid="chat-card"
      data-kind="generation"
      data-launched={launched}
      className="space-y-2 rounded-card border border-line bg-canvas p-2"
    >
      <div className="flex items-center gap-2">
        {card.source && (
          <Thumb
            src={srcFor(card.source.asset_id)}
            alt="Image modifiée"
            seed={card.source.asset_id}
            className="w-12 shrink-0"
          />
        )}
        <div className="min-w-0 text-xs text-ink-muted">
          <p className="text-sm font-medium text-ink" data-testid="card-title">
            {cardTitle(card)}
          </p>
          <p>{[model && pick ? null : card.model, card.rationale].filter(Boolean).join(" · ")}</p>
        </div>
      </div>
      {model && pick && (
        <StudioModelMenu
          media={card.media}
          testId="card-model"
          scope={
            card.media === "video"
              ? "Pour les vidéos de cette proposition. Prix pour un nouveau clip de 5 s."
              : "Pour les images de cette proposition. Prix pour une image."
          }
          models={able}
          model={model}
          manner={manner}
          operator={card.operator}
          disabled={launching || changing}
          onModel={(id) => pick(id, {})}
          onManner={(name, value) => pick(model.backend_id, { [name]: value })}
        />
      )}
      <ul className="space-y-2">
        {card.variants.map((variant, n) => (
          <VariantView key={n} variant={variant} srcFor={srcFor} resultFor={resultFor} />
        ))}
      </ul>
      {launched ? (
        <p className="text-xs text-approved" data-testid="card-launched" role="status">
          {count} génération{count > 1 ? "s" : ""} lancée{count > 1 ? "s" : ""}
          {labHref && (
            <Link href={labHref} className="ml-2 underline underline-offset-2">
              Ouvrir dans le Lab
            </Link>
          )}
        </p>
      ) : (
        <div className="flex justify-end">
          <LaunchButton
            label="Lancer"
            estimate={card.estimate ?? undefined}
            estimating={changing}
            disabledReason={cardBlockedReason(card)}
            launching={launching}
            confirming={confirming}
            onRequest={() => {
              if (card.estimate?.requires_confirmation) setConfirming(true);
              else onLaunch(null);
            }}
            onConfirm={(usd) => {
              setConfirming(false);
              onLaunch(usd);
            }}
            onCancel={() => setConfirming(false)}
            testId="card-launch"
          />
        </div>
      )}
      {error && (
        <p role="alert" className="text-xs text-danger">
          {error}
        </p>
      )}
    </section>
  );
}
