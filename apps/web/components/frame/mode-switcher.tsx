"use client";

import { cn } from "@/lib/utils";
import { type ModeContext, useFrame } from "./frame-provider";

const MODES: { value: ModeContext["mode"]; label: string; hint: string }[] = [
  { value: "director", label: "Director", hint: "Vous décidez de tout ; Claude répond" },
  { value: "copilot", label: "Copilot", hint: "Claude propose, vous validez" },
  {
    value: "autopilot",
    label: "Auto",
    hint: "Claude enchaîne les étapes d’un parcours guidé, dans un budget que vous fixez",
  },
];

/**
 * Mode of the context on screen (docs/plan.md 17.10), an exploration or an episode: how far
 * Claude goes alone. It sits in Claude's panel (ST-21), shown when there is such a context.
 */
export function ModeSwitcher() {
  const { modeContext } = useFrame();
  const scope = modeContext
    ? `Mode de ${modeContext.kind === "episode" ? "l'épisode" : "l'exploration"} « ${modeContext.name} »`
    : "Le mode s'applique à une exploration ou à un épisode ouvert";
  return (
    <div
      role="radiogroup"
      aria-label="Mode"
      aria-describedby="mode-scope"
      aria-disabled={!modeContext || undefined}
      title={scope}
      data-testid="mode-switcher"
      className="flex h-8 items-center rounded-chip border border-line bg-raised p-0.5 text-xs *:flex-1"
    >
      <span id="mode-scope" hidden>
        {scope}
      </span>
      {MODES.filter(
        (m) => m.value !== "autopilot" || modeContext?.conducts || modeContext?.mode === m.value,
      ).map((mode) => {
        const checked = modeContext?.mode === mode.value;
        return (
          <button
            key={mode.value}
            type="button"
            role="radio"
            aria-checked={checked}
            title={modeContext ? mode.hint : undefined}
            disabled={!modeContext}
            onClick={() => modeContext?.onChange(mode.value)}
            className={cn(
              "h-full rounded-[0.25rem] px-2 font-medium disabled:cursor-not-allowed",
              checked ? "bg-overlay text-ink" : "text-ink-muted enabled:hover:text-ink",
            )}
          >
            {mode.label}
          </button>
        );
      })}
    </div>
  );
}
