"use client";

import {
  Anchor,
  Check,
  ChevronLeft,
  ChevronRight,
  Film,
  SquareDashedMousePointer,
  X,
} from "lucide-react";
import Link from "next/link";
import { type ReactNode, useCallback, useEffect, useState } from "react";
import { Key } from "@/components/studio/key";
import { LifecycleBadge } from "@/components/studio/lifecycle-badge";
import { TagChip } from "@/components/studio/tag-chip";
import { Thumb } from "@/components/studio/thumb";
import { Button } from "@/components/ui/button";
import { ClipMark } from "@/components/media/clip-mark";
import { Zoomable } from "@/components/media/zoomable";
import { assetContentUrl } from "@/lib/browser-api";
import { type CapsuleItem, REJECT_REASONS, referenceLabel, reviewKey } from "@/lib/capsule";
import { episodeHref, shotNumber } from "@/lib/episode";
import { type Asset, assetMedia } from "@/lib/lab";
import { fitBox, mediaRatio } from "@/lib/media";
import { isTypingTarget } from "@/lib/shortcuts";
import { cn } from "@/lib/utils";
import { type ViewerActions, useViewer } from "@/lib/viewer";
import { IdentityGauge } from "./identity-gauge";

/** Where an image is read from: the stored media, or inline pictures in /dev/ui. */
export type AssetSrc = (asset: Asset, size: "thumb" | "full") => string;

export const storedSrc: AssetSrc = (asset, size) =>
  assetContentUrl(size === "thumb" ? (asset.thumbnail_asset_id ?? asset.id) : asset.id);

export function assetRatio(asset: Pick<Asset, "width" | "height">): number {
  return mediaRatio({ kind: "image", width: asset.width, height: asset.height });
}

/** A reference at its real ratio, `height` pixels high: its image, or a clip (L2-08), a still
 * as a thumbnail and playing at full size. */
export function RefImage({
  asset,
  alt,
  height,
  size = "thumb",
  srcOf = storedSrc,
  maxWidth,
  className,
  onOpen,
}: {
  asset: Asset;
  alt: string;
  height: number;
  size?: "thumb" | "full";
  srcOf?: AssetSrc;
  /** A wide image shrinks to this width (its height follows). */
  maxWidth?: number;
  className?: string;
  /** A click opens the viewer (ST-18). */
  onOpen?: () => void;
}) {
  const ratio = assetRatio(asset);
  const box = maxWidth ? fitBox(ratio, maxWidth, height) : { width: height * ratio, height };
  const place = { height: Math.round(box.height), width: Math.round(box.width) };
  const clip = asset.kind === "video";
  if (clip && size === "full") {
    return (
      <video
        src={srcOf(asset, "full")}
        poster={srcOf(asset, "thumb")}
        aria-label={alt}
        controls
        loop
        muted
        playsInline
        preload="metadata"
        style={place}
        data-testid="reference-video"
        className={cn("block shrink-0 rounded-chip object-contain", className)}
      />
    );
  }
  const picture = (
    <span className="relative block shrink-0" style={place}>
      <Thumb
        src={srcOf(asset, size)}
        alt={alt}
        seed={asset.id}
        ratio={String(ratio)}
        className={cn("h-full w-full object-contain", className)}
      />
      {clip && height >= 56 && <ClipMark durationMs={asset.duration_ms} />}
    </span>
  );
  return onOpen ? (
    <Zoomable label={alt} onOpen={onOpen}>
      {picture}
    </Zoomable>
  ) : (
    picture
  );
}

/** Opens the viewer on a reference among `items` (their images and clips, in order), with the
 * actions that apply to the one shown. */
