"use client";

import { CircleAlert, ImagePlus, RotateCcw } from "lucide-react";
import { useRef } from "react";
import { RefChip } from "@/components/studio/ref-chip";
import { Button } from "@/components/ui/button";
import { assetContentUrl } from "@/lib/browser-api";
import type { Delivery, PlannedReference, ReferencePlan } from "@/lib/lab";
import { cn } from "@/lib/utils";

function thumbnailOf(r: PlannedReference): string | null {
  const a = r.asset;
  if (a.thumbnail_asset_id) return assetContentUrl(a.thumbnail_asset_id);
  return a.kind === "image" ? assetContentUrl(a.id) : null;
}

/**
 * The references of the next generation (docs/plan.md 17.4 and S4): what the planner chose
 * (violet "auto"), what the creator added ("manuel"), imports for this generation only
 * (hatched). Each can be removed; `+` imports an image, `⟲` restores the planner's choice.
 */
export function ReferenceTray({
  plan,
  delivery,
  pending,
  error,
  edited,
  uploading,
  uploadError,
  onRemove,
  onUpload,
  onReset,
  thumbnailSrc = thumbnailOf,
}: {
  plan: ReferencePlan | undefined;
  /** Where each reference goes in the request a launch would send (the estimate's). */
  delivery?: Delivery | null;
  /** A new plan is being computed. */
  pending: boolean;
  error: string | null;
  /** The creator changed the planner's choice: `⟲` can restore it. */
  edited: boolean;
  uploading: boolean;
  uploadError: string | null;
  onRemove: (assetId: string) => void;
  onUpload: (file: File) => void;
  onReset: () => void;
  /** Where a reference's thumbnail comes from (the /dev/ui gallery serves its own). */
  thumbnailSrc?: (reference: PlannedReference) => string | null;
}) {
  const input = useRef<HTMLInputElement>(null);
  const references = plan?.references ?? [];
  const limit = plan?.limits.images;
  const sent = new Map((delivery?.references ?? []).map((r) => [r.asset_id, r]));
  return (
    <section
      aria-label="Références"
      aria-busy={pending || uploading || undefined}
      data-testid="reference-tray"
      className="flex flex-col gap-2"
    >
      <div className="flex items-center justify-between gap-2 text-xs text-ink-muted">
        <span className="font-medium text-ink">
          Références{" "}
          <span className="tabular-nums" data-testid="reference-count">
            {references.length}
            {limit !== undefined ? ` / ${limit}` : ""}
          </span>
        </span>
        <span className="flex items-center gap-3">
          <span>
            <span className="text-claude-ink">auto</span> · manuel ·{" "}
            <span
              aria-hidden="true"
              className="hatched inline-block size-2.5 rounded-sm border border-line align-[-1px]"
            />{" "}
            temporaire
          </span>
        </span>
      </div>
      {delivery?.endpoint && (
        <p
          className="text-[0.6875rem] break-all text-ink-muted"
          data-testid="reference-endpoint"
          title="L’endpoint qui recevra la requête"
        >
          Requête vers <span className="font-mono">{delivery.endpoint}</span>
        </p>
      )}
      <ul className="flex min-h-9 flex-wrap items-center gap-1.5" aria-label="Références prévues">
        {references.map((r) => {
          const goes = delivery ? sent.get(r.reference.item.asset_id) : undefined;
          const lost = delivery !== undefined && delivery !== null && !goes?.fields.length;
          return (
            <li
              key={r.reference.item.asset_id}
              className="flex items-center gap-1"
              data-testid="planned-reference"
              data-asset-id={r.reference.item.asset_id}
              data-source={r.reference.source}
              data-scope={r.reference.scope}
              data-tag={r.tag}
              data-field={goes?.fields.join(" ") || undefined}
              data-lost={lost ? "true" : undefined}
            >
              <span className="text-[0.6875rem] text-ink-muted tabular-nums">{r.tag}</span>
              <RefChip
                assetId={r.reference.item.asset_id}
                label={r.entity_name ?? r.reference.item.label}
                role={r.reference.item.role}
                source={r.reference.source}
                scope={r.reference.scope}
                thumbnailUrl={thumbnailSrc(r)}
                reason={r.reference.item.reason}
                onRemove={() => onRemove(r.reference.item.asset_id)}
              />
              {goes && goes.fields.length > 0 && (
                <span
                  className="font-mono text-[0.6875rem] text-ink-muted"
                  title="Le champ de la requête qui portera cette image"
                >
                  → {goes.fields.join(", ")}
                </span>
              )}
              {lost && (
                <span
                  className="text-[0.6875rem] text-danger"
                  title="Le modèle ne la recevrait pas"
                >
                  ne part pas
                </span>
              )}
            </li>
          );
        })}
        {references.length === 0 && !pending && (
          <li className="text-xs text-ink-muted">
            Mentionnez une entité avec @ : ses références approuvées s’ajoutent seules.
          </li>
        )}
        <li className="flex items-center gap-1">
          <input
            ref={input}
            type="file"
            accept="image/png,image/jpeg,image/webp"
            className="sr-only"
            data-testid="reference-upload"
            aria-label="Importer une image de référence"
            tabIndex={-1}
            onChange={(event) => {
              const file = event.target.files?.[0];
              if (file) onUpload(file);
              event.target.value = "";
            }}
          />
          <Button
            variant="outline"
            size="sm"
            onClick={() => input.current?.click()}
            disabled={uploading}
            title="Importer une image pour cette génération"
          >
            <ImagePlus aria-hidden="true" />
            {uploading ? "Import…" : "Importer"}
          </Button>
          {edited && (
            <Button
              variant="ghost"
              size="sm"
              onClick={onReset}
              title="Revenir aux références proposées"
            >
              <RotateCcw aria-hidden="true" />
              Rétablir
            </Button>
          )}
        </li>
      </ul>
      {(error || uploadError) && (
        <p role="alert" className="text-xs text-danger">
          {error ?? uploadError}
        </p>
      )}
      {plan && plan.problems.length > 0 && (
        <ul
          className="flex flex-col gap-1"
          aria-label="Points d’attention"
          data-testid="reference-problems"
        >
          {plan.problems.map((p, i) => (
            <li
              key={`${p.code}-${i}`}
              data-code={p.code}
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
    </section>
  );
}
