"use client";

import { Pause, Play, Plus, RotateCcw, Trash2 } from "lucide-react";
import { type ReactNode, useId, useState } from "react";
import { AudioPlayer } from "@/components/media/audio-player";
import { Button } from "@/components/ui/button";
import { formatDuration } from "@/lib/media";
import { useSequence } from "@/lib/sequence";
import {
  type DraftLine,
  MAX_LINES,
  MAX_LINE_CHARS,
  SPEAKER_GROUPS,
  type Speaker,
  type SpokenGroup,
  type SpokenLine,
  addLine,
  durationOf,
  isReadable,
  isSpeaking,
} from "@/lib/voices";
import { cn } from "@/lib/utils";
import { EmptyVoices, useVoiceChoice } from "./voice-card";

/** Dialogues shown, latest first. */
const SHOWN = 2;

function SpeakerSelect({
  label,
  speakers,
  value,
  disabled,
  onChange,
  testId,
}: {
  label: string;
  speakers: readonly Speaker[];
  value: string;
  disabled: boolean;
  onChange: (key: string) => void;
  testId: string;
}) {
  const id = useId();
  return (
    <div className="flex min-w-0 flex-1 flex-col gap-1 text-xs">
      <label htmlFor={id} className="font-medium">
        {label}
      </label>
      <select
        id={id}
        data-testid={testId}
        value={value}
        disabled={disabled}
        onChange={(e) => onChange(e.target.value)}
        className="h-9 w-full rounded-chip border border-line bg-canvas px-2 text-sm text-ink disabled:opacity-50"
      >
        {SPEAKER_GROUPS.map((g) => {
          const list = speakers.filter((s) => s.group === g.value);
          return (
            list.length > 0 && (
              <optgroup key={g.value} label={g.label}>
                {list.map((s) => (
                  <option key={s.key} value={s.key}>
                    {g.value === "ready" ? `${s.name} · ${s.detail}` : s.name}
                  </option>
                ))}
              </optgroup>
            )
          );
        })}
      </select>
    </div>
  );
}

/** One line already said: who, what, its sound, and « Refaire ». */
function LineRow({
  line,
  second,
  reading,
  redo,
}: {
  line: SpokenLine;
  /** The second voice's lines are set back, as in a script. */
  second: boolean;
  /** « Tout écouter » is on this line. */
  reading: boolean;
  /** The form that says it again; null when it cannot be. */
  redo: ((line: SpokenLine, close: () => void) => ReactNode) | null;
}) {
  const { srcOf } = useVoiceChoice();
  const [editing, setEditing] = useState(false);
  const waiting = isSpeaking(line.generation);
  return (
    <li
      data-testid="dialogue-line"
      data-index={line.index}
      data-asset-id={line.output?.asset.id}
      data-reading={String(reading)}
      aria-current={reading || undefined}
      className={cn(
        "flex flex-col gap-1.5 rounded-card border p-2",
        second && "ml-8",
        reading ? "border-ink bg-overlay" : "border-line",
      )}
    >
      <div className="flex items-start gap-2">
        <p className="min-w-0 flex-1 text-sm">
          <span className="font-medium">{line.speaker}</span>
          <span className="text-ink-muted"> · </span>
          {line.text}
        </p>
        {redo && !editing && (
          <Button
            size="icon-xs"
            variant="ghost"
            aria-label={`Refaire la réplique ${line.index + 1}`}
            title="Refaire cette réplique"
            data-testid="redo-line"
            disabled={waiting}
            onClick={() => setEditing(true)}
          >
            <RotateCcw aria-hidden="true" />
          </Button>
        )}
      </div>
      {line.output ? (
        <AudioPlayer
          src={srcOf(line.output.asset.id)}
          durationMs={line.output.asset.duration_ms}
          label={`Réplique ${line.index + 1}, ${line.speaker}`}
          height={28}
          className="p-1.5"
        />
      ) : waiting ? (
        <span className="block h-10 animate-pulse rounded-card bg-raised motion-reduce:animate-none" />
      ) : (
        <span role="alert" className="text-xs text-danger">
          {line.generation.error?.message ?? "Cette réplique n’a pas été dite."}
        </span>
      )}
      {editing && redo?.(line, () => setEditing(false))}
    </li>
  );
}

/** A dialogue said: read whole, in order, or line by line. */
export function DialogueReading({
  group,
  redo = null,
}: {
  group: SpokenGroup;
  redo?: ((line: SpokenLine, close: () => void) => ReactNode) | null;
}) {
  const { srcOf } = useVoiceChoice();
  const readable = isReadable(group);
  const { playing, error, play, stop } = useSequence(
    group.lines.flatMap((l) => (l.output ? [srcOf(l.output.asset.id)] : [])),
  );
  const first = group.lines[0]?.speaker;
  return (
    <section
      aria-label={`Dialogue de ${[...new Set(group.lines.map((l) => l.speaker))].join(" et ")}`}
      data-testid="dialogue"
      data-group={group.id}
      data-reading={playing ?? undefined}
      className="flex flex-col gap-2"
    >
      <div className="flex items-center gap-3">
        <Button
          variant="outline"
          data-testid="play-dialogue"
          disabled={!readable}
          onClick={() => (playing === null ? play() : stop())}
        >
          {playing === null ? <Play aria-hidden="true" /> : <Pause aria-hidden="true" />}
          {playing === null ? "Tout écouter" : "Arrêter"}
        </Button>
        <span className="text-xs text-ink-muted tabular-nums" aria-live="polite">
          {playing !== null
            ? `Réplique ${playing + 1} sur ${group.lines.length}`
            : readable
              ? `${group.lines.length} répliques · ${formatDuration(durationOf(group))}`
              : "Des répliques sont encore attendues."}
        </span>
        {error && (
          <span role="alert" className="text-xs text-danger">
            {error}
          </span>
        )}
      </div>
      <ol className="flex flex-col gap-2">
        {group.lines.map((line, i) => (
          <LineRow
            key={line.index}
            line={line}
            second={line.speaker !== first}
            reading={playing === i}
            redo={line.voice ? redo : null}
          />
        ))}
      </ol>
    </section>
  );
}

