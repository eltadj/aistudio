"use client";

import { Check, CircleAlert, ImagePlus, RotateCcw, Trash2 } from "lucide-react";
import { useRef, useState } from "react";
import { Thumb } from "@/components/studio/thumb";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { assetContentUrl } from "@/lib/browser-api";
import { type CapsuleItem, referenceLabel } from "@/lib/capsule";
import { useActiveReferences } from "@/lib/capsule-queries";
import { type StoryboardShot, dropReference, referenceItem, replaceReference } from "@/lib/episode";
import { type ReferenceOverride, uploadOverride } from "@/lib/lab";
import { REF_ROLE_LABELS } from "@/lib/refs";
import { uploadFile } from "@/lib/upload";
import { cn } from "@/lib/utils";

type Planned = StoryboardShot["references"][number];

const thumbOf = (asset: { id: string; thumbnail_asset_id: string | null }) =>
  assetContentUrl(asset.thumbnail_asset_id ?? asset.id);

/** One reference: a click shows why it is there, what could take its place, and lets it go. */
function ReferenceTile({
  reference: r,
  alternatives,
  busy,
  srcOf,
  onOpen,
  onReplace,
  onImport,
  onRemove,
}: {
  reference: Planned;
  /** Approved references of who it shows; undefined while they load. */
  alternatives: readonly CapsuleItem[] | undefined;
  busy: boolean;
  srcOf: typeof thumbOf;
  onOpen: (open: boolean) => void;
  onReplace: (item: CapsuleItem) => void;
  onImport: () => void;
  onRemove: () => void;
}) {
  const item = r.reference.item;
  const name = r.entity_name ?? item.label;
  const manual = r.reference.source !== "auto";
  const [open, setOpen] = useState(false);
  const change = (next: boolean) => {
    setOpen(next);
    onOpen(next);
  };
  const done = (action: () => void) => () => {
    action();
    change(false);
  };
  return (
    <Popover open={open} onOpenChange={change}>
      <PopoverTrigger asChild>
        <button
          type="button"
          data-testid="shot-reference"
          data-asset-id={item.asset_id}
          data-source={r.reference.source}
          aria-label={`Référence : ${name}, ${REF_ROLE_LABELS[item.role]}`}
          className="flex w-20 flex-col gap-1 rounded-chip p-1 text-left hover:bg-raised"
        >
          <span className="relative block">
            <Thumb
              src={r.asset.kind === "image" ? srcOf(r.asset) : null}
              alt=""
              seed={item.asset_id}
              label={name.charAt(0).toUpperCase()}
              className="w-full"
            />
            {manual && (
              <span className="absolute right-1 bottom-1 rounded bg-canvas/85 px-1 text-[0.6875rem]">
                choisie
              </span>
            )}
          </span>
          <span className="truncate text-xs">{name}</span>
          <span className="-mt-1 truncate text-[0.6875rem] text-ink-muted">
            {REF_ROLE_LABELS[item.role]}
          </span>
        </button>
      </PopoverTrigger>
      <PopoverContent align="start" className="w-80" aria-label={`Changer la référence ${name}`}>
        <div className="flex flex-col gap-3">
          <p className="text-xs text-ink-muted">{item.reason || item.label}</p>
          {item.entity && (
            <>
              <p className="text-sm font-medium">Remplacer par</p>
              {alternatives === undefined ? (
                <p className="text-sm text-ink-muted">Chargement…</p>
              ) : alternatives.length === 0 ? (
                <p className="text-sm text-ink-muted">
                  {name} n’a pas d’autre référence approuvée.
                </p>
              ) : (
                <ul className="grid max-h-64 grid-cols-4 gap-1.5 overflow-y-auto p-0.5">
                  {alternatives.map((a) => {
                    const current = a.asset.id === item.asset_id;
                    return (
                      <li key={a.id}>
                        <button
                          type="button"
                          data-testid="reference-alternative"
                          data-asset-id={a.asset.id}
                          disabled={current || busy}
                          title={referenceLabel(a)}
                          aria-label={`${name}, ${referenceLabel(a)}`}
                          onClick={done(() => onReplace(a))}
                          className="relative block w-full rounded-chip hover:outline-2 hover:outline-ink disabled:hover:outline-0"
                        >
                          <Thumb
                            src={thumbOf(a.asset)}
                            alt=""
                            seed={a.asset.id}
                            ratio="3 / 4"
                            className={cn("w-full", current && "opacity-40")}
                          />
                          {current && (
                            <Check
                              aria-hidden="true"
                              className="absolute inset-0 m-auto size-5 text-ink"
                            />
                          )}
                        </button>
                      </li>
                    );
                  })}
                </ul>
              )}
            </>
          )}
          <div className="flex justify-between gap-2">
            <Button variant="outline" size="sm" disabled={busy} onClick={done(onImport)}>
              <ImagePlus aria-hidden="true" />
              Importer une image
            </Button>
            <Button variant="ghost" size="sm" disabled={busy} onClick={done(onRemove)}>
              <Trash2 aria-hidden="true" />
              Retirer
            </Button>
          </div>
        </div>
      </PopoverContent>
    </Popover>
  );
}

