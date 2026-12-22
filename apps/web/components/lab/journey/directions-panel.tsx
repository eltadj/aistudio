"use client";

import { Compass } from "lucide-react";
import { useMemo, useState } from "react";
import { CostChip } from "@/components/studio/cost-chip";
import {
  AXIS_LABELS,
  DIRECTIONS,
  type LocationDirection,
  directionSpec,
  totalEstimate,
} from "@/lib/directions";
import { useAssistEstimate, useLocationDirections } from "@/lib/journey-queries";
import { type Exploration, type Model, modelLabel } from "@/lib/lab";
import { useEstimates, useLaunch } from "@/lib/lab-queries";
import { cn } from "@/lib/utils";
import { LaunchButton } from "../launch-button";
import { NextSlot } from "./next-slot";

/** The directions as the panel shows them: Claude's, then which are kept to launch. */
export function DirectionsView({
  directions,
  picked,
  prices,
  onToggle,
}: {
  directions: readonly LocationDirection[];
  picked: readonly number[];
  /** The estimate of each direction's image, in order (undefined while it is computed). */
  prices: readonly (number | undefined)[];
  onToggle: (index: number) => void;
}) {
  return (
    <ul className="grid grid-cols-1 gap-2 @xl:grid-cols-2" data-testid="directions">
      {directions.map((d, i) => {
        const on = picked.includes(i);
        return (
          <li
            key={i}
            data-testid="direction"
            data-axis={d.axis}
            data-picked={on}
            className={cn(
              "flex flex-col gap-1 rounded-card border p-3",
              on ? "border-line-strong bg-raised" : "border-dashed border-line bg-canvas",
            )}
          >
            <label className="flex items-start gap-2">
              <input
                type="checkbox"
                className="mt-1"
                checked={on}
                onChange={() => onToggle(i)}
                aria-label={`Garder la direction « ${d.title} »`}
              />
              <span className="flex min-w-0 flex-1 flex-col gap-1">
                <span className="flex items-center justify-between gap-2">
                  <span className="text-sm font-medium">{d.title}</span>
                  <CostChip
                    usd={prices[i]}
                    state={prices[i] === undefined ? "pending" : "estimate"}
                  />
                </span>
                <span className="w-fit rounded-chip border border-line px-1.5 text-[0.6875rem] text-ink-muted">
                  {AXIS_LABELS[d.axis]}
                </span>
                <span className="text-xs">{d.pitch}</span>
                <span className="text-[0.6875rem] text-ink-muted" lang="en">
                  {d.prompt}
                </span>
              </span>
            </label>
          </li>
        );
      })}
    </ul>
  );
}

/**
 * Concepts of a place (ST-20): Claude proposes directions that really differ (architecture,
 * composition, mood, light), priced before it is asked; a person keeps some, and each kept
 * direction is one generation of one image, the total priced before launch.
 */