export function useOpenReferences(
  items: readonly CapsuleItem[],
  srcOf: AssetSrc = storedSrc,
  actions?: ViewerActions,
) {
  const images = items.filter((i) => i.asset.kind !== "audio");
  const openViewer = useViewer(
    images.map((i) => ({
      ...assetMedia(i.asset, referenceLabel(i), i.id),
      entityId: i.entity_id,
      src: srcOf(i.asset, "full"),
      thumbSrc: srcOf(i.asset, "thumb"),
    })),
    actions,
  );
  return (item: CapsuleItem) =>
    openViewer(
      Math.max(
        0,
        images.findIndex((i) => i.id === item.id),
      ),
    );
}

/**
 * One reference under review (step 10, S9, S16): the anchors it is judged against on the left,
 * the image with its metadata and identity score, and the decision. A approves, R rejects then
 * 1 to 9 gives the reason, Maj A marks an anchor after a confirmation (a person's decision),
 * J and K move through the references. Remount it per reference (`key`) to reset the prompts.
 */
export function ReviewPanel({
  item,
  anchors,
  identity,
  threshold,
  position,
  heading,
  busy,
  error,
  keyboard,
  srcOf = storedSrc,
  onApprove,
  onAnchor,
  onReject,
  onNext,
  onPrevious,
  initial = null,
  measured = true,
  analysis = null,
}: {
  item: CapsuleItem;
  /** The approved anchors' images (S16 shows three at most). */
  anchors: readonly Asset[];
  identity: number | null;
  threshold: number;
  /** "3/7" among the references walked. */
  position?: { at: number; total: number };
  /** Above the image: whose reference this is (S16). */
  heading?: ReactNode;
  busy: boolean;
  error: string | null;
  /** Keys act on this panel (false when another part of the page has them). */
  keyboard: boolean;
  srcOf?: AssetSrc;
  onApprove: () => void;
  onAnchor: () => void;
  onReject: (reason: string) => void;
  onNext: (() => void) | null;
  onPrevious: (() => void) | null;
  /** A prompt open from the start (the /dev/ui gallery shows each one). */
  initial?: "reject" | "anchor" | null;
  /** False: no embedder, no score (ST-17). */
  measured?: boolean;
  /** Claude's description of the differences, under the gauge (ST-17). */
  analysis?: ReactNode;
}) {
  const [rejecting, setRejecting] = useState(initial === "reject");
  const [anchoring, setAnchoring] = useState(initial === "anchor");
  const candidate = item.status === "candidate";
  const canApprove = candidate && !busy;
  const canAnchor = !item.is_anchor && item.status !== "retired" && !busy;
  const canReject = item.status !== "retired" && !busy;
  const asAnchor = candidate && item.role === "anchor";
  const label = referenceLabel(item);
  // The reference first, then the anchors it is judged against: C pins it beside each one.
  const openViewer = useViewer(
    [
      {
        ...assetMedia(item.asset, label, item.id),
        entityId: item.entity_id,
        src: srcOf(item.asset, "full"),
      },
      ...anchors.map((a, n) => ({
        ...assetMedia(a, `Référence officielle ${n + 1}`),
        src: srcOf(a, "full"),
        thumbSrc: srcOf(a, "thumb"),
      })),
    ],
    (shown) =>
      shown.id === item.id && canApprove && !asAnchor ? (
        <Button size="sm" variant="outline" data-testid="viewer-approve" onClick={onApprove}>
          <Check aria-hidden="true" />
          Approuver
        </Button>
      ) : null,
  );
  const openLarge = () => openViewer(0);
  // « Refaire une zone » is the viewer's tool: it opens ready to draw.
  const canFix = item.status !== "retired" && item.asset.kind !== "audio" && !busy;
  const fix = useCallback(() => openViewer(0, { zoning: true }), [openViewer]);

  useEffect(() => {
    if (!keyboard) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.metaKey || event.ctrlKey || event.altKey || isTypingTarget(event.target)) return;
      // The viewer open over the panel has its own keys.
      if ((event.target as HTMLElement | null)?.closest?.("[role='dialog']")) return;
      const action = reviewKey(event, rejecting);
      if (!action) return;
      switch (action.kind) {
        case "cancel":
          if (!rejecting && !anchoring) return;
          setRejecting(false);
          setAnchoring(false);
          break;
        case "next":
          if (!onNext) return;
          onNext();
          break;
        case "previous":
          if (!onPrevious) return;
          onPrevious();
          break;
        case "approve":
          if (!canApprove || anchoring) return;
          // A reference proposed as the anchor is approved as one, after the confirmation.
          if (asAnchor) setAnchoring(true);
          else onApprove();
          break;
        case "anchor":
          if (!canAnchor) return;
          setRejecting(false);
          setAnchoring(true);
          break;
        case "reject":
          if (!canReject || anchoring) return;
          setRejecting(true);
          break;
        case "fix":
          if (!canFix || rejecting || anchoring) return;
          fix();
          break;
        case "reason":
          setRejecting(false);
          onReject(action.reason);
          break;
      }
      event.preventDefault();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [
    keyboard,
    rejecting,
    anchoring,
    canApprove,
    asAnchor,
    canAnchor,
    canReject,
    canFix,
    fix,
    onApprove,
    onReject,
    onNext,
    onPrevious,
  ]);

  return (
    <section
      aria-label="Référence à valider"
      data-testid="review-panel"
      data-item-id={item.id}
      data-status={item.status}
      data-anchor={String(item.is_anchor)}
      className="flex flex-wrap gap-4 rounded-card border border-line bg-panel p-4"
    >
      <aside aria-label="Références officielles" className="flex w-28 shrink-0 flex-col gap-2">
        <h3 className="text-xs font-medium text-ink-muted">Référence officielle</h3>
        {anchors.length === 0 ? (
          <p className="text-[0.6875rem] leading-snug text-ink-muted">
            Aucune pour l’instant. Choisissez la première avec <Key>Maj</Key> <Key>A</Key>.
          </p>
        ) : (
          <ul className="flex flex-col gap-2">
            {anchors.slice(0, 3).map((a) => (
              <li key={a.id} data-testid="review-anchor">
                <RefImage
                  asset={a}
                  alt="Référence officielle"
                  height={112}
                  maxWidth={112}
                  srcOf={srcOf}
                />
              </li>
            ))}
          </ul>
        )}
      </aside>

      <div className="flex min-w-0 flex-1 flex-col gap-3">
        {heading}
        <div className="flex flex-wrap items-start gap-4">
          <RefImage
            asset={item.asset}
            alt={label}
            height={288}
            size="full"
            srcOf={srcOf}
            className="bg-canvas"
            onOpen={openLarge}
          />
          <div className="flex min-w-48 flex-1 flex-col gap-3">
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="text-sm font-semibold" data-testid="review-label">
                {label}
              </h3>
              <LifecycleBadge
                lifecycle={
                  item.status === "approved"
                    ? "approved"
                    : item.status === "retired"
                      ? "archived"
                      : "candidate"
                }
              />
              {item.is_anchor && (
                <span className="inline-flex items-center gap-1 rounded-chip bg-candidate px-1.5 py-0.5 text-[0.6875rem] font-semibold text-canvas">
                  <Anchor aria-hidden="true" className="size-3" />
                  Officielle
                </span>
              )}
              {position && (
                <span
                  className="ml-auto text-xs text-ink-muted tabular-nums"
                  data-testid="review-position"
                >
                  {position.at}/{position.total}
                </span>
              )}
            </div>
            {item.from_take && (
              <Link
                href={episodeHref(item.from_take.episode_id, "video")}
                data-testid="reference-origin"
                className="inline-flex items-center gap-1.5 self-start text-xs text-ink-muted underline underline-offset-4 hover:text-ink"
              >
                <Film aria-hidden="true" className="size-3.5" />
                Vient de l’épisode {item.from_take.episode_number}, plan{" "}
                {shotNumber(item.from_take.shot)}
              </Link>
            )}
            <IdentityGauge identity={identity} threshold={threshold} measured={measured} />
            {analysis}
            {item.tags.length > 0 && (
              <div className="flex flex-wrap gap-1">
                {item.tags.map((t) => (
                  <TagChip key={t} label={t} />
                ))}
              </div>
            )}
            {anchoring ? (
              <div
                role="alertdialog"
                aria-label="Confirmer la référence officielle"
                data-testid="anchor-confirm"
                className="flex flex-col gap-2 rounded-chip border border-candidate/50 bg-candidate-soft p-3"
              >
                <p className="text-xs text-ink">
                  La référence officielle fixe l’identité : les autres images et les futures
                  générations seront comparées à elle. Vous seul pouvez en décider.
                </p>
                <div className="flex gap-2">
                  <Button
                    size="sm"
                    autoFocus
                    disabled={busy}
                    onClick={() => {
                      setAnchoring(false);
                      onAnchor();
                    }}
                  >
                    <Anchor aria-hidden="true" />
                    En faire la référence officielle
                  </Button>
                  <Button size="sm" variant="ghost" onClick={() => setAnchoring(false)}>
                    Annuler
                  </Button>
                </div>
              </div>
            ) : rejecting ? (
              <div
                role="group"
                aria-label="Raison du rejet"
                data-testid="reject-reasons"
                className="flex flex-col gap-2"
              >
                <span className="text-xs text-ink-muted">
                  Pourquoi ? <Key>1</Key>–<Key>9</Key>, <Key>Échap</Key> pour annuler
                </span>
                <div className="flex flex-wrap gap-1.5">
                  {REJECT_REASONS.map((reason, i) => (
                    <button
                      key={reason}
                      type="button"
                      data-testid="reject-reason"
                      disabled={busy}
                      onClick={() => {
                        setRejecting(false);
                        onReject(reason);
                      }}
                      className="inline-flex h-7 items-center gap-1.5 rounded-chip border border-line-strong bg-raised px-2 text-xs text-ink hover:bg-overlay"
                    >
                      <span className="text-ink-muted tabular-nums">{i + 1}</span>
                      {reason}
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              <div className="flex flex-wrap items-center gap-2">
                {candidate && (
                  <Button
                    size="sm"
                    disabled={!canApprove}
                    onClick={asAnchor ? () => setAnchoring(true) : onApprove}
                    data-testid="review-approve"
                  >
                    <Check aria-hidden="true" />
                    {asAnchor ? "Approuver comme référence officielle" : "Approuver"} <Key>A</Key>
                  </Button>
                )}
                {canReject && (
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => setRejecting(true)}
                    data-testid="review-reject"
                  >
                    <X aria-hidden="true" />
                    {candidate ? "Rejeter" : "Retirer"} <Key>R</Key>
                  </Button>
                )}
                {!item.is_anchor && item.status !== "retired" && (
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={!canAnchor}
                    onClick={() => setAnchoring(true)}
                    data-testid="review-anchor-button"
                  >
                    <Anchor aria-hidden="true" />
                    Référence officielle <Key>Maj</Key>
                    <Key>A</Key>
                  </Button>
                )}
                {canFix && candidate && (
                  <Button size="sm" variant="outline" onClick={fix} data-testid="review-fix">
                    <SquareDashedMousePointer aria-hidden="true" />
                    Refaire une zone <Key>E</Key>
                  </Button>
                )}
              </div>
            )}
            {error && (
              <p role="alert" className="text-xs text-danger">
                {error}
              </p>
            )}
            <div className="mt-auto flex items-center gap-2 text-xs text-ink-muted">
              <Button
                size="sm"
                variant="ghost"
                disabled={!onPrevious}
                onClick={() => onPrevious?.()}
                aria-label="Référence précédente"
              >
                <ChevronLeft aria-hidden="true" />
                <Key>K</Key>
              </Button>
              <Button
                size="sm"
                variant="ghost"
                disabled={!onNext}
                onClick={() => onNext?.()}
                aria-label="Référence suivante"
              >
                <Key>J</Key>
                <ChevronRight aria-hidden="true" />
              </Button>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
