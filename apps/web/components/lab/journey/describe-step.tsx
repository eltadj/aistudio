"use client";

import { journeySubject } from "@/lib/journey";
import { useMutation } from "@tanstack/react-query";
import type { PromptDoc } from "@studio/ts-types/ir";
import { ArrowRight, CircleAlert, ImagePlus, X } from "lucide-react";
import { type DragEvent, useEffect, useRef, useState } from "react";
import { PromptEditor } from "@/components/prompt/prompt-editor";
import { Thumb } from "@/components/studio/thumb";
import { Button } from "@/components/ui/button";
import { assetContentUrl } from "@/lib/browser-api";
import type { Exploration } from "@/lib/lab";
import { useDebounced, useUpdateExploration } from "@/lib/lab-queries";
import { emptyPromptDoc, toApiPromptDoc } from "@/lib/prompt-doc";
import { uploadFile } from "@/lib/upload";
import { cn } from "@/lib/utils";

/** Pause before the description typed is saved. */
const SAVE_DELAY_MS = 800;
const MAX_IMAGES = 20;

/**
 * Step 2, Décrire (docs/plan.md 17.7): free text with mentions, and images dropped or chosen
 * (sketches, boards), hashed and deduplicated on upload. Saved as the exploration's brief as
 * soon as it settles; « Continuer » goes on to Structurer.
 */
export function DescribeStep({
  exploration,
  disabled,
  onContinue,
}: {
  exploration: Exploration;
  disabled: boolean;
  onContinue: () => void;
}) {
  const update = useUpdateExploration(exploration.id);
  const [initial] = useState(() => {
    const doc = (exploration.brief.prompt as PromptDoc | undefined) ?? emptyPromptDoc("fr");
    const ids = exploration.brief.asset_ids ?? [];
    return { doc, ids, json: JSON.stringify({ prompt: toApiPromptDoc(doc), asset_ids: ids }) };
  });
  const [prompt, setPrompt] = useState<PromptDoc>(initial.doc);
  const [assetIds, setAssetIds] = useState<string[]>(initial.ids);
  const [dragging, setDragging] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  const brief = { prompt: toApiPromptDoc(prompt), asset_ids: assetIds };
  const settled = useDebounced(brief, SAVE_DELAY_MS);
  const lastSent = useRef(initial.json);
  const save = update.mutate;
  useEffect(() => {
    const json = JSON.stringify(settled);
    if (disabled || json === lastSent.current) return;
    lastSent.current = json;
    save({ brief: settled });
  }, [settled, disabled, save]);

  const upload = useMutation({
    mutationFn: uploadFile,
    onSuccess: (asset) => {
      if (asset.kind !== "image") throw new Error("seules les images servent de description");
      setAssetIds((ids) =>
        ids.includes(asset.id) ? ids : [...ids, asset.id].slice(0, MAX_IMAGES),
      );
    },
  });
  const add = (files: FileList | null) => {
    for (const file of Array.from(files ?? [])) upload.mutate(file);
  };
  const onDrop = (event: DragEvent) => {
    event.preventDefault();
    setDragging(false);
    if (!disabled) add(event.dataTransfer.files);
  };

  const pending = update.isPending || JSON.stringify(brief) !== JSON.stringify(settled);
  return (
    <section
      aria-label="Décrire"
      data-testid="describe-step"
      className="flex flex-col gap-4 rounded-card border border-line bg-panel p-4"
    >
      <header className="flex items-baseline justify-between gap-2">
        <h2 className="text-sm font-semibold">2 · Décrire {journeySubject(exploration.kind)}</h2>
        <span className="text-xs text-ink-muted" data-testid="brief-saved" aria-live="polite">
          {update.isError ? "" : pending ? "Enregistrement…" : "Enregistré"}
        </span>
      </header>
      <PromptEditor
        label="Description"
        placeholder={
          exploration.kind === "location"
            ? "Quel est ce lieu ? Architecture, matières, lumière, ce qui ne bouge jamais (portes, fenêtres, mobilier)… En français ou en anglais ; @ mentionne une entité."
            : "Qui est-il ? Silhouette, âge, tenue, caractère… En français ou en anglais ; @ mentionne une entité (« le frère de @Mira »)."
        }
        language="fr"
        initial={prompt}
        onChange={setPrompt}
        disabled={disabled}
        className="min-h-28"
      />
      <div
        onDragOver={(event) => {
          event.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
        data-testid="brief-images"
        className={cn(
          "flex flex-col gap-2 rounded-chip border border-dashed border-line p-3",
          dragging && "border-ink bg-raised",
        )}
      >
        <div className="flex items-center justify-between gap-2 text-xs">
          <span className="font-medium text-ink">
            Images importées <span className="text-ink-muted tabular-nums">{assetIds.length}</span>
          </span>
          <span className="text-ink-muted">Glissez des croquis ou des planches ici</span>
        </div>
        <ul className="flex flex-wrap items-center gap-2" aria-label="Images de la description">
          {assetIds.map((id) => (
            <li key={id} className="relative" data-asset-id={id}>
              <Thumb src={assetContentUrl(id)} alt="Image importée" seed={id} className="size-16" />
              <Button
                variant="outline"
                size="icon-xs"
                className="absolute -top-1.5 -right-1.5 size-5 bg-canvas"
                aria-label="Retirer l’image"
                disabled={disabled}
                onClick={() => setAssetIds((ids) => ids.filter((x) => x !== id))}
              >
                <X aria-hidden="true" />
              </Button>
            </li>
          ))}
          <li>
            <Button
              variant="outline"
              size="sm"
              className="h-16"
              disabled={disabled || upload.isPending || assetIds.length >= MAX_IMAGES}
              onClick={() => input.current?.click()}
            >
              <ImagePlus aria-hidden="true" />
              {upload.isPending ? "Import…" : "Importer"}
            </Button>
            <input
              ref={input}
              type="file"
              accept="image/*"
              multiple
              hidden
              data-testid="brief-upload"
              onChange={(event) => {
                add(event.target.files);
                event.target.value = "";
              }}
            />
          </li>
        </ul>
        {upload.isError && (
          <p role="alert" className="flex items-center gap-1 text-xs text-danger">
            <CircleAlert aria-hidden="true" className="size-3.5" />
            {upload.error.message}
          </p>
        )}
      </div>
      {update.isError && (
        <p role="alert" className="text-xs text-danger">
          La description n’est pas enregistrée : {update.error.message}
        </p>
      )}
      <div className="flex justify-end">
        <Button
          data-testid="describe-continue"
          disabled={disabled}
          onClick={() => {
            const json = JSON.stringify(brief);
            if (!disabled && json !== lastSent.current) {
              lastSent.current = json;
              save({ brief });
            }
            onContinue();
          }}
        >
          Continuer
          <ArrowRight aria-hidden="true" />
        </Button>
      </div>
    </section>
  );
}