/**
 * The references of a shot (docs/plan.md 17.5, S14): what its image and its clip are made
 * from. Each one can be replaced by another approved reference, or by an imported image.
 */
export function ShotReferences({
  shot,
  pending,
  error,
  readOnly = false,
  srcOf = thumbOf,
  onChange,
}: {
  shot: StoryboardShot;
  pending: boolean;
  error: string | null;
  readOnly?: boolean;
  /** Where the images are read from, when not the stored assets (the /dev/ui gallery). */
  srcOf?: typeof thumbOf;
  onChange: (overrides: ReferenceOverride[]) => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  // What the imported image replaces; null: one more reference.
  const target = useRef<Planned | null>(null);
  const [asked, setAsked] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const alternatives = useActiveReferences(asked);
  const busy = pending || uploading || readOnly;
  const pick = (replaced: Planned | null) => {
    target.current = replaced;
    input.current?.click();
  };
  const receive = async (file: File) => {
    setUploading(true);
    setUploadError(null);
    try {
      const asset = await uploadFile(file);
      const added = uploadOverride(asset, "image", file.name);
      const replaced = target.current?.reference.item;
      onChange(
        replaced
          ? replaceReference(shot.overrides, replaced.asset_id, {
              ...added.item,
              role: replaced.role,
              entity: replaced.entity ?? null,
            })
          : [...shot.overrides, added],
      );
    } catch (e) {
      setUploadError(e instanceof Error ? e.message : String(e));
    } finally {
      setUploading(false);
    }
  };
  return (
    <section
      aria-label="Références du plan"
      aria-busy={pending || uploading || undefined}
      data-testid="shot-references"
      className="flex flex-col gap-2"
    >
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-sm font-semibold">Références</h3>
        {shot.overrides.length > 0 && !readOnly && (
          <Button
            variant="ghost"
            size="sm"
            disabled={busy}
            onClick={() => onChange([])}
            title="Revenir aux références proposées"
          >
            <RotateCcw aria-hidden="true" />
            Rétablir
          </Button>
        )}
      </div>
      <div className="-mx-1 flex flex-wrap items-start">
        {shot.references.map((r) => (
          <ReferenceTile
            key={r.reference.item.asset_id}
            reference={r}
            alternatives={
              r.reference.item.entity?.entity_id === asked
                ? alternatives.data?.filter((a) => a.asset.kind === "image")
                : undefined
            }
            busy={busy}
            srcOf={srcOf}
            onOpen={(open) => open && setAsked(r.reference.item.entity?.entity_id ?? null)}
            onReplace={(a) =>
              onChange(
                replaceReference(
                  shot.overrides,
                  r.reference.item.asset_id,
                  referenceItem(
                    a.asset,
                    `${r.entity_name ?? r.reference.item.label}, ${referenceLabel(a)}`,
                    r.reference.item,
                  ),
                ),
              )
            }
            onImport={() => pick(r)}
            onRemove={() => onChange(dropReference(shot.overrides, r.reference.item.asset_id))}
          />
        ))}
        {!readOnly && (
          <button
            type="button"
            disabled={busy}
            onClick={() => pick(null)}
            className="m-1 flex size-18 flex-col items-center justify-center gap-1 rounded-chip border border-dashed border-line-strong text-xs text-ink-muted hover:text-ink disabled:opacity-50"
          >
            <ImagePlus aria-hidden="true" className="size-4" />
            {uploading ? "Import…" : "Ajouter"}
          </button>
        )}
        <input
          ref={input}
          type="file"
          accept="image/png,image/jpeg,image/webp"
          className="sr-only"
          tabIndex={-1}
          aria-label="Importer une image de référence"
          data-testid="shot-reference-upload"
          onChange={(event) => {
            const file = event.target.files?.[0];
            if (file) void receive(file);
            event.target.value = "";
          }}
        />
      </div>
      {shot.problems.length > 0 && (
        <ul className="flex flex-col gap-1" aria-label="Points d’attention des références">
          {shot.problems.map((p, i) => (
            <li
              key={`${p.code}-${i}`}
              className={cn(
                "flex items-start gap-1.5 text-xs",
                p.blocking ? "text-danger" : "text-cost",
              )}
            >
              <CircleAlert aria-hidden="true" className="mt-px size-3.5 shrink-0" />
              {p.message}
            </li>
          ))}
        </ul>
      )}
      {(error ?? uploadError) && (
        <p role="alert" className="text-xs text-danger">
          {error ?? uploadError}
        </p>
      )}
    </section>
  );
}
