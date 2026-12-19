"use client";

import { CircleAlert, Plus } from "lucide-react";
import { type MouseEvent, useState } from "react";
import { AngleControl, ChoiceControl, MetaList, MetaRow } from "@/components/studio/meta-row";
import { SELECTED_OUTLINE } from "@/components/studio/selected-mark";
import { SuggestedTagChip, TagChip } from "@/components/studio/tag-chip";
import { Thumb } from "@/components/studio/thumb";
import { Button } from "@/components/ui/button";
import { assetContentUrl } from "@/lib/browser-api";
import { formatYaw } from "@/lib/format";
import {
  type OutputAttrs,
  attrMismatches,
  cleanTag,
  commonAttr,
  commonTags,
  refuseTag,
} from "@/lib/journey";
import { useAssistEstimate, useBulkOutputs, useSuggestTags } from "@/lib/journey-queries";
import type { GenerationOutput } from "@/lib/lab";
import { useUpdateOutput } from "@/lib/lab-queries";
import { type Choice, EXPRESSIONS, FRAMINGS, LIGHTINGS, POSES } from "@/lib/meta";
import { mediaRatio } from "@/lib/media";
import { cn } from "@/lib/utils";
import { LaunchButton } from "../launch-button";

export interface TagItem {
  output: GenerationOutput;
  /** What it was made for (the sheet cell), else its rank. */
  label: string;
  /** The sheet set it belongs to, for grouping. */
  group: string;
}

/** Outputs the archivist reads in one call (`SuggestTagsIn.output_ids`). */
const SUGGEST_MAX = 20;
const THUMB_HEIGHT = 112;

const FIELD_LABELS: Record<string, string> = {
  view_yaw: "angle",
  expression: "expression",
  pose: "pose",
  framing: "cadrage",
  lighting: "éclairage",
};

function choiceLabel(choices: Choice[], value: string | null | undefined): string {
  if (value === null || value === undefined) return "—";
  return choices.find((c) => c.value === value)?.label ?? value;
}

/** What the archivist saw, next to a field it read differently. */
function Detected({ value }: { value: string }) {
  return (
    <span
      className="inline-flex items-center gap-1 text-xs text-cost"
      data-testid="detected-mismatch"
    >
      <CircleAlert aria-hidden="true" className="size-3" />
      détecté : {value}
    </span>
  );
}

/**
 * Steps 8 and 9, Tags et métadonnées (docs/plan.md 17.7): every image of the sheet with its
 * tags, Claude's suggestions (violet, dashed) to accept or refuse, and the metadata with
 * their own controls (angle compass, expression, pose, framing, lighting). A selection of
 * several images is edited at once. « Suggérer des tags » asks the archivist, its estimate
 * first; a field it reads differently from what the image was made for is flagged.
 */
