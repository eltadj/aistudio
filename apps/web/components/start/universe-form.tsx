"use client";

import { ImagePlus, Sparkles, X } from "lucide-react";
import { type FormEvent, useId, useRef, useState } from "react";
import { Thumb } from "@/components/studio/thumb";
import { Button } from "@/components/ui/button";
import { assetContentUrl } from "@/lib/browser-api";
import {
  EMPTY_FORM,
  EPISODE_SECONDS,
  type FormErrors,
  MAX_STYLE_IMAGES,
  type StyleImage,
  UNIVERSE_FORMATS,
  type UniverseForm as Form,
  formErrors,
  universeSlug,
} from "@/lib/start";
import { cn } from "@/lib/utils";

const FIELD =
  "w-full rounded-chip border border-line bg-raised px-3 text-sm text-ink placeholder:text-ink-muted";

/** The frame of a format, drawn at its ratio. */
function FormatShape({ format }: { format: string }) {
  const [w, h] = format.split(":").map(Number) as [number, number];
  const scale = 18 / Math.max(w, h);
  return (
    <span
      aria-hidden="true"
      className="inline-block rounded-[2px] border border-current"
      style={{ width: w * scale, height: h * scale }}
    />
  );
}

/**
 * S2 « Créer un univers » (docs/plan.md 17.5 and 17.8, J0): name, logline, format, episode
 * length, art direction and up to three style images. The slug is the name's; a taken one
 * gets -2, -3… when sent.
 */