/**
 * « Dialogue » (S10): two voices, the lines written here or by Claude, said one generation per
 * line, then read in order. A line that does not work is said again alone.
 */
export function DialogueView({
  speakers,
  pair,
  onPair,
  lines,
  onLines,
  subject,
  onSubject,
  claude,
  launch,
  dialogues,
  redo,
  disabled,
}: {
  speakers: readonly Speaker[];
  pair: readonly [string, string] | null;
  onPair: (pair: [string, string]) => void;
  lines: readonly DraftLine[];
  onLines: (lines: DraftLine[]) => void;
  subject: string;
  onSubject: (subject: string) => void;
  /** « Écrire avec Claude », priced. */
  claude: ReactNode;
  launch: ReactNode;
  dialogues: readonly SpokenGroup[];
  redo: ((line: SpokenLine, close: () => void, group: SpokenGroup) => ReactNode) | null;
  disabled: boolean;
}) {
  if (!pair) {
    return <EmptyVoices>Un dialogue demande deux voix : trouvez-en d’abord une autre.</EmptyVoices>;
  }
  const names = pair.map((key) => speakers.find((s) => s.key === key)?.name ?? "Voix");
  const patch = (id: number, change: Partial<DraftLine>) =>
    onLines(lines.map((l) => (l.id === id ? { ...l, ...change } : l)));
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap gap-3">
        <SpeakerSelect
          label="Première voix"
          testId="dialogue-first"
          speakers={speakers}
          value={pair[0]}
          disabled={disabled}
          onChange={(key) => onPair([key, pair[1]])}
        />
        <SpeakerSelect
          label="Seconde voix"
          testId="dialogue-second"
          speakers={speakers}
          value={pair[1]}
          disabled={disabled}
          onChange={(key) => onPair([pair[0], key])}
        />
      </div>
      <div className="flex flex-wrap items-end gap-2">
        <label className="flex min-w-60 flex-1 flex-col gap-1 text-xs">
          <span className="font-medium">De quoi parlent-ils ? (facultatif)</span>
          <input
            data-testid="dialogue-subject"
            value={subject}
            maxLength={300}
            disabled={disabled}
            placeholder="La machine numéro trois fait un bruit étrange"
            onChange={(e) => onSubject(e.target.value)}
            className="h-9 rounded-chip border border-line bg-canvas px-3 text-sm text-ink placeholder:text-ink-muted disabled:opacity-50"
          />
        </label>
        {claude}
      </div>
      <ol className="flex flex-col gap-2" aria-label="Répliques à dire">
        {lines.map((l, i) => (
          <li key={l.id} className="flex items-center gap-2" data-testid="draft-line">
            <Button
              variant="outline"
              className="w-32 shrink-0 justify-start"
              disabled={disabled}
              aria-label={`Réplique ${i + 1} dite par ${names[l.speaker]} : changer de voix`}
              title="Changer de voix"
              onClick={() => patch(l.id, { speaker: l.speaker === 0 ? 1 : 0 })}
            >
              <span className="truncate">{names[l.speaker]}</span>
            </Button>
            <input
              aria-label={`Réplique ${i + 1}`}
              value={l.text}
              maxLength={MAX_LINE_CHARS}
              disabled={disabled}
              onChange={(e) => patch(l.id, { text: e.target.value })}
              className="h-9 min-w-0 flex-1 rounded-chip border border-line bg-canvas px-3 text-sm text-ink disabled:opacity-50"
            />
            <Button
              size="icon"
              variant="ghost"
              aria-label={`Retirer la réplique ${i + 1}`}
              disabled={disabled || lines.length <= 2}
              onClick={() => onLines(lines.filter((x) => x.id !== l.id))}
            >
              <Trash2 aria-hidden="true" />
            </Button>
          </li>
        ))}
      </ol>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Button
          variant="ghost"
          data-testid="add-line"
          disabled={disabled || lines.length >= MAX_LINES}
          onClick={() => onLines(addLine(lines))}
        >
          <Plus aria-hidden="true" />
          Ajouter une réplique
        </Button>
        {launch}
      </div>
      {dialogues.slice(0, SHOWN).map((g) => (
        <DialogueReading
          key={g.id}
          group={g}
          redo={redo ? (line, close) => redo(line, close, g) : null}
        />
      ))}
    </div>
  );
}