export function DirectionsPanel({
  exploration,
  models,
  disabled,
  started = false,
  onLaunched,
}: {
  exploration: Exploration;
  models: readonly Model[];
  disabled: boolean;
  /** The place has images: they come first, the directions fold (ST-23). */
  started?: boolean;
  onLaunched?: () => void;
}) {
  const entityId = exploration.entity_id;
  const body = entityId
    ? {
        action: "location_directions" as const,
        entity_id: entityId,
        count: DIRECTIONS,
        notes: "",
        mode: exploration.mode,
      }
    : null;
  const estimate = useAssistEstimate(body);
  const propose = useLocationDirections();
  const [asking, setAsking] = useState(false);
  const [picked, setPicked] = useState<number[]>([]);
  const [confirming, setConfirming] = useState(false);
  const [launching, setLaunching] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const launch = useLaunch();

  const model = models.find((m) => m.kind === "image") ?? null;
  const directions = useMemo(() => propose.data?.directions ?? [], [propose.data]);
  const specs = useMemo(
    () => (model ? directions.map((d) => directionSpec(model, d)) : []),
    [model, directions],
  );
  const estimates = useEstimates(specs);
  const chosen = picked.filter((i) => i < specs.length);
  const total = totalEstimate(chosen.map((i) => estimates[i]?.data));

  const ask = (confirmUsd: number | null) =>
    body &&
    propose.mutate(
      { ...body, confirm_usd: confirmUsd },
      {
        onSuccess: (out) => setPicked(out.directions.map((_, i) => i)),
        onSettled: () => setAsking(false),
      },
    );
  const generate = async () => {
    setLaunching(true);
    setError(null);
    try {
      for (const i of chosen) {
        const e = estimates[i]?.data;
        await launch.mutateAsync({
          exploration_id: exploration.id,
          spec_draft: specs[i]!,
          prompt_doc: null,
          confirm_usd: e ? e.estimated_usd : null,
        });
        // Launched: no longer kept, so a retry after a failure never pays for it twice.
        setPicked((p) => p.filter((x) => x !== i));
      }
      onLaunched?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLaunching(false);
      setConfirming(false);
    }
  };

  if (!entityId) return null;
  const folded = started && chosen.length === 0;
  const view = (
    <DirectionsView
      directions={directions}
      picked={chosen}
      prices={specs.map((_, i) => estimates[i]?.data?.estimated_usd)}
      onToggle={(i) =>
        setPicked((p) => (p.includes(i) ? p.filter((x) => x !== i) : [...p, i].sort()))
      }
    />
  );
  return (
    <section
      aria-label="Directions"
      data-testid="directions-panel"
      className="@container flex flex-col gap-3 rounded-card bg-panel p-4"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex min-w-0 flex-col gap-0.5">
          <h3 className="flex items-center gap-1.5 text-sm font-semibold">
            <Compass aria-hidden="true" className="size-4" />
            Directions
          </h3>
          {!folded && (
            <p className="text-xs text-ink-muted">
              Claude propose {DIRECTIONS} directions qui changent chacune un axe différent :
              architecture, composition, ambiance, lumière. Une image par direction gardée.
            </p>
          )}
        </div>
        <NextSlot when={!started && directions.length === 0}>
          <LaunchButton
            quiet={started || directions.length > 0}
            label={
              directions.length
                ? "Proposer d’autres directions"
                : `Proposer ${DIRECTIONS} directions`
            }
            testId="propose-directions"
            estimate={estimate.data}
            estimating={estimate.isFetching}
            disabledReason={
              disabled ? "Exploration archivée." : estimate.isError ? estimate.error.message : null
            }
            launching={propose.isPending}
            confirming={asking}
            onRequest={() => (estimate.data?.requires_confirmation ? setAsking(true) : ask(null))}
            onConfirm={(usd) => ask(usd)}
            onCancel={() => setAsking(false)}
          />
        </NextSlot>
      </div>
      {propose.isError && (
        <p role="alert" className="text-xs text-danger">
          {propose.error.message}
        </p>
      )}
      {directions.length > 0 && (
        <>
          {folded ? (
            <details>
              <summary className="cursor-pointer text-sm text-ink-muted hover:text-ink">
                Revoir les {directions.length} directions
              </summary>
              <div className="pt-3">{view}</div>
            </details>
          ) : (
            view
          )}
          <div
            className={cn("flex flex-wrap items-center justify-between gap-2", folded && "hidden")}
          >
            <span className="text-xs text-ink-muted">
              {model ? modelLabel(model) : "Aucun modèle d’image"} · {chosen.length} image
              {chosen.length > 1 ? "s" : ""}
            </span>
            <NextSlot when={chosen.length > 0 || !started}>
              <LaunchButton
                label={`Générer ${chosen.length} direction${chosen.length > 1 ? "s" : ""}`}
                testId="generate-directions"
                estimate={total}
                estimating={estimates.some((q) => q.isFetching)}
                disabledReason={
                  disabled
                    ? "Exploration archivée."
                    : !model
                      ? "Aucun modèle d’image n’est configuré."
                      : chosen.length === 0
                        ? "Gardez au moins une direction."
                        : (estimates.find((q) => q.isError)?.error?.message ?? null)
                }
                launching={launching}
                confirming={confirming}
                onRequest={() =>
                  total?.requires_confirmation ? setConfirming(true) : void generate()
                }
                onConfirm={() => void generate()}
                onCancel={() => setConfirming(false)}
              />
            </NextSlot>
          </div>
          {error && (
            <p role="alert" className="text-xs text-danger">
              {error}
            </p>
          )}
        </>
      )}
    </section>
  );
}