export function UniverseForm({
  initial = EMPTY_FORM,
  initialErrors = {},
  pending = false,
  error = null,
  onSubmit,
  upload,
  imageSrc = (image) => assetContentUrl(image.asset_id),
}: {
  initial?: Form;
  /** Errors shown from the start (the /dev/ui gallery). */
  initialErrors?: FormErrors;
  pending?: boolean;
  error?: string | null;
  onSubmit: (form: Form) => void;
  /** Stores a picked file and gives the style image (lib/upload.ts). */
  upload?: (file: File) => Promise<StyleImage>;
  imageSrc?: (image: StyleImage) => string;
}) {
  const [form, setForm] = useState<Form>(initial);
  const [errors, setErrors] = useState<FormErrors>(initialErrors);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const files = useRef<HTMLInputElement>(null);
  const id = useId();
  const set = <K extends keyof Form>(field: K, value: Form[K]) => {
    setForm((f) => ({ ...f, [field]: value }));
    // An edited field loses its error; the others keep theirs until the next submit.
    setErrors((e) => {
      const rest = { ...e };
      delete rest[field as keyof FormErrors];
      return rest;
    });
  };

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const found = formErrors(form);
    setErrors(found);
    if (Object.keys(found).length === 0) onSubmit(form);
  };

  const addImages = async (picked: FileList | null) => {
    if (!picked || !upload) return;
    const room = MAX_STYLE_IMAGES - form.styleImages.length;
    setUploading(true);
    setUploadError(null);
    try {
      const added: StyleImage[] = [];
      for (const file of Array.from(picked).slice(0, room)) added.push(await upload(file));
      setForm((f) => ({
        ...f,
        styleImages: [
          ...f.styleImages,
          ...added.filter((a) => !f.styleImages.some((s) => s.sha256 === a.sha256)),
        ],
      }));
    } catch (e) {
      setUploadError(e instanceof Error ? e.message : "l’import a échoué");
    } finally {
      setUploading(false);
    }
  };

  const slug = form.name.trim() ? universeSlug(form.name) : null;
  return (
    <form
      onSubmit={submit}
      noValidate
      aria-label="Créer un univers"
      data-testid="universe-form"
      className="flex flex-col gap-4"
    >
      <div className="flex flex-col gap-1">
        <label htmlFor={`${id}-name`} className="text-sm font-medium">
          Nom
        </label>
        <input
          id={`${id}-name`}
          name="name"
          data-testid="universe-name"
          value={form.name}
          onChange={(e) => set("name", e.target.value)}
          placeholder="La Laverie de la Lune"
          aria-invalid={errors.name ? true : undefined}
          aria-describedby={`${id}-name-hint`}
          className={cn(FIELD, "h-9")}
        />
        <p
          id={`${id}-name-hint`}
          className={cn("text-xs", errors.name ? "text-danger" : "text-ink-muted")}
        >
          {errors.name ?? (slug ? `Adresse : /u/${slug}` : "Le nom de la série ou du monde.")}
        </p>
      </div>

      <div className="flex flex-col gap-1">
        <label htmlFor={`${id}-logline`} className="text-sm font-medium">
          Logline <span className="font-normal text-ink-muted">(facultatif)</span>
        </label>
        <input
          id={`${id}-logline`}
          name="logline"
          data-testid="universe-logline"
          value={form.logline}
          onChange={(e) => set("logline", e.target.value)}
          placeholder="Chaque nuit, une laverie automatique recoud les vies de son quartier."
          className={cn(FIELD, "h-9")}
        />
      </div>

      <div className="flex flex-wrap gap-6">
        <fieldset className="flex flex-col gap-1">
          <legend className="mb-1 text-sm font-medium">Format</legend>
          <div className="flex flex-wrap gap-1" role="radiogroup" aria-label="Format des épisodes">
            {UNIVERSE_FORMATS.map((format) => (
              <button
                key={format}
                type="button"
                role="radio"
                aria-checked={form.format === format}
                data-testid={`universe-format-${format}`}
                onClick={() => set("format", format)}
                className={cn(
                  "flex h-12 w-14 flex-col items-center justify-center gap-1 rounded-chip border text-xs tabular-nums",
                  form.format === format
                    ? "border-ink-muted bg-overlay text-ink"
                    : "border-line text-ink-muted hover:bg-raised hover:text-ink",
                )}
              >
                <FormatShape format={format} />
                {format}
              </button>
            ))}
          </div>
        </fieldset>
        <div className="flex flex-col gap-1">
          <label htmlFor={`${id}-seconds`} className="text-sm font-medium">
            Durée d’un épisode
          </label>
          <span className="flex items-center gap-2">
            <input
              id={`${id}-seconds`}
              type="number"
              name="episode_s"
              data-testid="universe-seconds"
              min={EPISODE_SECONDS.min}
              max={EPISODE_SECONDS.max}
              step={1}
              value={Number.isNaN(form.episodeSeconds) ? "" : form.episodeSeconds}
              onChange={(e) => set("episodeSeconds", e.target.valueAsNumber)}
              aria-invalid={errors.episodeSeconds ? true : undefined}
              aria-describedby={`${id}-seconds-hint`}
              className={cn(FIELD, "h-9 w-24 tabular-nums")}
            />
            <span className="text-sm text-ink-muted">s</span>
          </span>
          <p
            id={`${id}-seconds-hint`}
            className={cn("text-xs", errors.episodeSeconds ? "text-danger" : "text-ink-muted")}
          >
            {errors.episodeSeconds ?? "Un format court : 30 à 90 s."}
          </p>
        </div>
      </div>

      <div className="flex flex-col gap-1">
        <label htmlFor={`${id}-style`} className="text-sm font-medium">
          Direction artistique <span className="font-normal text-ink-muted">(facultatif)</span>
        </label>
        <textarea
          id={`${id}-style`}
          name="guide"
          data-testid="universe-art-direction"
          rows={3}
          value={form.artDirection}
          onChange={(e) => set("artDirection", e.target.value)}
          placeholder="Gouache texturée, néons verts la nuit, contours épais, palette chaude le jour."
          className={cn(FIELD, "resize-y py-2")}
        />
        <p className="text-xs text-ink-muted">Claude s’en sert comme guide de style dans le Lab.</p>
      </div>

      <div className="flex flex-col gap-2">
        <span className="text-sm font-medium">
          Images de style{" "}
          <span className="font-normal text-ink-muted">
            ({form.styleImages.length}/{MAX_STYLE_IMAGES}, facultatif)
          </span>
        </span>
        <ul className="flex flex-wrap items-end gap-2" aria-label="Images de style">
          {form.styleImages.map((image, i) => (
            <li key={image.sha256} className="relative w-20" data-testid="style-image">
              <Thumb
                src={imageSrc(image)}
                alt={`Image de style ${i + 1}`}
                seed={image.sha256}
                ratio={image.width && image.height ? `${image.width} / ${image.height}` : "1 / 1"}
              />
              <Button
                type="button"
                size="icon-xs"
                variant="outline"
                aria-label={`Retirer l’image de style ${i + 1}`}
                className="absolute top-1 right-1 bg-panel"
                onClick={() =>
                  set(
                    "styleImages",
                    form.styleImages.filter((s) => s.sha256 !== image.sha256),
                  )
                }
              >
                <X aria-hidden="true" />
              </Button>
            </li>
          ))}
          {form.styleImages.length < MAX_STYLE_IMAGES && (
            <li>
              <input
                ref={files}
                type="file"
                multiple
                accept="image/png,image/jpeg,image/webp"
                className="sr-only"
                tabIndex={-1}
                data-testid="style-upload"
                aria-label="Importer des images de style"
                onChange={(e) => {
                  void addImages(e.target.files);
                  e.target.value = "";
                }}
              />
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={!upload || uploading}
                onClick={() => files.current?.click()}
              >
                <ImagePlus aria-hidden="true" />
                {uploading ? "Import…" : "Importer"}
              </Button>
            </li>
          )}
        </ul>
        {(uploadError || errors.styleImages) && (
          <p role="alert" className="text-xs text-danger">
            {uploadError ?? errors.styleImages}
          </p>
        )}
      </div>

      {error && (
        <p role="alert" className="text-sm text-danger" data-testid="universe-error">
          {error}
        </p>
      )}
      <div>
        <Button type="submit" disabled={pending} data-testid="create-universe">
          <Sparkles aria-hidden="true" />
          {pending ? "Création…" : "Créer l’univers"}
        </Button>
      </div>
    </form>
  );
}
