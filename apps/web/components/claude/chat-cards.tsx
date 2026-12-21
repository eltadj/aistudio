"use client";

import type { PromptDoc } from "@studio/ts-types/ir";
import { Check, Minus, Star } from "lucide-react";
import { useState } from "react";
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
import { assetMedia } from "@/lib/lab";
import { cn } from "@/lib/utils";
import { useViewer } from "@/lib/viewer";

/** URL of an image shown in a card; the /dev/ui gallery draws placeholders instead. */
export type SrcFor = (assetId: string) => string | null;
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

function VariantView({ variant, srcFor }: { variant: CardVariant; srcFor: SrcFor }) {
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
            <li key={ref.item.asset_id} title={`${ref.item.role} · ${ref.source}`}>
              <Thumb
                src={srcFor(ref.item.asset_id)}
                alt=""
                seed={ref.item.asset_id}
                className="w-6"
              />
            </li>
          ))}
        </ul>
      )}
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

/**
 * propose_generation: prompts planned and priced as the composer would; nothing leaves
 * before the person's « Lancer » (and, above the threshold, the confirmation of the total).
 */
export function GenerationCardView({
  card,
  launching,
  error,
  onLaunch,
  srcFor = DEFAULT_SRC,
}: {
  card: GenerationCard;
  launching: boolean;
  error: string | null;
  onLaunch: (confirmUsd: number | null) => void;
  srcFor?: SrcFor;
}) {
  const [confirming, setConfirming] = useState(false);
  const launched = card.launched_at !== null && card.launched_at !== undefined;
  const count = card.variants.filter((v) => v.generation_id).length;
  return (
    <section
      aria-label="Générations proposées"
      data-testid="chat-card"
      data-kind="generation"
      data-launched={launched}
      className="space-y-2 rounded-card border border-line bg-canvas p-2"
    >
      <p className="text-xs text-ink-muted">
        {card.media === "video" ? "Vidéo" : "Images"} · {card.model}
        {card.rationale ? ` · ${card.rationale}` : ""}
      </p>
      <ul className="space-y-2">
        {card.variants.map((variant, n) => (
          <VariantView key={n} variant={variant} srcFor={srcFor} />
        ))}
      </ul>
      {launched ? (
        <p className="text-xs text-approved" data-testid="card-launched" role="status">
          {count} génération{count > 1 ? "s" : ""} lancée{count > 1 ? "s" : ""}
        </p>
      ) : (
        <div className="flex justify-end">
          <LaunchButton
            label="Lancer"
            estimate={card.estimate ?? undefined}
            estimating={false}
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
          Lancement refusé : {error}
        </p>
      )}
    </section>
  );
}
