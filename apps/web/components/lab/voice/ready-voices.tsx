"use client";

import { Check, Plus } from "lucide-react";
import type { ReactNode } from "react";
import {
  AGE_LABELS,
  GENDER_LABELS,
  MAX_VOICES,
  type ReadyVoice,
  type Speaker,
  type SpokenGroup,
  type VoiceAge,
  type VoiceFilters,
  type VoiceGender,
  isSpeaking,
  readySpeaker,
} from "@/lib/voices";
import { cn } from "@/lib/utils";
import { EmptyVoices, VoiceCard, VoiceWaiting } from "./voice-card";

/** Comparisons shown, latest first. */
const SHOWN = 3;

function FilterGroup<T extends string>({
  label,
  options,
  value,
  onChange,
}: {
  label: string;
  options: readonly { value: T; label: string }[];
  value: T | null;
  onChange: (value: T | null) => void;
}) {
  return (
    <div role="group" aria-label={label} className="flex flex-wrap items-center gap-1">
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          aria-pressed={value === o.value}
          data-value={o.value}
          onClick={() => onChange(value === o.value ? null : o.value)}
          className={cn(
            "h-7 rounded-chip border px-2.5 text-xs",
            value === o.value
              ? "border-ink bg-overlay font-medium text-ink"
              : "border-line text-ink-muted hover:text-ink",
          )}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

/** One voice to pick for the comparison. */
function VoiceToggle({
  speaker,
  picked,
  full,
  disabled,
  onToggle,
}: {
  speaker: Speaker;
  picked: boolean;
  /** As many voices as one comparison takes. */
  full: boolean;
  disabled: boolean;
  onToggle: () => void;
}) {
  return (
    <button
      type="button"
      data-testid="voice-option"
      data-key={speaker.key}
      aria-pressed={picked}
      disabled={disabled || (full && !picked)}
      title={full && !picked ? `${MAX_VOICES} voix à la fois` : undefined}
      onClick={onToggle}
      className={cn(
        "flex min-w-0 items-center gap-2 rounded-chip border px-2.5 py-1.5 text-left disabled:opacity-40",
        picked ? "border-ink bg-overlay" : "border-line hover:border-ink-faint",
      )}
    >
      <span className="min-w-0 flex-1">
        <span className="block truncate text-sm font-medium">{speaker.name}</span>
        <span className="block truncate text-xs text-ink-muted">{speaker.detail}</span>
      </span>
      {picked ? (
        <Check aria-hidden="true" className="size-4 shrink-0" />
      ) : (
        <Plus aria-hidden="true" className="size-4 shrink-0 text-ink-faint" />
      )}
    </button>
  );
}

/** The same line by the voices picked, side by side. */
function Comparison({ group }: { group: SpokenGroup }) {
  return (
    <li data-testid="voice-comparison" data-group={group.id} className="flex flex-col gap-2">
      <p className="text-xs text-ink-muted">« {group.lines[0]?.text} »</p>
      <ul
        aria-label="Voix à comparer"
        className="grid grid-cols-[repeat(auto-fit,minmax(14rem,1fr))] gap-2"
      >
        {group.lines.map(({ index, speaker, generation, output }) => {
          if (output) {
            return (
              <VoiceCard key={index} testId="voice-take" output={output} name={speaker || "Voix"} />
            );
          }
          if (isSpeaking(generation)) return <VoiceWaiting key={index} name={speaker} />;
          return (
            <li key={index} className="flex flex-col gap-1 rounded-card border border-line p-2">
              <span className="text-xs font-medium">{speaker}</span>
              <span role="alert" className="text-xs text-danger">
                {generation.error?.message ?? "Cette voix n’a pas parlé."}
              </span>
            </li>
          );
        })}
      </ul>
    </li>
  );
}

/**
 * « Voix prêtes » (S10): the provider's voices, filtered; up to four of them, or voices
 * designed here, say the same line, and are compared by ear.
 */
export function ReadyVoicesView({
  voices,
  others,
  filters,
  onFilters,
  picked,
  onToggle,
  line,
  launch,
  comparisons,
  disabled,
}: {
  /** The library under the filters. */
  voices: readonly ReadyVoice[];
  /** Voices of this exploration or of characters, to compare with. */
  others: readonly Speaker[];
  filters: VoiceFilters;
  onFilters: (filters: VoiceFilters) => void;
  picked: readonly string[];
  onToggle: (key: string) => void;
  /** The test line, and what goes with it. */
  line: ReactNode;
  launch: ReactNode;
  comparisons: readonly SpokenGroup[];
  disabled: boolean;
}) {
  const full = picked.length >= MAX_VOICES;
  const toggles = (list: readonly Speaker[]) =>
    list.map((s) => (
      <VoiceToggle
        key={s.key}
        speaker={s}
        picked={picked.includes(s.key)}
        full={full}
        disabled={disabled}
        onToggle={() => onToggle(s.key)}
      />
    ));
  const grid = "grid grid-cols-[repeat(auto-fill,minmax(11rem,1fr))] gap-1.5";
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <FilterGroup<VoiceGender>
          label="Genre de voix"
          options={(["woman", "man", "neutral"] as const).map((value) => ({
            value,
            label: GENDER_LABELS[value],
          }))}
          value={filters.gender}
          onChange={(gender) => onFilters({ ...filters, gender })}
        />
        <FilterGroup<VoiceAge>
          label="Âge de la voix"
          options={(["young", "adult", "senior"] as const).map((value) => ({
            value,
            label: AGE_LABELS[value],
          }))}
          value={filters.age}
          onChange={(age) => onFilters({ ...filters, age })}
        />
        <span className="ml-auto text-xs text-ink-muted" data-testid="voices-picked">
          {picked.length === 0
            ? `Choisissez jusqu’à ${MAX_VOICES} voix à comparer`
            : `${picked.length} sur ${MAX_VOICES} voix`}
        </span>
      </div>
      {voices.length === 0 ? (
        <p className="text-sm text-ink-muted">Aucune voix avec ces filtres.</p>
      ) : (
        <div role="group" aria-label="Voix prêtes" data-testid="ready-voices" className={grid}>
          {toggles(voices.map(readySpeaker))}
        </div>
      )}
      {others.length > 0 && (
        <div className="flex flex-col gap-1.5">
          <p className="text-xs font-medium text-ink-muted" id="other-voices">
            À comparer avec
          </p>
          <div role="group" aria-labelledby="other-voices" className={grid}>
            {toggles(others)}
          </div>
        </div>
      )}
      {line}
      <div className="flex flex-wrap items-center justify-end gap-2">{launch}</div>
      {comparisons.length === 0 ? (
        <EmptyVoices>
          Rien à écouter encore : choisissez des voix, elles diront toutes votre réplique.
        </EmptyVoices>
      ) : (
        <ul className="flex flex-col gap-4" aria-label="Comparaisons de voix">
          {comparisons.slice(0, SHOWN).map((g) => (
            <Comparison key={g.id} group={g} />
          ))}
        </ul>
      )}
    </div>
  );
}
