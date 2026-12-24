"use client";

import { CircleAlert, ImagePlus, Pause, Play, X } from "lucide-react";
import Link from "next/link";
import { useRef, useState } from "react";
import { Thumb } from "@/components/studio/thumb";
import { Button } from "@/components/ui/button";
import { assetContentUrl } from "@/lib/browser-api";
import { type Clip, dropReference, startsFrom } from "@/lib/episode";
import { type ReferenceOverride, uploadOverride } from "@/lib/lab";
import { REF_ROLE_LABELS } from "@/lib/refs";
import { useSequence } from "@/lib/sequence";
import { uploadFile } from "@/lib/upload";
import { cn } from "@/lib/utils";

type Sent = Clip["next"]["references"][number];

const thumbOf = (asset: { id: string; thumbnail_asset_id: string | null }) =>
  assetContentUrl(asset.thumbnail_asset_id ?? asset.id);

function Picture({
  reference: r,
  aspect,
  busy,
  srcOf,
  onRemove,
}: {
  reference: Sent;
  aspect: string;
  busy: boolean;
  srcOf: typeof thumbOf;
  onRemove?: () => void;
}) {
  const item = r.reference.item;
  const start = item.role === "keyframe";
  const name = start
    ? "Image de départ"
    : item.role === "continuity"
      ? "Fin du clip précédent"
      : (r.entity_name ?? item.label);
  return (
    <li
      data-testid="next-reference"
      data-asset-id={item.asset_id}
      data-role={item.role}
      className={cn("flex flex-col gap-1", start ? "w-28" : "w-20")}
    >
      <span className="relative block">
        <Thumb
          src={srcOf(r.asset)}
          alt={name}
          seed={item.asset_id}
          label={name.charAt(0).toUpperCase()}
          ratio={start || item.role === "continuity" ? aspect : undefined}
          className="w-full"
        />
        {onRemove && (
          <Button
            variant="outline"
            size="icon"
            disabled={busy}
            aria-label={`Retirer ${name}`}
            title="Retirer"
            onClick={onRemove}
            className="absolute top-1 right-1 size-6 bg-canvas/85"
          >
            <X aria-hidden="true" />
          </Button>
        )}
      </span>
      <span className="truncate text-xs" title={name}>
        {name}
      </span>
      {!start && item.role !== "continuity" && (
        <span className="-mt-1 truncate text-[0.6875rem] text-ink-muted">
          {onRemove ? "ajoutée" : REF_ROLE_LABELS[item.role]}
        </span>
      )}
    </li>
  );
}

/**
 * What the next take of a clip is made from once its key image is validated (ST-43): that very
 * picture, where people and set are drawn together, and the voice of whoever speaks. Changing
 * who is in it is done by drawing it again; a picture added here goes with it.
 */
