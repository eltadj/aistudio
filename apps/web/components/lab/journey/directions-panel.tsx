"use client";

import { Compass, Palette } from "lucide-react";
import { type ReactNode, useMemo, useState } from "react";
import { CostChip } from "@/components/studio/cost-chip";
import {
  AXIS_LABELS,
  DIRECTIONS,
  type Direction,
  type DirectionsBody,
  directionSpec,
  totalEstimate,
} from "@/lib/directions";
import { useImageModel } from "@/lib/studio-model-queries";
import { useAssistEstimate, useDirections } from "@/lib/journey-queries";
import type { Exploration, Model } from "@/lib/lab";
import { useDebounced, useEstimates, useLaunch } from "@/lib/lab-queries";
import { cn } from "@/lib/utils";
import { ImageModelButton } from "../studio-model";
import { LaunchButton } from "../launch-button";
import { NextSlot } from "./next-slot";

/** The directions as the panel shows them: Claude's, then which are kept to launch. */
export function DirectionsView({
  directions,
  picked,
  prices,
  onToggle,
}: {
  directions: readonly Direction[];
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

/** The words of the panel, for a place or for the universe's style. */
const WORDS = {
  location_directions: {
    title: "Directions",
    icon: Compass,
    intro: `Claude propose ${DIRECTIONS} directions qui changent chacune un axe différent : architecture, composition, ambiance, lumière. Une image par direction gardée.`,
    propose: `Proposer ${DIRECTIONS} directions`,
    again: "Proposer d’autres directions",
    see: (n: number) => `Revoir les ${n} directions`,
    generate: (n: number) => `Générer ${n} direction${n > 1 ? "s" : ""}`,
    none: "Gardez au moins une direction.",
  },
  style_directions: {
    title: "Styles",
    icon: Palette,
    intro: `Claude propose ${DIRECTIONS} styles qui changent chacun un axe différent : trait, couleurs, lumière, matière. La même scène à chaque fois, pour comparer le style et rien d’autre.`,
    propose: `Proposer ${DIRECTIONS} styles`,
    again: "Proposer d’autres styles",
    see: (n: number) => `Revoir les ${n} styles`,
    generate: (n: number) => `Dessiner ${n} style${n > 1 ? "s" : ""}`,
    none: "Gardez au moins un style.",
  },
};

/** A place's directions (ST-20). */
export function LocationDirections(props: Omit<PanelProps, "ask">) {
  const { exploration } = props;
  if (!exploration.entity_id) return null;
  return (
    <DirectionsPanel
      {...props}
      ask={{
        action: "location_directions",
        entity_id: exploration.entity_id,
        count: DIRECTIONS,
        notes: "",
        mode: exploration.mode,
      }}
    />
  );
}

/** Looks for the whole universe, from an idea in a few words (L2-06). */
export function StyleDirections({
  frame,
  ...props
}: Omit<PanelProps, "ask" | "children" | "frame"> & {
  frame: { width: number; height: number };
}) {
  const { exploration } = props;
  const [idea, setIdea] = useState("");
  // Priced once the person stops typing.
  const settled = useDebounced(idea.trim(), 400);
  return (
    <DirectionsPanel
      {...props}
      frame={frame}
      ask={{
        action: "style_directions",
        universe_id: exploration.universe_id,
        count: DIRECTIONS,
        idea: settled,
        mode: exploration.mode,
      }}
    >
      <label className="flex flex-col gap-1 text-xs text-ink-muted">
        Une idée ? Facultatif : Claude part sinon de votre univers.
        <textarea
          data-testid="style-idea"
          rows={2}
          maxLength={2000}
          value={idea}
          disabled={props.disabled}
          onChange={(e) => setIdea(e.target.value)}
          placeholder="Papier découpé, nuits bleues, néons roses, contours épais…"
          className="w-full resize-y rounded-chip border border-line-strong bg-canvas px-3 py-2 text-sm text-ink placeholder:text-ink-muted"
        />
      </label>
    </DirectionsPanel>
  );
}

interface PanelProps {
  exploration: Exploration;
  models: readonly Model[];
  disabled: boolean;
  /** Images exist: they come first, the directions fold (ST-23). */
  started?: boolean;
  onLaunched?: () => void;
  ask: DirectionsBody;
  /** The frame of the images; wide when not said. */
  frame?: { width: number; height: number };
  /** What the person may add before asking. */
  children?: ReactNode;
}

/**
 * Claude proposes directions that really differ, priced before it is asked; a person keeps
 * some, and each kept direction is one generation of one image, the total priced before launch.
 */
function DirectionsPanel({
  exploration,
  models,
  disabled,
  started = false,
  onLaunched,
  ask: body,
  frame,
  children,
}: PanelProps) {
  const words = WORDS[body.action];
  const Icon = words.icon;
  const estimate = useAssistEstimate(body);
  const propose = useDirections();
  const [asking, setAsking] = useState(false);
  const [picked, setPicked] = useState<number[]>([]);
  const [confirming, setConfirming] = useState(false);
  const [launching, setLaunching] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const launch = useLaunch();

  const { model, manner } = useImageModel(models);
  const directions = useMemo(() => propose.data?.directions ?? [], [propose.data]);
  const specs = useMemo(
    () => (model ? directions.map((d) => directionSpec(model, d, frame, manner)) : []),
    [model, directions, frame, manner],
  );
  const estimates = useEstimates(specs);
  const chosen = picked.filter((i) => i < specs.length);
  const total = totalEstimate(chosen.map((i) => estimates[i]?.data));

  const ask = (confirmUsd: number | null) =>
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
      aria-label={words.title}
      data-testid="directions-panel"
      className="@container flex flex-col gap-3 rounded-card bg-panel p-4"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex min-w-0 flex-col gap-0.5">
          <h2 className="flex items-center gap-1.5 text-sm font-semibold">
            <Icon aria-hidden="true" className="size-4" />
            {words.title}
          </h2>
          {!folded && <p className="text-xs text-ink-muted">{words.intro}</p>}
        </div>
        <NextSlot when={!started && directions.length === 0}>
          <LaunchButton
            quiet={started || directions.length > 0}
            label={directions.length ? words.again : words.propose}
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
      {!folded && children}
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
                {words.see(directions.length)}
              </summary>
              <div className="pt-3">{view}</div>
            </details>
          ) : (
            view
          )}
          <div
            className={cn("flex flex-wrap items-center justify-between gap-2", folded && "hidden")}
          >
            <span className="flex min-w-0 items-center gap-2 text-xs text-ink-muted">
              {model ? <ImageModelButton models={models} /> : "Aucun modèle d’image"}
              {chosen.length} image{chosen.length > 1 ? "s" : ""}
            </span>
            <NextSlot when={chosen.length > 0 || !started}>
              <LaunchButton
                label={words.generate(chosen.length)}
                testId="generate-directions"
                estimate={total}
                estimating={estimates.some((q) => q.isFetching)}
                disabledReason={
                  disabled
                    ? "Exploration archivée."
                    : !model
                      ? "Aucun modèle d’image n’est configuré."
                      : chosen.length === 0
                        ? words.none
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
