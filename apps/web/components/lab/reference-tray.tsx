"use client";

import { CircleAlert, ImagePlus, RotateCcw } from "lucide-react";
import { useRef, useState } from "react";
import { RefChip } from "@/components/studio/ref-chip";
import { Thumb } from "@/components/studio/thumb";
import { Button } from "@/components/ui/button";
import { assetContentUrl } from "@/lib/browser-api";
import type { Delivery, PlannedReference, ReferencePlan } from "@/lib/lab";
import { type FirstFrame, openingWords, PART_LABELS, partOf } from "@/lib/opening";
import { REF_ROLE_LABELS } from "@/lib/refs";
import { cn } from "@/lib/utils";

function thumbnailOf(r: PlannedReference): string | null {
  const a = r.asset;
  if (a.thumbnail_asset_id) return assetContentUrl(a.thumbnail_asset_id);
  return a.kind === "image" ? assetContentUrl(a.id) : null;
}

/** An image placed for a video starts it, or only inspires it (ST-38). */
function StartSwitch({
  name,
  starts,
  onChange,
}: {
  name: string;
  starts: boolean;
  onChange: (starts: boolean) => void;
}) {
  return (
    <span
      role="group"
      aria-label={`Rôle de ${name}`}
      data-testid="start-switch"
      className="flex rounded-chip border border-line p-0.5"
    >
      {[
        { value: true, label: "Départ", title: "La vidéo commence exactement par cette image" },
        {
          value: false,
          label: "Inspiration",
          title: "La vidéo s’en inspire et commence autrement",
        },
      ].map((o) => (
        <button
          key={o.label}
          type="button"
          aria-pressed={starts === o.value}
          title={o.title}
          onClick={() => {
            if (starts !== o.value) onChange(o.value);
          }}
          className={cn(
            "h-6 rounded-[calc(var(--radius-chip)-2px)] px-2 text-xs transition-colors",
            starts === o.value
              ? "bg-overlay text-ink"
              : "text-ink-muted hover:bg-raised hover:text-ink",
          )}
        >
          {o.label}
        </button>
      ))}
    </span>
  );
}

/** Past this many, the tray opens on one line of thumbnails: the work stays on screen (ST-23). */
const FOLD_ABOVE = 4;

/**
 * The references of the next generation (docs/plan.md 17.4 and S4): what the planner chose
 * (violet "auto"), what the creator added ("manuel"), imports for this generation only
 * (hatched). Each can be removed; `+` imports an image, `⟲` restores the planner's choice.
 * For a video (`opening`), it says what the video starts from, and lets the person change it.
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
  opening,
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
  /** A video: what the person said of its first image. */
  opening?: {
    brought: boolean;
    onStart: (first: FirstFrame) => void;
    onBring: (bring: boolean) => void;
  };
  /** Where a reference's thumbnail comes from (the /dev/ui gallery serves its own). */
  thumbnailSrc?: (reference: PlannedReference) => string | null;
}) {
  const input = useRef<HTMLInputElement>(null);
  const references = plan?.references ?? [];
  const limit = plan?.limits.images;
  const sent = new Map((delivery?.references ?? []).map((r) => [r.asset_id, r]));
  const [unfolded, setUnfolded] = useState(false);
  const foldable = references.length > FOLD_ABOVE;
  const isLost = (assetId: string) => Boolean(delivery) && !sent.get(assetId)?.fields.length;
  // One that would not go is never hidden.
  const folded =
    foldable && !unfolded && !references.some((r) => isLost(r.reference.item.asset_id));
  const words = opening && plan ? openingWords(plan, opening.brought) : null;
  return (
    <section
      aria-label="Références"
      aria-busy={pending || uploading || undefined}
      data-testid="reference-tray"
      className={cn("flex flex-col gap-2", references.length > 0 && "w-full")}
    >
      {references.length > 0 && (
        <p className="flex flex-wrap items-center gap-x-2 text-xs text-ink-muted">
          <span className="font-medium text-ink">
            Références{" "}
            <span className="tabular-nums" data-testid="reference-count">
              {references.length}
              {limit !== undefined ? ` / ${limit}` : ""}
            </span>
          </span>
          {delivery?.endpoint && (
            <span data-testid="reference-endpoint" title={`Requête vers ${delivery.endpoint}`}>
              {references.every((r) => sent.get(r.reference.item.asset_id)?.fields.length)
                ? "Le modèle les reçoit toutes."
                : "Le modèle ne les reçoit pas toutes."}
            </span>
          )}
        </p>
      )}
      <ul className="flex flex-wrap items-center gap-1.5" aria-label="Références prévues">
        {references.map((r) => {
          const goes = delivery ? sent.get(r.reference.item.asset_id) : undefined;
          const lost = isLost(r.reference.item.asset_id);
          const name = r.entity_name ?? r.reference.item.label;
          const part = opening && plan ? partOf(plan, r) : null;
          const role = part ? PART_LABELS[part] : REF_ROLE_LABELS[r.reference.item.role];
          return (
            <li
              key={r.reference.item.asset_id}
              className="flex flex-wrap items-center gap-1"
              data-testid="planned-reference"
              data-asset-id={r.reference.item.asset_id}
              data-source={r.reference.source}
              data-scope={r.reference.scope}
              data-tag={r.tag}
              data-field={goes?.fields.join(" ") || undefined}
              data-lost={lost ? "true" : undefined}
              data-part={part ?? undefined}
              title={
                folded
                  ? `${r.tag} · ${name}, ${role}`
                  : goes?.fields.length
                    ? `Envoyée dans ${goes.fields.join(", ")}`
                    : undefined
              }
            >
              {folded ? (
                <Thumb
                  src={thumbnailSrc(r)}
                  alt={`${r.tag}, ${name}`}
                  seed={r.reference.item.asset_id}
                  className="size-7 text-[0.625rem]"
                />
              ) : (
                <>
                  <span className="text-[0.6875rem] text-ink-muted tabular-nums">{r.tag}</span>
                  <RefChip
                    assetId={r.reference.item.asset_id}
                    label={name}
                    role={r.reference.item.role}
                    roleLabel={role}
                    source={r.reference.source}
                    scope={r.reference.scope}
                    thumbnailUrl={thumbnailSrc(r)}
                    reason={r.reference.item.reason}
                    onRemove={() => onRemove(r.reference.item.asset_id)}
                  />
                  {part && (
                    <StartSwitch
                      name={name}
                      starts={part === "start"}
                      onChange={(starts) =>
                        opening?.onStart(starts ? r.reference.item.asset_id : "none")
                      }
                    />
                  )}
                </>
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
        <li className="flex items-center gap-1">
          {foldable && (
            <Button
              variant="ghost"
              size="sm"
              aria-expanded={!folded}
              data-testid="reference-fold"
              onClick={() => setUnfolded(folded)}
            >
              {folded ? "Voir le détail" : "Replier"}
            </Button>
          )}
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
            {uploading ? "Import…" : references.length ? "Importer" : "Importer une image"}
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
      {words && (
        <p
          className="flex flex-wrap items-center gap-x-2 text-xs text-ink-muted"
          data-testid="opening-words"
        >
          {words.said}
          {words.bring && (
            <Button
              variant="ghost"
              size="sm"
              data-testid="bring-references"
              onClick={() => opening?.onBring(words.bring!.value)}
            >
              {words.bring.label}
            </Button>
          )}
        </p>
      )}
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