export function NextTake({
  next,
  overrides,
  aspect,
  storyboardHref,
  pending,
  error,
  readOnly = false,
  srcOf = thumbOf,
  onChange,
}: {
  next: Clip["next"];
  overrides: readonly ReferenceOverride[];
  aspect: string;
  storyboardHref: string;
  pending: boolean;
  error: string | null;
  readOnly?: boolean;
  /** Where the images are read from, when not the stored assets (the /dev/ui gallery). */
  srcOf?: typeof thumbOf;
  onChange: (overrides: ReferenceOverride[]) => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const images = next.references.filter((r) => r.reference.item.media === "image");
  const voices = next.references.filter((r) => r.reference.item.media === "audio");
  const sound = useSequence(voices.map((v) => assetContentUrl(v.asset.id)));
  const starts = startsFrom(next);
  const added = images.filter((r) => r.reference.source !== "auto");
  const busy = pending || uploading || readOnly;
  const receive = async (file: File) => {
    setUploading(true);
    setUploadError(null);
    try {
      onChange([...overrides, uploadOverride(await uploadFile(file), "image", file.name)]);
    } catch (e) {
      setUploadError(e instanceof Error ? e.message : String(e));
    } finally {
      setUploading(false);
    }
  };
  return (
    <div
      data-testid="next-references"
      aria-busy={pending || uploading || undefined}
      className="flex flex-col gap-3"
    >
      <p className="max-w-prose text-sm text-ink-muted">
        {starts > 1 ? "Le clip suit ces images" : "Le clip part de cette image"} : les personnages
        et le décor y sont dessinés ensemble.
        {!readOnly && (
          <>
            {" "}
            Pour les changer,{" "}
            <Link href={storyboardHref} className="text-ink underline underline-offset-2">
              redessinez {starts > 1 ? "l’image du plan" : "l’image"} dans le storyboard
            </Link>
            .
          </>
        )}
      </p>
      <div className="flex flex-wrap items-start gap-x-6 gap-y-3">
        <ul aria-label="Images envoyées" className="flex flex-wrap items-start gap-2">
          {images.map((r) => (
            <Picture
              key={r.reference.item.asset_id}
              reference={r}
              aspect={aspect}
              busy={busy}
              srcOf={srcOf}
              onRemove={
                r.reference.source !== "auto" && !readOnly
                  ? () => onChange(dropReference(overrides, r.reference.item.asset_id))
                  : undefined
              }
            />
          ))}
        </ul>
        {voices.length > 0 && (
          <ul aria-label="Voix envoyées" className="flex flex-col gap-2">
            {voices.map((v, i) => {
              const name = v.entity_name ?? v.reference.item.label;
              const live = sound.playing === i;
              const borrowed = next.problems.some(
                (p) =>
                  p.code === "storyboard_voice" &&
                  p.entity_id === v.reference.item.entity?.entity_id,
              );
              return (
                <li
                  key={v.reference.item.asset_id}
                  data-testid="next-voice"
                  data-asset-id={v.reference.item.asset_id}
                  className="flex items-center gap-2"
                >
                  <Button
                    variant="outline"
                    size="icon"
                    aria-label={live ? `Arrêter la voix de ${name}` : `Écouter la voix de ${name}`}
                    onClick={() => (live ? sound.stop() : sound.play(i))}
                  >
                    {live ? <Pause aria-hidden="true" /> : <Play aria-hidden="true" />}
                  </Button>
                  <span className="text-sm">
                    <span className="block font-medium">{name}</span>
                    <span className="block text-xs text-ink-muted">
                      {borrowed ? "voix du storyboard" : "sa voix"}
                    </span>
                  </span>
                </li>
              );
            })}
          </ul>
        )}
      </div>
      {!readOnly && (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <Button
            variant="outline"
            size="sm"
            disabled={busy}
            onClick={() => input.current?.click()}
          >
            <ImagePlus aria-hidden="true" />
            {uploading ? "Import…" : "Ajouter une image"}
          </Button>
          <p className="text-xs text-ink-muted">
            {added.length > 0
              ? "Une image a été ajoutée : le clip peut s’éloigner du dessin validé."
              : "Le clip pourra alors s’éloigner du dessin validé."}
          </p>
          <input
            ref={input}
            type="file"
            accept="image/png,image/jpeg,image/webp"
            className="sr-only"
            tabIndex={-1}
            aria-label="Importer une image pour la prochaine prise"
            data-testid="next-reference-upload"
            onChange={(event) => {
              const file = event.target.files?.[0];
              if (file) void receive(file);
              event.target.value = "";
            }}
          />
        </div>
      )}
      {next.problems.length > 0 && (
        <ul className="flex flex-col gap-1" aria-label="Points d’attention de la prochaine prise">
          {next.problems.map((p, i) => (
            <li
              key={`${p.code}-${i}`}
              className={cn(
                "flex items-start gap-1.5 text-xs",
                p.blocking ? "text-danger" : "text-cost",
              )}
            >
              <CircleAlert aria-hidden="true" className="mt-0.5 size-3.5 shrink-0" />
              {p.message}
            </li>
          ))}
        </ul>
      )}
      {(error ?? uploadError ?? sound.error) && (
        <p role="alert" className="text-xs text-danger">
          {error ?? uploadError ?? sound.error}
        </p>
      )}
    </div>
  );
}
