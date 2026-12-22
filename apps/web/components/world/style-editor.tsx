"use client";

import { ImagePlus, Palette, Star, X } from "lucide-react";
import { useId, useRef, useState } from "react";
import { LaunchButton } from "@/components/lab/launch-button";
import { NextButton, NextSlot } from "@/components/lab/journey/next-slot";
import { Thumb } from "@/components/studio/thumb";
import { Button } from "@/components/ui/button";
import { assetContentUrl } from "@/lib/browser-api";
import { useAdoptStyle, useAssistEstimate, useStyleGuide } from "@/lib/journey-queries";
import type { Universe } from "@/lib/canon";
import { MAX_STYLE_IMAGES, type StyleImage } from "@/lib/start";
import {
  leadStyleImage,
  replacedImages,
  styleGuideOf,
  styleImages,
  withStyleImage,
  withoutStyleImage,
} from "@/lib/style";
import { toast } from "@/lib/toast";
import { uploadFile } from "@/lib/upload";
import { cn } from "@/lib/utils";

/**
 * The universe's official style, as a person sets it (L2-06): one to three images, the first
 * leading, and the written guide, which Claude can draft from the images (priced first).
 */
export function StyleForm({
  images,
  current,
  guide,
  srcOf = (image) => assetContentUrl(image.asset_id),
  uploading = false,
  saving = false,
  error = null,
  drafting,
  onImages,
  onGuide,
  onUpload,
  onAdopt,
  onCancel,
}: {
  images: readonly StyleImage[];
  /** The official images today. */
  current: readonly StyleImage[];
  guide: string;
  srcOf?: (image: StyleImage) => string;
  uploading?: boolean;
  saving?: boolean;
  error?: string | null;
  /** « Rédiger avec Claude », with its price. */
  drafting?: React.ReactNode;
  onImages: (images: StyleImage[]) => void;
  onGuide: (guide: string) => void;
  onUpload?: (file: File) => void;
  onAdopt: () => void;
  onCancel: () => void;
}) {
  const file = useRef<HTMLInputElement>(null);
  const id = useId();
  const left = replacedImages(current, images);
  const ratio = (i: StyleImage) => (i.width && i.height ? `${i.width} / ${i.height}` : "1 / 1");
  return (
    <section
      aria-label="Style de l’univers"
      data-testid="style-form"
      className="flex flex-col gap-4 rounded-card bg-panel p-4"
    >
      <div className="flex flex-col gap-0.5">
        <h2 className="flex items-center gap-1.5 text-sm font-semibold">
          <Palette aria-hidden="true" className="size-4" />
          Style de l’univers
        </h2>
        <p className="text-xs text-ink-muted">
          La première image accompagne chaque nouvelle image du Lab. Vous pourrez toujours l’en
          retirer.
        </p>
      </div>
      <ul className="flex flex-wrap items-end gap-3" aria-label="Images de style">
        {images.map((image, i) => (
          <li
            key={image.asset_id}
            data-testid="style-choice"
            data-asset-id={image.asset_id}
            data-lead={i === 0}
            className="flex flex-col items-center gap-1"
          >
            <span className="relative">
              <Thumb
                src={srcOf(image)}
                alt={`Image de style ${i + 1}`}
                seed={image.asset_id}
                ratio={ratio(image)}
                className={cn("h-28 w-auto", i === 0 && "ring-2 ring-canon")}
              />
              <Button
                type="button"
                size="icon-xs"
                variant="outline"
                aria-label={`Retirer l’image de style ${i + 1}`}
                className="absolute top-1 right-1 bg-panel"
                onClick={() => onImages(withoutStyleImage(images, image))}
              >
                <X aria-hidden="true" />
              </Button>
            </span>
            {i === 0 ? (
              <span className="flex h-7 items-center gap-1 text-xs text-ink-muted">
                <Star aria-hidden="true" className="size-3.5" />
                La référence
              </span>
            ) : (
              <Button
                variant="ghost"
                size="sm"
                onClick={() => onImages(leadStyleImage(images, image))}
              >
                Mettre en premier
              </Button>
            )}
          </li>
        ))}
        {onUpload && images.length < MAX_STYLE_IMAGES && (
          <li className="pb-10">
            <input
              ref={file}
              type="file"
              accept="image/png,image/jpeg,image/webp"
              className="sr-only"
              tabIndex={-1}
              data-testid="style-form-upload"
              aria-label="Importer une image de style"
              onChange={(e) => {
                const picked = e.target.files?.[0];
                if (picked) onUpload(picked);
                e.target.value = "";
              }}
            />
            <Button
              variant="outline"
              size="sm"
              disabled={uploading}
              onClick={() => file.current?.click()}
            >
              <ImagePlus aria-hidden="true" />
              {uploading ? "Import…" : "Importer"}
            </Button>
          </li>
        )}
        {images.length === 0 && (
          <li className="pb-10 text-sm text-ink-muted">Aucune image : le guide seul compte.</li>
        )}
      </ul>
      {left.length > 0 && (
        <div className="flex flex-col gap-1.5" data-testid="style-replaced">
          <span className="text-xs text-ink-muted">
            {left.length > 1 ? "Ces images officielles seront" : "Cette image officielle sera"}{" "}
            remplacée{left.length > 1 ? "s" : ""}
          </span>
          <ul className="flex flex-wrap gap-3">
            {left.map((image) => (
              <li key={image.asset_id} className="flex items-center gap-1.5">
                <Thumb
                  src={srcOf(image)}
                  alt="Image de style actuelle"
                  seed={image.asset_id}
                  ratio={ratio(image)}
                  className="h-14 w-auto opacity-60"
                />
                {images.length < MAX_STYLE_IMAGES && (
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => onImages(withStyleImage(images, image))}
                  >
                    La garder
                  </Button>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
      <div className="flex flex-col gap-1.5">
        <div className="flex flex-wrap items-end justify-between gap-2">
          <label htmlFor={`${id}-guide`} className="text-sm font-medium">
            Guide de style
          </label>
          {drafting}
        </div>
        <textarea
          id={`${id}-guide`}
          data-testid="style-guide"
          rows={5}
          maxLength={4000}
          value={guide}
          onChange={(e) => onGuide(e.target.value)}
          placeholder="Trait encré irrégulier, palette bleu nuit et ocre, lumière basse, grain de papier…"
          className="w-full resize-y rounded-chip border border-line-strong bg-canvas px-3 py-2 text-sm leading-relaxed text-ink placeholder:text-ink-muted"
        />
        <p className="text-xs text-ink-muted">
          Claude le suit quand il écrit un prompt ou propose une idée.
        </p>
      </div>
      {error && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <NextSlot>
          <NextButton data-testid="adopt-style" disabled={saving || uploading} onClick={onAdopt}>
            {saving ? "Un instant…" : "Adopter ce style"}
          </NextButton>
        </NextSlot>
        <Button variant="ghost" onClick={onCancel}>
          Annuler
        </Button>
      </div>
    </section>
  );
}

/** The form with its data: `initial` is what a style exploration proposes, else the style as
 * it is, to edit. */
export function StyleEditor({
  universe,
  initial,
  onDone,
  onCancel,
}: {
  universe: Universe;
  initial?: readonly StyleImage[];
  onDone: () => void;
  onCancel: () => void;
}) {
  const current = styleImages(universe.style);
  const [images, setImages] = useState<StyleImage[]>(() => [...(initial ?? current)]);
  const [guide, setGuide] = useState(() => styleGuideOf(universe.style));
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [asking, setAsking] = useState(false);
  const adopt = useAdoptStyle(universe.id);
  const draft = useStyleGuide();
  const body = images.length
    ? {
        action: "style_guide" as const,
        universe_id: universe.id,
        asset_ids: images.map((i) => i.asset_id),
        mode: "copilot" as const,
      }
    : null;
  const estimate = useAssistEstimate(body);
  const write = (confirmUsd: number | null) =>
    body &&
    draft.mutate(
      { ...body, confirm_usd: confirmUsd },
      { onSuccess: (out) => setGuide(out.guide), onSettled: () => setAsking(false) },
    );
  const upload = async (file: File) => {
    setUploading(true);
    setUploadError(null);
    try {
      const a = await uploadFile(file);
      setImages((held) =>
        withStyleImage(held, {
          asset_id: a.id,
          sha256: a.sha256,
          width: a.width ?? null,
          height: a.height ?? null,
        }),
      );
    } catch (e) {
      setUploadError(e instanceof Error ? e.message : "l’import a échoué");
    } finally {
      setUploading(false);
    }
  };
  return (
    <StyleForm
      images={images}
      current={current}
      guide={guide}
      uploading={uploading}
      saving={adopt.isPending}
      error={adopt.error?.message ?? draft.error?.message ?? uploadError}
      onImages={setImages}
      onGuide={setGuide}
      onUpload={(file) => void upload(file)}
      onAdopt={() =>
        adopt.mutate(
          { anchors: images.map((i) => i.asset_id), guide },
          {
            onSuccess: () => {
              toast(
                images.length
                  ? "Style adopté : les prochaines images du Lab le suivent."
                  : "Guide de style enregistré.",
              );
              onDone();
            },
          },
        )
      }
      onCancel={onCancel}
      drafting={
        body && (
          <LaunchButton
            quiet
            label={draft.isPending ? "Claude regarde les images…" : "Rédiger avec Claude"}
            testId="draft-guide"
            estimate={estimate.data}
            estimating={estimate.isFetching}
            disabledReason={estimate.isError ? estimate.error.message : null}
            launching={draft.isPending}
            confirming={asking}
            onRequest={() => (estimate.data?.requires_confirmation ? setAsking(true) : write(null))}
            onConfirm={(usd) => write(usd)}
            onCancel={() => setAsking(false)}
          />
        )
      }
    />
  );
}
