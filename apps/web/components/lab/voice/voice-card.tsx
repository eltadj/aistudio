"use client";

import { Check } from "lucide-react";
import { type ReactNode, createContext, useContext } from "react";
import { AudioPlayer } from "@/components/media/audio-player";
import { Button } from "@/components/ui/button";
import type { GenerationOutput } from "@/lib/lab";
import { cn } from "@/lib/utils";

/** What every card of the studio shares: whose sound is theirs, how a sound is read, and the
 * choice, which only a person makes. */
export interface VoiceChoice {
  /** The output that became the character's voice. */
  chosenOutputId: string | null;
  /** The output being chosen, while the call runs. */
  choosing: string | null;
  disabled: boolean;
  srcOf: (assetId: string) => string;
  onChoose: (outputId: string) => void;
}

const ChoiceContext = createContext<VoiceChoice | null>(null);
export const VoiceChoiceProvider = ChoiceContext.Provider;
export function useVoiceChoice(): VoiceChoice {
  const choice = useContext(ChoiceContext);
  if (!choice) throw new Error("useVoiceChoice outside a VoiceChoiceProvider");
  return choice;
}

export const PLAYER_HEIGHT = 40;

/** A voice heard: its name, its player, and « Choisir cette voix ». */
export function VoiceCard({
  output,
  name,
  detail,
  testId = "voice-preview",
  voiceId,
}: {
  output: GenerationOutput;
  name: string;
  detail?: ReactNode;
  testId?: string;
  voiceId?: string | null;
}) {
  const { chosenOutputId, choosing, disabled, srcOf, onChoose } = useVoiceChoice();
  const isChosen = chosenOutputId === output.id;
  return (
    <li
      data-testid={testId}
      data-output-id={output.id}
      data-asset-id={output.asset.id}
      data-chosen={String(isChosen)}
      data-voice-id={voiceId ?? undefined}
      className={cn(
        "flex min-w-0 flex-col gap-1.5 rounded-card border p-2",
        isChosen ? "border-approved" : "border-line",
      )}
    >
      <p className="flex items-baseline justify-between gap-2 text-xs">
        <span className="truncate font-medium">{name}</span>
        {detail && <span className="truncate text-ink-muted">{detail}</span>}
      </p>
      <AudioPlayer
        src={srcOf(output.asset.id)}
        durationMs={output.asset.duration_ms}
        label={name}
        height={PLAYER_HEIGHT}
        className="p-2"
      />
      {isChosen ? (
        <span
          className="inline-flex h-7 items-center gap-1 self-start text-xs text-approved"
          data-testid="voice-is-chosen"
        >
          <Check aria-hidden="true" className="size-3.5" />
          Voix choisie
        </span>
      ) : (
        <Button
          size="sm"
          variant="outline"
          className="self-start"
          data-testid="choose-voice"
          disabled={disabled || choosing !== null || output.state === "rejected"}
          onClick={() => onChoose(output.id)}
        >
          {choosing === output.id ? "Choix…" : "Choisir cette voix"}
        </Button>
      )}
    </li>
  );
}

/** A voice being made. */
export function VoiceWaiting({ name }: { name: string }) {
  return (
    <li
      className="flex flex-col gap-1.5 rounded-card border border-line p-2"
      data-testid="voice-waiting"
    >
      <span className="truncate text-xs font-medium">{name}</span>
      <span className="block h-[58px] w-full animate-pulse rounded-card bg-raised motion-reduce:animate-none" />
    </li>
  );
}

/** The line the voices say, shared by « Voix prêtes » and « Concevoir une voix ». */
export function TestLine({
  line,
  max,
  disabled,
  onLine,
}: {
  line: string;
  max: number;
  disabled: boolean;
  onLine: (line: string) => void;
}) {
  return (
    <label className="flex flex-col gap-1 text-xs">
      <span className="flex items-baseline justify-between gap-2">
        <span className="font-medium text-ink">Réplique d’essai</span>
        <span className="text-ink-muted tabular-nums" data-testid="voice-line-count">
          {line.length} caractères
        </span>
      </span>
      <input
        data-testid="voice-line"
        value={line}
        maxLength={max}
        disabled={disabled}
        onChange={(event) => onLine(event.target.value)}
        className="h-9 rounded-chip border border-line bg-canvas px-3 text-sm text-ink placeholder:text-ink-muted disabled:opacity-50"
      />
    </label>
  );
}

export function EmptyVoices({ children }: { children: ReactNode }) {
  return (
    <p
      data-testid="voice-empty"
      className="rounded-card border border-dashed border-line p-4 text-sm text-ink-muted"
    >
      {children}
    </p>
  );
}