export function TagsStep({
  items,
  disabled,
  source,
}: {
  items: TagItem[];
  disabled: boolean;
  /** Where the images come from, shown in the heading. */
  source: "sheet" | "kept";
}) {
  const [picked, setPicked] = useState<string[]>([]);
  const [tag, setTag] = useState("");
  const [confirming, setConfirming] = useState(false);
  const ids = items.map((i) => i.output.id);
  const live = picked.filter((id) => ids.includes(id));
  const selection = live.length ? live : ids.slice(0, 1);
  const chosen = items.filter((i) => selection.includes(i.output.id)).map((i) => i.output);
  const bulk = useBulkOutputs();
  const update = useUpdateOutput();
  const suggest = useSuggestTags();
  const toSuggest = selection.slice(0, SUGGEST_MAX);
  const estimate = useAssistEstimate(
    disabled || toSuggest.length === 0 ? null : { action: "suggest_tags", output_ids: toSuggest },
  );

  const pick = (id: string, event: MouseEvent) => {
    if (event.metaKey || event.ctrlKey || event.shiftKey) {
      setPicked((p) => {
        const base = p.filter((x) => ids.includes(x));
        const current = base.length ? base : selection;
        return current.includes(id) ? current.filter((x) => x !== id) : [...current, id];
      });
    } else setPicked([id]);
  };
  const toggle = (id: string) =>
    setPicked((p) => {
      const base = p.filter((x) => ids.includes(x));
      const current = base.length ? base : selection;
      return current.includes(id) ? current.filter((x) => x !== id) : [...current, id];
    });

  const many = chosen.length > 1;
  const single = chosen.length === 1 ? chosen[0]! : null;
  const tags = many ? commonTags(chosen) : (single?.tags ?? []);
  const setAttrs = (attrs: Partial<OutputAttrs>) => bulk.mutate({ output_ids: selection, attrs });
  const addTag = () => {
    const clean = cleanTag(tag);
    setTag("");
    if (clean) bulk.mutate({ output_ids: selection, add_tags: [clean] });
  };
  const run = (confirmUsd: number | null) =>
    suggest.mutate(
      { output_ids: toSuggest, confirm_usd: confirmUsd },
      { onSettled: () => setConfirming(false) },
    );

  const yaw = commonAttr(chosen, "view_yaw");
  const mismatches = single ? attrMismatches(single) : [];
  const detected = single?.detected_attrs;
  const select = (
    field: "expression" | "pose" | "framing" | "lighting",
    label: string,
    choices: Choice[],
  ) => {
    const value = commonAttr(chosen, field);
    const mixed = many && value === undefined;
    return (
      <MetaRow label={label}>
        <ChoiceControl
          label={label}
          value={value ?? ""}
          choices={[{ value: "", label: mixed ? "Mixte" : "—" }, ...choices]}
          onChange={
            disabled
              ? undefined
              : (next) => setAttrs({ [field]: next === "" ? null : next } as Partial<OutputAttrs>)
          }
        />
        {single && mismatches.includes(field) && detected && (
          <Detected value={choiceLabel(choices, detected[field] as string | null)} />
        )}
      </MetaRow>
    );
  };

  if (items.length === 0) {
    return (
      <section
        aria-label="Tags et métadonnées"
        data-testid="tags-step"
        className="rounded-card border border-dashed border-line p-6 text-sm text-ink-muted"
      >
        Aucune image à décrire : lancez une planche, ou gardez des concepts.
      </section>
    );
  }

  const groups = [...new Set(items.map((i) => i.group))];
  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_22rem]" data-testid="tags-step">
      <section aria-label="Images à décrire" className="flex flex-col gap-3">
        <header className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold">
              8 · Tags et métadonnées {source === "sheet" ? "de la planche" : "des sorties gardées"}
            </h2>
            <p className="text-xs text-ink-muted">
              Cliquez une image ; ⇧ ou ⌘ en ajoute d’autres à la sélection.
            </p>
          </div>
          <LaunchButton
            label={`Suggérer des tags (${toSuggest.length})`}
            testId="suggest-tags"
            estimate={estimate.data}
            estimating={estimate.isFetching}
            disabledReason={
              disabled ? "Exploration archivée." : estimate.isError ? estimate.error.message : null
            }
            launching={suggest.isPending}
            confirming={confirming}
            onRequest={() =>
              estimate.data?.requires_confirmation ? setConfirming(true) : run(null)
            }
            onConfirm={(usd) => run(usd)}
            onCancel={() => setConfirming(false)}
          />
        </header>
        {suggest.isError && (
          <p role="alert" className="text-xs text-danger">
            {suggest.error.message}
          </p>
        )}
        {groups.map((group) => (
          <div key={group} className="flex flex-col gap-1.5">
            {groups.length > 1 && <span className="text-xs font-medium text-ink">{group}</span>}
            <ul className="flex flex-wrap gap-3" aria-label={group}>
              {items
                .filter((i) => i.group === group)
                .map(({ output: o, label }) => {
                  const on = selection.includes(o.id);
                  const ratio = mediaRatio({
                    kind: "image",
                    width: o.asset.width,
                    height: o.asset.height,
                  });
                  const warn = attrMismatches(o).length > 0;
                  return (
                    <li
                      key={o.id}
                      data-testid="tag-item"
                      data-output-id={o.id}
                      data-selected={on || undefined}
                      data-yaw={o.attrs.view_yaw ?? undefined}
                      className="flex w-min flex-col gap-1"
                    >
                      <div className={cn("relative rounded-chip", on && SELECTED_OUTLINE)}>
                        <button
                          type="button"
                          aria-pressed={on}
                          aria-label={`${label}${o.tags.length ? `, ${o.tags.length} tag(s)` : ""}`}
                          onClick={(event) => pick(o.id, event)}
                          className="block rounded-chip"
                        >
                          <Thumb
                            src={assetContentUrl(o.asset.thumbnail_asset_id ?? o.asset.id)}
                            alt=""
                            seed={o.id}
                            ratio={String(ratio)}
                            className="h-28 w-auto object-contain"
                            rounded="rounded-chip"
                          />
                        </button>
                        <input
                          type="checkbox"
                          checked={on && (live.length > 0 || selection.length === 1)}
                          onChange={() => toggle(o.id)}
                          aria-label={`Sélectionner ${label}`}
                          className="absolute top-1 left-1 size-3.5"
                        />
                        {warn && (
                          <CircleAlert
                            aria-label="Métadonnée détectée différente"
                            className="absolute top-1 right-1 size-4 rounded-full bg-canvas/85 text-cost"
                          />
                        )}
                      </div>
                      <span
                        className="text-xs text-ink"
                        style={{ width: Math.round(THUMB_HEIGHT * ratio) }}
                      >
                        {label}
                        {o.attrs.view_yaw !== null && o.attrs.view_yaw !== undefined && (
                          <span className="ml-1 text-ink-muted tabular-nums">
                            {formatYaw(o.attrs.view_yaw)}
                          </span>
                        )}
                      </span>
                      <span className="flex flex-wrap gap-1">
                        {o.tags.slice(0, 2).map((t) => (
                          <span key={t} className="text-[0.6875rem] text-ink-muted">
                            #{t}
                          </span>
                        ))}
                        {o.suggested_tags.length > 0 && (
                          <span
                            className="rounded-chip border border-dashed border-claude px-1 text-[0.6875rem] text-claude-ink"
                            title="Suggestions de Claude"
                          >
                            {o.suggested_tags.length} suggéré
                            {o.suggested_tags.length > 1 ? "s" : ""}
                          </span>
                        )}
                      </span>
                    </li>
                  );
                })}
            </ul>
          </div>
        ))}
      </section>
      <aside
        aria-label={many ? `Édition groupée (${chosen.length})` : "Édition de l’image"}
        data-testid="tag-editor"
        data-count={chosen.length}
        className="flex flex-col gap-3 self-start rounded-card border border-line bg-panel p-4"
      >
        <h3 className="text-sm font-semibold">
          {many
            ? `${chosen.length} images sélectionnées`
            : (items.find((i) => i.output.id === single?.id)?.label ?? "Image")}
        </h3>
        <div className="flex flex-col gap-1.5">
          <span className="text-xs font-medium text-ink">Tags{many ? " communs" : ""}</span>
          <div className="flex flex-wrap items-center gap-1.5" data-testid="tag-list">
            {tags.map((t) => (
              <TagChip
                key={t}
                label={t}
                onRemove={
                  disabled
                    ? undefined
                    : () => bulk.mutate({ output_ids: selection, remove_tags: [t] })
                }
              />
            ))}
            {tags.length === 0 && <span className="text-xs text-ink-muted">Aucun tag.</span>}
          </div>
          <div className="flex items-center gap-1.5">
            <input
              aria-label={many ? "Ajouter un tag à la sélection" : "Ajouter un tag"}
              placeholder="pull-moutarde"
              value={tag}
              disabled={disabled}
              onChange={(event) => setTag(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter") {
                  event.preventDefault();
                  addTag();
                }
              }}
              className="h-7 min-w-0 flex-1 rounded-chip border border-line-strong bg-raised px-2 text-sm text-ink placeholder:text-ink-muted"
            />
            <Button
              variant="outline"
              size="sm"
              disabled={disabled || !cleanTag(tag)}
              onClick={addTag}
            >
              <Plus aria-hidden="true" />
              Ajouter
            </Button>
          </div>
        </div>
        {single && single.suggested_tags.length > 0 && (
          <div className="flex flex-col gap-1.5">
            <span className="text-xs font-medium text-claude-ink">Suggérés par Claude</span>
            <div className="flex flex-wrap gap-1.5" data-testid="suggested-list">
              {single.suggested_tags.map((t) => (
                <SuggestedTagChip
                  key={t}
                  label={t}
                  onAccept={() => bulk.mutate({ output_ids: [single.id], add_tags: [t] })}
                  onReject={() => update.mutate({ outputId: single.id, ...refuseTag(single, t) })}
                />
              ))}
            </div>
          </div>
        )}
        <MetaList>
          <MetaRow label="Angle">
            {yaw !== null && yaw !== undefined ? (
              <AngleControl
                yaw={yaw}
                label="Angle de vue"
                onChange={disabled ? undefined : (next) => setAttrs({ view_yaw: next })}
              />
            ) : (
              <Button
                variant="outline"
                size="sm"
                disabled={disabled}
                onClick={() => setAttrs({ view_yaw: 0 })}
              >
                {many && yaw === undefined ? "Mixte : mettre de face" : "Définir l’angle"}
              </Button>
            )}
            {single &&
              mismatches.includes("view_yaw") &&
              detected?.view_yaw !== null &&
              detected?.view_yaw !== undefined && <Detected value={formatYaw(detected.view_yaw)} />}
          </MetaRow>
          {select("expression", "Expression", EXPRESSIONS)}
          {select("pose", "Pose", POSES)}
          {select("framing", "Cadrage", FRAMINGS)}
          {select("lighting", "Éclairage", LIGHTINGS)}
        </MetaList>
        {single && detected && mismatches.length > 0 && (
          <p role="status" className="text-xs text-cost">
            L’archiviste lit autre chose pour : {mismatches.map((m) => FIELD_LABELS[m]).join(", ")}.
            Corrigez la métadonnée, ou régénérez cette case depuis la planche.
          </p>
        )}
        {(bulk.isError || update.isError) && (
          <p role="alert" className="text-xs text-danger">
            {bulk.error?.message ?? update.error?.message}
          </p>
        )}
      </aside>
    </div>
  );
}
